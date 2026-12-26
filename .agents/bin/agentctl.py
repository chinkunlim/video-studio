#!/usr/bin/env python3
"""agentctl — the single entry point for every framework command.

Purpose:
    Agents and humans only need to remember one command. Each sub-command forwards
    its remaining arguments to the underlying script, so `agentctl commit --help`
    shows the full options of `auto_commit.py`.

Sub-commands:
    status    Handoff board, last handoff (goal / next step), recent summaries, uncommitted changes.
    pause     Leaving mid-task ("去上課"): note it on the board + WIP commit, e.g. pause "class break"
    task      Task cards: create / claim / handoff / done / list   (agent_task.py)
    quick     Small change, short flow: claim a feature card and print the four TDD steps, e.g. quick "Fix date display"
    commit    Attributed local commit + CHANGELOG fragment          (auto_commit.py)
    closeout  End-of-session: tests, session log, handoff, commit   (session-closeout skill)
    check     code-review-guard + layers + lint + type check + DB check + dependency check + tree (--evals: output quality)
    sync      Regenerate agent entry files, skills index and the directory tree
    setup     Create / check the isolated environments (uv sync, pnpm install)  (setup_env.py)
    tree      Refresh docs/architecture/PROJECT_TREE.md (--check: CI mode)     (update_tree.py)
    graph     Dependency graph + layer violations (GRAPH_REPORT.md, on demand) (build_graph.py)
    audit     Agent audit report (AGENT_AUDIT_REPORT.md, on demand)  (audit_trail.py)
    conversations  Local transcript + summary records: list / prune  (conversations.py)
    finish    Completion check; --tag releases pending → vX.Y.Z      (finish.py)
    doctor    Verify / repair this computer's setup                 (doctor.py)
    test      Run tests; --changed runs only those related to the changes (test_cmd.py)
    runs      Progress, heartbeat and stuck runs of long jobs (runs_cmd.py)
    update    Update framework files from the template              (update_framework.py)
    migration Legacy migration progress / acceptance (--verify)     (legacy-migration skill)
    scan      Comprehensive architecture & template compliance scan (scan_compliance.py)
    scale     Project scale: show / set feature|module|system (scale_cmd.py, ADR-006)
    skill     Skill drafts from closeout: list / promote <name> (skill_cmd.py)
    resource  Scaffold a resource through every layer: resource new <name> (resource_new.py)
    plan      Multi-role plan docs/plans/NNN-*.md: --kickoff (every role) or module/system work (multi-role-plan skill)
    roles     Review roles: list / suggest (which roles to look from) / kickoff-check (roles_cmd.py, SPEC-023)
    redaction Log masking in the project's logging setup: status / adopt [--yes] (redaction_cmd.py, ISSUE-078)
    ci        GitHub Actions result of HEAD; --wait waits for it (ci_status.py, read-only)
    inventory Feature inventory docs/architecture/FEATURES.md (feature_inventory.py)
    release   preflight / prepare / push / publish / ship (release_tag.py; push and publish need --yes)
    adr       Decisions: new / status / list            (state_cmd.py; new uses adr-issue-tracker)
    issue     Known issues: new / status / list         (state_cmd.py)
    spec      Specs: new / status / trace               (state_cmd.py, spec_trace.py)
    roadmap   ROADMAP requirements: add / set           (state_cmd.py)
    probe     Template only: scaffold a throwaway project and list its files (probe_cmd.py)
    framework Where the framework is, run one of its scripts: path / exec (framework_cmd.py, SPEC-009)
    records   Duplicate record numbers after parallel work: check / renumber <file> (records_cmd.py, SPEC-011)

Framework scripts live in `.agents/bin/`; the project's `scripts/` folder only holds this
command's thin launcher (`scripts/agentctl.py`) plus the project's own scripts.

Usage:
    python3 scripts/agentctl.py status
    python3 scripts/agentctl.py task create "Add login API" --agent claude-code
    python3 scripts/agentctl.py commit --agent claude-code --model claude-opus-5-5
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
SCRIPTS = FW / "bin"
SKILLS = ROOT / ".agents" / "skills"
LIVE_START, LIVE_END = "<!-- LIVE_STATE_START -->", "<!-- LIVE_STATE_END -->"
STATE_NOUNS = {"adr", "issue", "spec", "roadmap"}  # nouns whose verbs live in state_cmd.py (SPEC-007)
LOCAL_COMMANDS = {"status", "sync", "check", "pause", "docs", "context", "help"}

FORWARDED = {
    "task": (SCRIPTS / "agent_task.py", "任務卡：create / claim / handoff / done / defer / wait-user / list"),
    "commit": (SCRIPTS / "auto_commit.py", "署名 + CHANGELOG 片段（changelog.d/）+ 秘密掃描的本機 commit"),
    "closeout": (SKILLS / "session-closeout" / "scripts" / "closeout_runner.py", "結束對話收尾"),
    "audit": (SCRIPTS / "audit_trail.py", "更新 / 查詢 Agent 溯源報告"),
    "conversations": (SCRIPTS / "conversations.py", "本機對話紀錄：list / prune --before <日期>"),
    "finish": (SCRIPTS / "finish.py", "專案完成驗收（--tag：Unreleased 與片段 → 新版本、升版、本機 tag）"),
    "secrets": (SCRIPTS / "secrets_cmd.py", "秘密放 ~/.config/<專案>/secrets.env：check / move（預覽，--yes 搬移需使用者同意，ADR-018）"),
    "guard": (SCRIPTS / "guard_bash.py", "Claude Code 的 Bash 守門 hook：guard bash（stdin 讀 PreToolUse JSON；sync 會寫進 .claude/settings.json，SPEC-021）"),
    "doctor": (SCRIPTS / "doctor.py", "檢查並修復這台電腦的環境 (--fix)"),
    "runs": (SCRIPTS / "runs_cmd.py", "長工作的進度、心跳與可能卡住的執行（DATA_DIR/runs/runs.db；--json、--tail）"),
    "test": (SCRIPTS / "test_cmd.py", "執行測試；--changed 只跑和修改相關的測試（graphify → import），--json"),
    "update": (SCRIPTS / "update_framework.py", "從母版更新框架檔案 (--from <template>)"),
    "setup": (SCRIPTS / "setup_env.py", "建立 / 檢查隔離環境（--install / --check）"),
    "tree": (SCRIPTS / "update_tree.py", "更新目錄樹（--check：CI 檢查是否同步）"),
    "graph": (SCRIPTS / "build_graph.py", "依賴圖與分層違規（寫 GRAPH_REPORT.md）"),
    "migration": (SKILLS / "legacy-migration" / "scripts" / "migration_status.py", "舊專案遷移進度與驗收 (--verify)"),
    "scan": (SCRIPTS / "scan_compliance.py", "全面掃描專案架構與母版合規性 (--fix / --json)"),
    "modules": (SCRIPTS / "module_map.py", "模組地圖：產生 docs/architecture/MODULES.md（每個模組的用途與相關紀錄；--check 比對）"),
    "inventory": (SCRIPTS / "feature_inventory.py", "功能盤點：產生 docs/architecture/FEATURES.md（--check 比對）"),
    "release": (SCRIPTS / "release_tag.py", "用 CHANGELOG 建立 GitHub Release；release push 一次推送分支與 tag 並等 CI（預設預覽，--yes 需使用者同意）"),
    "skill": (SCRIPTS / "skill_cmd.py", "skill 草稿：list / promote <名稱>（先檢查可併入的 skill 與常駐上限；--yes 需使用者同意）"),
    "resource": (SCRIPTS / "resource_new.py", "產生資源：HTTP＋MCP＋網頁＋服務＋測試一次建立（resource new <名稱>）"),
    "plan": (SKILLS / "multi-role-plan" / "scripts" / "new_plan.py", "多角色計畫 docs/plans/NNN-*.md（--kickoff 全部角色；--scope module|system 底線＋建議角色）"),
    "roles": (SCRIPTS / "roles_cmd.py", "審查角色：列出全部角色；suggest 依改動建議要從哪些角色分析；kickoff-check（SPEC-023）"),
    "redaction": (SCRIPTS / "redaction_cmd.py", "專案 log 遮蔽：status 看狀態；adopt 預覽，adopt --yes 接上（需使用者確認）"),
    "ci": (SCRIPTS / "ci_status.py", "目前 commit 的 GitHub Actions 結果（--wait 等到結束；只讀）"),
    "records": (SCRIPTS / "records_cmd.py", "重複的紀錄編號：check / renumber <檔案>（平行工作合併後，SPEC-011）"),
    "framework": (SCRIPTS / "framework_cmd.py", "框架的位置與執行框架腳本：path / exec <腳本>（SPEC-009）"),
    "probe": (SCRIPTS / "probe_cmd.py", "母版專用：產生暫時的專案並列出檔案（--with api,db,web；--keep 保留）"),
    "scale": (SCRIPTS / "scale_cmd.py", "專案規模：show / set <feature|module|system>（升級補範本，降級須 --reason）"),
}


def msg(key: str, **values: object) -> str:
    """A framework message in the project's language (SPEC-017).

    Args:
        key: Message key in `.agents/lib/messages.py`.
        **values: Values for the message's fields.

    Returns:
        The message text.
    """
    sys.path.insert(0, str(FW / "lib"))
    import messages  # noqa: E402

    return messages.t(key, ROOT, **values)


def run_script(script: Path, args: list[str]) -> int:
    """Run a framework script with the current Python interpreter.

    Args:
        script: Script path.
        args: Arguments passed through unchanged.

    Returns:
        The script's exit code (1 when the script is not installed).
    """
    if not script.exists():
        print(msg("agentctl.script_missing", script=script.relative_to(ROOT)), file=sys.stderr)
        return 1
    launcher = FW / "lib" / "fw_run.py"  # sets up framework logging first (RULE-CORE-012)
    argv = [sys.executable, str(launcher), str(script), *args] if launcher.is_file() else [sys.executable, str(script), *args]
    return subprocess.run(argv, cwd=ROOT, check=False).returncode


def print_board() -> None:
    """Print the live section of `.agents/handoff/LATEST.md`."""
    handoff = ROOT / ".agents" / "handoff" / "LATEST.md"
    if not handoff.exists():
        print(msg("status.no_board"))
        return
    text = handoff.read_text(encoding="utf-8")
    live = text.split(LIVE_START, 1)[-1].split(LIVE_END, 1)[0] if LIVE_START in text else text[:1500]
    print(live.strip())


def print_last_handoff() -> None:
    """Print the newest timeline entry of `LATEST.md` (last closeout / pause / handoff, shared through git)."""
    handoff = ROOT / ".agents" / "handoff" / "LATEST.md"
    text = handoff.read_text(encoding="utf-8") if handoff.exists() else ""
    timeline = text.split(LIVE_END, 1)[-1]
    entries = [e for e in timeline.split("\n### ")[1:] if e.strip()]
    if entries:
        print(msg("status.last_handoff"))
        print("### " + entries[0].strip())


def section_of(markdown: str, title_prefix: str) -> str:
    """Return the body of the `## <title>` section whose title starts with `title_prefix`.

    Args:
        markdown: Markdown document.
        title_prefix: Beginning of the section title, e.g. `下一步`.

    Returns:
        Section body without the heading (empty when missing).
    """
    for block in markdown.split("\n## ")[1:]:
        heading, _, body = block.partition("\n")
        if heading.strip().startswith(title_prefix):
            return body.strip()
    return ""


def print_recent_sessions(limit: int = 3) -> None:
    """Print the newest local conversation summaries (`.agents/conversations/`, not in git).

    Args:
        limit: How many summaries to list.
    """
    folder = ROOT / ".agents" / "conversations"
    logs = sorted(folder.glob("*-summary.md"), reverse=True)[:limit] if folder.exists() else []
    print(msg("status.recent_sessions"))
    for p in logs:
        print(f"- {p.relative_to(ROOT).as_posix()}")
    if logs:
        next_steps = section_of(logs[0].read_text(encoding="utf-8"), "下一步")
        if next_steps:
            print(msg("status.latest_next", steps=next_steps))
    else:
        print(msg("status.no_sessions"))


def head_commit() -> str:
    """Read the latest commit when asked, instead of storing it on the board (SPEC-008 R6).

    Returns:
        `<short-sha> <subject>`, or `-` without commits.
    """
    res = subprocess.run(["git", "log", "-1", "--pretty=format:%h %s"], cwd=ROOT, capture_output=True, text=True)
    return res.stdout.strip()[:100] or "-"


def print_git_summary() -> None:
    """Print the current branch, the latest commit and the number of uncommitted files."""
    branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    status = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout
    changed = len([ln for ln in status.splitlines() if ln.strip()])
    print(msg("status.git_line", branch=branch or "-", head=head_commit(), changed=changed))


def framework_version() -> str:
    """Read the framework version: `framework.lock` in a project, `FRAMEWORK_VERSION` in the template itself.

    Returns:
        Version string, or `?` when unknown (SPEC-003 R1.8).
    """
    lock = ROOT / ".agents" / "framework.lock"
    if lock.exists():
        return str(json.loads(lock.read_text(encoding="utf-8")).get("framework_version", "?"))
    lib = FW / "lib" / "project_config.py"
    if (ROOT / "src" / "project_template").is_dir() and lib.exists():
        match = re.search(r'FRAMEWORK_VERSION\s*=\s*"([^"]+)"', lib.read_text(encoding="utf-8"))
        if match:
            return match.group(1)
    return "?"


def active_tasks() -> list[dict]:
    """Load task cards that are not done.

    Returns:
        Task dicts (open, in progress, handed off, waiting for the user, deferred).
    """
    folder = ROOT / ".agents" / "tasks"
    cards = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("TASK-*.json"))] if folder.exists() else []
    return [c for c in cards if c.get("status", "open") != "done"]


def last_next_step() -> str:
    """Read the "下一步" line of the newest handoff entry.

    Returns:
        The text, or an empty string.
    """
    handoff = ROOT / ".agents" / "handoff" / "LATEST.md"
    text = handoff.read_text(encoding="utf-8") if handoff.exists() else ""
    entry = (text.split(LIVE_END, 1)[-1].split("\n### ")[1:] or [""])[0]
    match = re.search(r"\*\*下一步\*\*[:：]\s*(.+)", entry)
    return match.group(1).strip()[:200] if match else ""


def feedback_backlog(limit: int = 20) -> str:
    """In the template only: hint when tracked projects hold many undecided feedback rows (SPEC-003 R4.9).

    Args:
        limit: Rows above which the hint is shown.

    Returns:
        Hint line, or "" (not the template, or few open rows).
    """
    registry = ROOT / ".local" / "projects.json"
    if not registry.is_file() or not (ROOT / "scripts" / "hub.py").is_file():
        return ""
    registered = [Path(r["path"]) if Path(r["path"]).is_absolute() else ROOT.parent / r["path"]
                  for r in json.loads(registry.read_text(encoding="utf-8"))]
    siblings = [p for p in ROOT.parent.iterdir() if p.is_dir()]  # same folders `hub.py feedback-consolidate` reads
    total = 0
    for project in {p.resolve() for p in [*registered, *siblings] if p.is_dir()}:
        fb = project / "docs" / "TEMPLATE_FEEDBACK.md"
        if fb.is_file():
            total += sum(1 for ln in fb.read_text(encoding="utf-8").splitlines() if ln.startswith("| 2") and "待決定" in ln.rsplit("|", 2)[-2])
    return f"💡 追蹤專案共有 {total} 條待決定的回饋：說「整理回饋」或執行 python3 scripts/hub.py feedback-consolidate" if total > limit else ""


def roadmap_summary() -> str:
    """One line about ROADMAP items in progress or waiting for the user (SPEC-003 R4.3).

    Returns:
        Summary line, or "" when there is no ROADMAP or nothing open.
    """
    sys.path.insert(0, str(FW / "lib"))
    try:
        import roadmap
    except ImportError:
        return ""
    rows = roadmap.items(ROOT / "docs" / "ROADMAP.md")
    doing = [r["id"] for r in rows if r["status"] == "進行中"]
    testing = [r["id"] for r in rows if r["status"] == "待你測試"]
    todo = sum(1 for r in rows if r["status"] == "待辦")
    if not (doing or testing or todo):
        return ""
    return f"ROADMAP：進行中 {', '.join(doing) or '-'}；待你測試 {', '.join(testing) or '-'}；待辦 {todo} 項"


def graph_staleness(root: Path = ROOT) -> str:
    """Warn when the graphify graph is older than the last commit that changed code (RULE-COLLAB-014).

    `graphify update` only re-parses code and leaves graph.json alone when no code changed, so a
    commit that only touches Markdown or docs/ must not make the graph look stale (ISSUE-049).

    Args:
        root: Project root.

    Returns:
        A hint line, or "" when the graph is fresh or not built.
    """
    graph = root / "graphify-out" / "graph.json"
    if not graph.is_file():
        return ""
    code = [".", ":(exclude)*.md", ":(exclude)docs/**"]
    last = subprocess.run(["git", "log", "-1", "--format=%ct", "--", *code], cwd=root, capture_output=True, text=True).stdout.strip()
    if last.isdigit() and graph.stat().st_mtime < int(last):
        return "⚠️ graphify 圖譜比最新的 commit 舊：先執行 `graphify update .`（只重新解析程式，不花 token）再用它查程式"
    return ""
    last = subprocess.run(["git", "log", "-1", "--format=%ct"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    if last.isdigit() and graph.stat().st_mtime < int(last):
        return "⚠️ graphify 圖譜比最新的 commit 舊：先執行 `graphify update .`（只重新解析程式，不花 token）再用它查程式"
    return ""


def status_data() -> dict:
    """The facts behind `status --brief`, for people and for `status --json` (SPEC-004 R3.2).

    Returns:
        `{"project", "framework_version", "branch", "head", "uncommitted", "tasks", "next_step"}`.
    """
    branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    changed = len([ln for ln in subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout.splitlines() if ln.strip()])
    tasks = [{"id": t.get("id"), "status": t.get("status"), "title": t.get("title", "")} for t in active_tasks()]
    return {"project": ROOT.name, "framework_version": framework_version(), "branch": branch or "-",
            "head": head_commit(), "uncommitted": changed, "tasks": tasks, "next_step": last_next_step() or ""}


def unfinished_lines(changed: int) -> list[str]:
    """Uncommitted files grouped by task card, and the last session's snapshot when it never closed out.

    Args:
        changed: Number of uncommitted files.

    Returns:
        At most 5 lines.
    """
    sys.path.insert(0, str(FW / "lib"))
    sys.path.insert(0, str(SCRIPTS))
    try:
        import collab
        import handover
    except ImportError:  # a framework older than SPEC-011
        return []
    lines = []
    status = subprocess.run(["git", "status", "--porcelain", "-uall"], cwd=ROOT, capture_output=True, text=True).stdout
    paths = [ln[3:].split(" -> ")[-1].strip('"') for ln in status.splitlines() if ln.strip()]
    snap = handover.read_wip(ROOT)
    left = [f for files in (snap or {}).get("files", {}).values() for f in files if f in paths]
    if left:  # only while some of those files are still uncommitted
        lines.append(f"⚠️ 上一次對話沒有收尾：`{snap.get('agent')}`（{snap.get('event')}，{snap.get('saved_at')}），"
                     f"還有 {len(left)} 個檔案沒提交；摘要在 docs/history/，接手前先確認")
    if changed:
        for key, files in list(collab.group_by_task(ROOT, paths).items())[:4]:
            lines.append(f"  - {key if key != '-' else '沒有任務卡'}：{len(files)} 個（{', '.join(files[:3])}{' …' if len(files) > 3 else ''}）")
    return lines


def print_brief() -> None:
    """Print at most 20 lines: version, git, active tasks, last next step (SPEC-003 R8.23)."""
    data = status_data()
    branch, changed, tasks = data["branch"], data["uncommitted"], data["tasks"]
    print(f"# {ROOT.name} — status (framework v{data['framework_version']})")
    print(msg("status.brief_git", branch=branch or "-", head=data["head"][:60], changed=changed))
    for line in unfinished_lines(changed):  # SPEC-011 R12: whose files, and an unclosed last session
        print(line)
    print(msg("status.brief_tasks", count=len(tasks)) + (msg("status.brief_tasks_colon") if tasks else ""))
    for task in tasks[:8]:
        print(f"- {task.get('id')} `{task.get('status')}` {task.get('title', '')[:80]}")
    waiting = sum(1 for t in tasks if t.get("status") == "waiting_user")
    if waiting:
        print(msg("status.waiting_user", count=waiting))
    step = data["next_step"]
    if step:
        print(msg("status.next_step", step=step))
    fb = feedback_backlog()
    if fb:
        print(fb)
    road = roadmap_summary()
    if road:
        print(road)
    stale = graph_staleness()
    if stale:
        print(stale)
    print(msg("status.more"))


def cmd_status(brief: bool = False, as_json: bool = False) -> int:
    """Show everything an agent needs at the start of a session.

    Args:
        brief: Print the ≤ 20-line summary used by the SessionStart hook.
        as_json: Print the brief facts as JSON.

    Returns:
        Process exit code (always 0).
    """
    if as_json:
        print(json.dumps(status_data(), ensure_ascii=False))
        return 0
    if brief:
        print_brief()
        return 0
    version = framework_version()
    print(f"# {ROOT.name} — agentctl status (framework v{version})\n")
    print_board()
    print_last_handoff()
    print_recent_sessions()
    print_git_summary()
    print(msg("status.claim_hint"))
    return 0


def cmd_pause(args: list[str]) -> int:
    """Pause mid-task (class, meeting…): note it on the handoff board and make a WIP commit.

    Args:
        args: Reason words (English, used in the commit message), optionally `--agent <name>`.

    Returns:
        Exit code of the commit.
    """
    sys.path.insert(0, str(FW / "lib"))
    sys.path.insert(0, str(SCRIPTS))
    import agent_task  # type: ignore
    from project_config import resolve_agent_identity  # noqa: E402

    agent_arg = args[args.index("--agent") + 1] if "--agent" in args[:-1] else ""
    words = [w for i, w in enumerate(args) if w != "--agent" and (i == 0 or args[i - 1] != "--agent")]
    reason = " ".join(words).strip() or "pause session"
    agent = resolve_agent_identity(agent_arg, root=ROOT)[0]
    agent_task.update_handoff_file(
        event_title="Pause (暫停離席)", agent=agent,
        bullets=[f"**原因**: {reason}", "**接手**: 先執行 `python3 scripts/agentctl.py status`，從進行中的任務繼續"], root=ROOT,
    )
    rc = run_script(SCRIPTS / "auto_commit.py", ["--agent", agent, "--bump", "none", "-m", f"wip(handoff): {reason}"])
    if rc != 0:
        # Unfinished code may not pass the pre-commit checks yet; nothing is lost because the
        # work and the board note stay in this folder (agents take turns on the same machine).
        print(msg("pause.not_committed"))
    return 0


def cmd_sync(args: list[str] | None = None) -> int:
    """Regenerate entry files, the skills index and the directory tree.

    Args:
        args: Options for `sync_agent_adapters.py` (`--prune`, `--dry-run`, `--yes`).

    Returns:
        0 when every generator succeeded, otherwise 1.
    """
    results = [run_script(SCRIPTS / "sync_agent_adapters.py", list(args or [])), run_script(SCRIPTS / "update_tree.py", [])]
    return 0 if all(r == 0 for r in results) else 1


def cmd_check(args: list[str] | None = None) -> int:
    """Run the quality gates without committing (details in `.agents/bin/check_runner.py`).

    Args:
        args: Flags passed to `check_runner.py` (`--verbose`, `--json`, `--changed`, `--tests`, `--no-cache`, `--evals`).

    Returns:
        0 when every gate passes, otherwise 1.
    """
    return run_script(SCRIPTS / "check_runner.py", list(args or []))


def scale_error() -> str:
    """Validate `[project] scale` before any sub-command runs (SPEC-003 R0.1, S3).

    Returns:
        An error message, or "" when the value is valid (or the config cannot be read here).
    """
    sys.path.insert(0, str(FW / "lib"))
    try:
        import scale
        from project_config import load_config
    except ImportError:
        return ""
    try:
        scale.project_scale(load_config(ROOT))
    except scale.ScaleError as exc:
        return f"❌ {exc}（請修正 .agents/project.toml，不會自動改成預設值）"
    return ""


def print_help() -> None:
    """Print the list of sub-commands."""
    template = (ROOT / "src" / "project_template").is_dir()  # external projects share the template's scripts
    missing = {name for name, (script, _desc) in FORWARDED.items() if not script.exists() or (name == "probe" and not template)}  # ISSUE-071
    lines = __doc__.split("Usage:")[0].strip().splitlines()
    print("\n".join(line for line in lines if line.split()[:1] == [] or line.split()[0] not in missing or not line.startswith("    ")))
    print("\nUsage: python3 scripts/agentctl.py <sub-command> [options]   (<sub-command> --help for details)")


def _setup_logging(command: str) -> None:
    """Set up framework logging for commands that run inside this process (status, sync, check…).

    Args:
        command: The sub-command, written on every log line.
    """
    sys.path.insert(0, str(FW / "lib"))
    try:
        import fw_log  # noqa: E402
    except ImportError:  # an older framework copy without fw_log: run without a log file
        return
    fw_log.setup(ROOT, f"agentctl {command}")


def main(argv: list[str] | None = None) -> int:
    """Dispatch to the requested sub-command.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print_help()
        return 0
    command, rest = args[0], args[1:]
    _setup_logging(command)
    problem = scale_error()
    if problem:
        print(problem, file=sys.stderr)
        return 2
    if command in STATE_NOUNS or (command == "plan" and rest[:1] == ["done"]):  # SPEC-007 R2.2–R2.5
        return run_script(SCRIPTS / "state_cmd.py", [command, *rest])
    if command in FORWARDED:
        return run_script(FORWARDED[command][0], rest)
    if command == "quick":  # ROADMAP R-11: the short flow for small changes
        return run_script(SCRIPTS / "agent_task.py", ["quick", *rest])
    if command == "check":
        return cmd_check(rest)
    if command in ("docs", "help"):  # SPEC-003 R8.6, R8.13, R8.14, R8.26
        return run_script(SCRIPTS / "docs_tool.py", rest if command == "docs" else ["help", *rest])
    if command == "context":  # `agentctl context report` (SPEC-003 R8.15)
        return run_script(SCRIPTS / "docs_tool.py", ["context", *[a for a in rest if a != "report"]])
    if command == "status":
        return cmd_status("--brief" in rest, "--json" in rest)
    if command == "sync":
        return cmd_sync(rest)
    if command == "pause":
        return cmd_pause(rest)
    print(msg("agentctl.unknown_command", command=command), file=sys.stderr)
    print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
