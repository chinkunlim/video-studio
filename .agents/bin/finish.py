#!/usr/bin/env python3
"""Project completion check ("專案完成了"): verify the project is ready to hand over or archive.

Purpose:
    The counterpart of `init` and `migrate`: before calling a project done, check that the
    code, documents and records are complete, then optionally tag the release locally.

Checks:
    1. `agentctl check` passes (and `--evals` when `[commands] evals` is configured).
    2. The test command passes.
    3. No task card is still open / in progress / handed off. `deferred` cards (paused by the user)
       never block; `waiting_user` cards (waiting for the user's own test) block minor and major
       releases and a plain completion check, but not a patch release (SPEC-003 R1.1).
    4. README.md and docs/architecture/ARCHITECTURE.md were written for this project.
    5. CHANGELOG.md or `changelog.d/` fragments have entries beyond the initial scaffold.
    6. The working tree is clean (everything committed).
    7. The completion definition for the project scale (`.agents/lib/dod.py`, SPEC-003 R3.2):
       auto-checked items must pass; manual items are printed as a checklist for the user.
    With `--tag` (only when every check passes) it also releases: the `## [Unreleased]`
    entries and the `changelog.d/` fragments (deleted in the release commit) become `## [X.Y.Z] - date` (minor when something was Added, otherwise patch;
    override with `--bump`), the version files are bumped, a `chore(release)` commit is made
    and an annotated tag `vX.Y.Z` is created locally (never pushed).
    Reminders (not failures): unpushed commits, DATA_DIR backup, local conversation records
    that can be deleted with `agentctl conversations prune`.

Usage:
    python3 scripts/agentctl.py finish
    python3 scripts/agentctl.py finish --tag                 # release Unreleased → vX.Y.Z and tag (local only)
    python3 scripts/agentctl.py finish --tag --bump major
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))

from messages import t  # noqa: E402
import changelog_fragments as fragments  # noqa: E402
import dod  # noqa: E402
import release_tools  # noqa: E402
from project_config import (  # noqa: E402
    bump_semver,
    load_config,
    read_version,
    release_bump,
    release_unreleased,
    resolve_agent_identity,
    write_version,
)

TEMPLATE_MARKERS = {
    "README.md": "AI-assisted software project with standard structure and agent handoff.",
    "docs/architecture/ARCHITECTURE.md": "TODO: 用幾句話或一張圖說明主要元件",
}


def sh(cmd: list[str] | str, verbose: bool = True) -> subprocess.CompletedProcess:
    """Run a command in the project root.

    Args:
        cmd: Argument list, or a shell string (for configured commands).
        verbose: Show the command's output as it runs; otherwise capture it and show only its
            last lines when it fails (TASK-015: fewer lines for agents to read).

    Returns:
        The completed process.
    """
    res = subprocess.run(cmd, cwd=ROOT, shell=isinstance(cmd, str), check=False, capture_output=not verbose, text=True)
    if not verbose and res.returncode != 0:
        print(((res.stdout or "") + (res.stderr or ""))[-3000:].rstrip())
    return res


def stage(text: str) -> None:
    """Announce one step at once, so a long release never looks stuck (SPEC-010 R16).

    Args:
        text: What starts now.
    """
    print(f"▶ {text}", flush=True)


@contextlib.contextmanager
def heartbeat(what: str) -> Iterator[None]:
    """Print "still running" every `AGENTCTL_PROGRESS_SECONDS` (default 60) while a slow step runs.

    Args:
        what: Name of the step, e.g. 完整測試.

    Yields:
        Nothing; the heartbeat stops when the block ends.
    """
    interval = float(os.environ.get("AGENTCTL_PROGRESS_SECONDS") or 60)
    started = time.monotonic()
    done = threading.Event()

    def beat() -> None:
        """Print one line per interval until the step ends."""
        while not done.wait(interval):
            print(t('finish.still_running', ROOT, what=what, minutes=int((time.monotonic() - started) // 60), seconds=int((time.monotonic() - started) % 60)), flush=True)

    thread = threading.Thread(target=beat, daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join(timeout=1)


def git(*args: str) -> str:
    """Run git quietly.

    Args:
        *args: Arguments after `git`.

    Returns:
        Trimmed standard output.
    """
    import gitrun  # noqa: E402  (framework library: the one git runner)

    return gitrun.out(ROOT, *args)


ALWAYS_BLOCKING = ("open", "in_progress", "handed_off")


def blocking_statuses(level: str | None) -> set[str]:
    """Task statuses that stop a release of this size.

    Args:
        level: `patch`, `minor`, `major`, or None for a plain completion check.

    Returns:
        Status names that block.
    """
    return set(ALWAYS_BLOCKING) | (set() if level == "patch" else {"waiting_user"})


def open_tasks(level: str | None = None, folder: Path | None = None) -> list[str]:
    """List task cards that block a release of this size.

    Args:
        level: `patch`, `minor`, `major`, or None for a plain completion check.
        folder: Task folder (default `.agents/tasks`).

    Returns:
        `TASK-NNN (status)` strings.
    """
    folder = folder or ROOT / ".agents" / "tasks"
    blocking = blocking_statuses(level)
    items = []
    for f in sorted(folder.glob("TASK-*.json")) if folder.exists() else []:
        data = json.loads(f.read_text(encoding="utf-8"))
        if data.get("status", "open") in blocking:
            items.append(f"{data.get('id')} ({data.get('status')})")
    return items


def parked_tasks(folder: Path | None = None) -> list[str]:
    """Task cards that are deferred or waiting for the user (shown as reminders).

    Args:
        folder: Task folder (default `.agents/tasks`).

    Returns:
        `TASK-NNN (status)` strings.
    """
    folder = folder or ROOT / ".agents" / "tasks"
    items = []
    for f in sorted(folder.glob("TASK-*.json")) if folder.exists() else []:
        data = json.loads(f.read_text(encoding="utf-8"))
        if data.get("status") in ("deferred", "waiting_user"):
            items.append(f"{data.get('id')} ({data.get('status')})")
    return items


def test_result(test: str, clean: bool, use_cache: bool = True) -> tuple[bool, str]:
    """Run the test command, in a clean checkout of HEAD when releasing (SPEC-004 R1.2).

    A clean working tree whose source, tests and lock files already passed (`agentctl check --tests`
    cache in `DATA_DIR/cache/`) is the same code a clean checkout would test, so that pass is reused
    instead of running the full suite again (SPEC-007 R3.1).

    Args:
        test: The `[commands] test` command ("" when not set).
        clean: Use a temporary worktree with only committed files.
        use_cache: Reuse a cached pass of the identical tree (`--no-cache` turns it off).

    Returns:
        `(passed, description)`.
    """
    if not test:
        return True, "測試通過（未設定）"
    import check_runner  # noqa: E402  (shares the test-result cache of `agentctl check --tests`)

    key = check_runner.cache_key(ROOT)
    if use_cache and not git("status", "--porcelain") and check_runner.cache_hit(ROOT, key):
        return True, "測試通過（沿用同一份程式碼先前通過的結果；--no-cache 強制重跑）"
    stage("完整測試" + ("（乾淨的 checkout，只有已 commit 的檔案）" if clean else ""))
    if not clean:
        with heartbeat("完整測試"):
            passed = sh(test).returncode == 0
    else:
        with heartbeat("完整測試"):
            code, output = release_tools.run_in_clean_checkout(ROOT, test)
        if code != 0:
            print(output[-3000:])
        passed = code == 0
    if passed and not git("status", "--porcelain"):
        check_runner.store_pass(ROOT, key)
    where = "在乾淨的 checkout 通過（只有已 commit 的檔案；" if clean else "通過（"
    return passed, f"測試{where}{test}）"


def run_checks(config: dict, level: str | None = None, clean: bool = False, verbose: bool = True) -> list[tuple[bool, str]]:
    """Evaluate every quick completion criterion (everything except the test run).

    Args:
        config: Loaded project configuration.
        level: Release size being checked (`patch`, `minor`, `major`), or None for completion.
        clean: Releasing (`--tag`): fail on hard-coded versions.
        verbose: Show the output of `agentctl check` and the integrity audit even when they pass.

    Returns:
        `(passed, description)` pairs.
    """
    commands = config["commands"]
    check_args = ["--evals"] if commands.get("evals") else []
    untouched = [rel for rel, marker in TEMPLATE_MARKERS.items() if (ROOT / rel).exists() and marker in (ROOT / rel).read_text(encoding="utf-8")]
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8") if (ROOT / "CHANGELOG.md").exists() else ""
    tasks = open_tasks(level)
    dirty = git("status", "--porcelain")
    auditor_script = FW / "bin" / "audit_project_integrity.py"
    audit_passed = True
    audit_msg = "對話紀錄與架構/已知問題檔案審計通過"
    if auditor_script.exists():
        audit_passed = sh([sys.executable, str(auditor_script), "--strict"], verbose).returncode == 0
        if not audit_passed:
            audit_msg = "對話紀錄中有遺漏未建的 ADR 或 Known Issue（執行 python3 scripts/agentctl.py framework exec audit_project_integrity.py 查看）"
    check_ok = sh([sys.executable, "scripts/agentctl.py", "check", "--no-fix", *check_args], verbose).returncode == 0  # read-only
    return [
        (check_ok, "agentctl check 通過" + ("（含 evals）" if check_args else "")),
        *_release_checks(config, clean),
        (not tasks, "任務卡都已完成" + (f"：未完成 {', '.join(tasks)}" if tasks else "")),
        (not untouched, "README / ARCHITECTURE 已改寫" + (f"：尚未改寫 {', '.join(untouched)}" if untouched else "")),
        (bool(fragments.pending_entries(ROOT, changelog)) or changelog.count("## [") > 2, "CHANGELOG.md 有實際的變更紀錄"),
        (audit_passed, audit_msg),
        (not dirty, "所有變更都已 commit"),
    ]


def tests_after_quick_checks(config: dict, quick_ok: bool, clean: bool, use_cache: bool = True) -> tuple[bool, str]:
    """Run the (slow) tests only when every quick check passed (TASK-015 T1: fail fast).

    Args:
        config: Loaded project configuration.
        quick_ok: Whether all other checks and the completion definition passed.
        clean: Releasing: run the tests in a clean checkout.
        use_cache: Reuse a cached pass of the identical tree.

    Returns:
        `(passed, description)` for the test item.
    """
    if not quick_ok:
        return False, "測試未執行：先修正其他 ❌ 項目，再重跑（省下完整測試的時間）"
    return test_result(str(config["commands"].get("test", "")).strip(), clean, use_cache)


def _release_checks(config: dict, clean: bool) -> list[tuple[bool, str]]:
    """Checks that only a release needs: no test spells out the current version (SPEC-004 R1.6).

    Args:
        config: Loaded project configuration.
        clean: Whether this is a release run.

    Returns:
        Extra `(passed, description)` pairs (none outside a release).
    """
    if not clean:
        return []
    found = release_tools.hardcoded_version_findings(ROOT, read_version(ROOT, config))
    for line in found:
        print(f"  ❌ {line}")
    return [(not found, "測試沒有寫死目前的版本" + (f"：{len(found)} 處" if found else "")), record_item()]


def record_item() -> tuple[bool, str]:
    """Every fix since the last tag has an ISSUE and every decision an ADR, or a written reason (SPEC-012 R5).

    Returns:
        `(passed, description)`; the commits that miss a record are printed.
    """
    import record_gate  # noqa: E402

    missing = record_gate.unrecorded_since_tag(ROOT)
    for line in missing:
        print(f"  ❌ {line}")
    if missing:
        print(t('finish.record_hint', ROOT))
    return not missing, "修正都有 ISSUE、決策都有 ADR" + (f"：缺 {len(missing)} 個 commit" if missing else "")


def vulnerability_item() -> tuple[bool | None, str]:
    """Scan dependencies for known vulnerabilities before tagging (SPEC-004 R1.3).

    Returns:
        `(True|False, text)`, or `(None, text)` when it could not be checked (no network or tool).
    """
    status, message = release_tools.vulnerability_scan(ROOT)
    return {"pass": True, "fail": False}.get(status), message


def reminders(config: dict) -> list[str]:
    """Collect follow-ups that are the user's decision.

    Args:
        config: Loaded project configuration.

    Returns:
        Reminder lines.
    """
    upstream = git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    unpushed = git("log", f"{upstream}..HEAD", "--oneline") if upstream else git("log", "--oneline")
    count = len([ln for ln in unpushed.splitlines() if ln.strip()])
    conv = ROOT / ".agents" / "conversations"
    records = len(list(conv.glob("*.md"))) if conv.exists() else 0
    lines = [f"未推送 commit：{count} 個（要推送請先確認，再 ALLOW_PUSH=1 git push）"]
    lines.append("備份資料資料夾 DATA_DIR（不在 git 裡）")
    lines.append("專案結束或交給別人前：agentctl conversations bundle（摘要、時間軸、索引、逐字稿打包到 DATA_DIR/handover/）")
    parked = parked_tasks()
    if parked:
        lines.append(f"暫停或等使用者驗收的任務：{', '.join(parked)}")
    if records:
        import conversations  # noqa: E402  (same folder: retention, ISSUE-078)
        from project_config import load_config  # noqa: E402

        days = conversations.keep_days(load_config(ROOT))
        cutoff = (date.today() - timedelta(days=days)).isoformat()
        old = len(conversations.old_records(cutoff))
        lines.append(f"本機對話紀錄 {records} 個檔案" + (f"，{old} 個超過 {days} 天：先預覽 `agentctl conversations prune "
                     f"--older-than {days}`，確認後加 --yes" if old else f"（保留 {days} 天）"))
    return lines


def release(config: dict, bump: str) -> str:
    """Turn `## [Unreleased]` into a version, bump version files, commit and tag locally.

    Args:
        config: Loaded project configuration.
        bump: `auto` (minor when something was Added, otherwise patch), `patch`, `minor` or `major`.

    Returns:
        The new version tag such as `v0.2.0`.

    Raises:
        release_tools.ReleaseError: When the fragments are malformed or the version files were not all updated (nothing is committed).
    """
    changelog_file = ROOT / "CHANGELOG.md"
    text = changelog_file.read_text(encoding="utf-8") if changelog_file.exists() else "# Changelog\n"
    level = release_bump(fragments.pending_entries(ROOT, text)) if bump == "auto" else bump
    version = bump_semver(read_version(ROOT, config), level)
    try:
        text, merged = fragments.merge_into(ROOT, text)  # SPEC-008 R3
    except fragments.FragmentError as exc:
        raise release_tools.ReleaseError(f"{exc}\n沒有發版；修正片段後再執行。") from exc
    changelog_file.write_text(release_unreleased(text, version, date.today().isoformat()), encoding="utf-8")
    written = [p.relative_to(ROOT).as_posix() for p in write_version(ROOT, config, version)]
    if (ROOT / "uv.lock").exists():  # the lock records the project version; CI runs `uv sync --locked`
        sh(["uv", "lock", "--quiet"])
        written.append("uv.lock")
    problems = release_tools.version_mismatches(ROOT, config, version, written)  # SPEC-004 R1.1
    if problems:
        release_tools.restore_files(ROOT, ["CHANGELOG.md", *written])
        raise release_tools.ReleaseError("版本沒有全部更新，已還原、沒有 commit 也沒有 tag：\n  " + "\n  ".join(problems))
    agent, model = resolve_agent_identity("", "", root=ROOT)
    trailers = [f"Agent: {agent}"] + ([f"Model: {model}"] if model else []) + [f"Version: v{version}"]
    safe_agent = re.sub(r"[^a-zA-Z0-9_.-]", "-", agent)
    trailers.append(f"Co-Authored-By: {agent} <agent+{safe_agent}@local>")
    message = f"chore(release): v{version} [agent:{agent}]\n\n" + "\n".join(trailers)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import agent_task  # noqa: E402  (keeps the board's task table in step; it no longer changes per commit)

    if agent_task.refresh_board(agent, root=ROOT):
        written.append(".agents/handoff/LATEST.md")
    for path in merged:  # only now that the version check passed (SPEC-008 R3)
        path.unlink()
    sh(["git", "add", "-A", "--", "CHANGELOG.md", *written, *(p.relative_to(ROOT).as_posix() for p in merged)])
    sh(["git", "commit", "-q", "-m", message])
    sh(["git", "tag", "-a", f"v{version}", "-m", f"Release v{version}"])
    return f"v{version}"


def print_report(results: list[tuple[bool, str]], report: dict, vuln_unknown: str, verbose: bool) -> None:
    """Print the completion report: only failures and counts by default, every line with --verbose.

    Args:
        results: `(passed, description)` of the checks and the test run.
        report: `dod.evaluate()` output (completion definition for the project scale, SPEC-003 R3.2).
        vuln_unknown: Text of a vulnerability scan that could not run ("" when it ran or was not needed).
        verbose: Print every ✅ and ☐ line.
    """
    manual = [f"{category}：{text}" for category, text in report["manual"]]
    if vuln_unknown:
        manual.insert(0, f"依賴漏洞掃描：{vuln_unknown}")
    dod_rows = [(ok, f"{category}：{text}") for ok, category, text in report["results"]]
    if verbose:
        print(t('finish.acceptance', ROOT))
        for passed, desc in results:
            print(f"  {'✅' if passed else '❌'} {desc}")
        carried = f"；進行中的任務維持建立時的級別：{', '.join(report['carried'])}" if report["carried"] else ""
        print(t('finish.definition_of_done', ROOT, scale=report['scale'], carried=carried))
        for ok, desc in dod_rows:
            print(f"  {'✅' if ok else '❌'} {desc}")
        for item in manual:
            print(t('finish.manual_item', ROOT, item=item))
        return
    rows = results + dod_rows
    print(t('finish.acceptance_scale', ROOT, scale=report['scale']))
    for passed, desc in rows:
        if not passed:
            print(f"  ❌ {desc}")
    print(t('finish.acceptance_summary', ROOT, passed=sum(1 for ok, _ in rows if ok), manual_count=len(manual)))


def main(argv: list[str] | None = None) -> int:
    """Print the completion report and optionally tag the release.

    Args:
        argv: Arguments to parse; defaults to `sys.argv[1:]`.

    Returns:
        0 when every check passes, otherwise 1.
    """
    parser = argparse.ArgumentParser(description="專案完成驗收（交付或封存前）")
    parser.add_argument("--json", action="store_true", help="只輸出 JSON（不發版）")
    parser.add_argument("--preflight", action="store_true",
                        help="只跑快速檢查（不跑測試、不發版），幾秒內列出所有問題（agentctl release preflight，SPEC-007 R1.4）")
    parser.add_argument("--no-cache", action="store_true", help="不沿用測試結果快取，一定重跑完整測試")
    parser.add_argument("--verbose", action="store_true", help="列出每一個 ✅ 與 ☐ 項目，並顯示 check／審計的完整輸出")
    parser.add_argument("--tag", action="store_true", help="全部通過後發布：Unreleased → vX.Y.Z、升版、commit、打本機 tag")
    parser.add_argument("--bump", choices=["auto", "patch", "minor", "major"], default="auto",
                        help="發布的升版幅度（auto：有 Added 就 minor，否則 patch）")
    args = parser.parse_args(argv)
    config = load_config(ROOT)
    level = None
    if args.tag:
        changelog = ROOT / "CHANGELOG.md"
        text = changelog.read_text(encoding="utf-8") if changelog.exists() else ""
        level = release_bump(fragments.pending_entries(ROOT, text)) if args.bump == "auto" else args.bump
    verbose = args.verbose and not args.json
    stage("快速檢查（check、任務、文件、版本、CHANGELOG、完成定義）")
    results = run_checks(config, level, clean=args.tag, verbose=verbose)
    vuln_unknown = ""
    if args.tag:
        stage("依賴漏洞掃描")
        vuln_ok, vuln_text = vulnerability_item()
        if vuln_ok is None:
            vuln_unknown = vuln_text
        else:
            results.append((vuln_ok, vuln_text))
    report = dod.evaluate(ROOT, config)
    quick_ok = all(p for p, _ in results) and all(ok for ok, _, _ in report["results"])
    if args.preflight:
        if not args.tag:  # preflight checks the records as a release would (SPEC-012 R5)
            results.append(record_item())
        args.tag = False
        print(t('finish.preflight', ROOT))
    else:
        results.insert(1, tests_after_quick_checks(config, quick_ok, clean=args.tag, use_cache=not args.no_cache))
    if args.json:  # SPEC-004 R3.2
        items = [{"ok": p, "item": d} for p, d in results]
        items += [{"ok": ok, "item": f"{category}：{text}"} for ok, category, text in report["results"]]
        manual = [f"{category}：{text}" for category, text in report["manual"]]
        print(json.dumps({"ok": all(i["ok"] for i in items), "items": items, "manual": manual}, ensure_ascii=False))
        return 0 if all(i["ok"] for i in items) else 1
    print_report(results, report, vuln_unknown, verbose)
    for line in reminders(config):
        print(f"  💡 {line}")
    ok = all(p for p, _ in results) and all(ok for ok, _, _ in report["results"])
    if ok and args.tag:
        stage("發版：合併 CHANGELOG 片段、升版、commit、建立本機 tag")
        try:
            tag = release(config, args.bump)
        except release_tools.ReleaseError as exc:
            print(f"❌ {exc}")
            return 1
        print(t('finish.tagged', ROOT, tag=tag))
    print(t("finish.ready", ROOT) if ok else t("finish.not_ready", ROOT))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
