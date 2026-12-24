#!/usr/bin/env python3
"""Read documents by ID, count rule hits, measure what every conversation loads, map user words to commands.

Usage (through agentctl):
    python3 scripts/agentctl.py docs show <ID> [<sub-ID>] [--file PATH]   # SPEC-003 R0.7, ADR-005, RULE-CORE-001, A2
    python3 scripts/agentctl.py docs lint [...]                          # see docs_lint.py
    python3 scripts/agentctl.py docs stats [--json]                      # rule hits (SPEC-003 R8.26)
    python3 scripts/agentctl.py context report [--json]                  # always-loaded sizes (SPEC-003 R8.15)
    python3 scripts/agentctl.py help [<words>]                           # user words -> command (SPEC-003 R8.6)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shlex
import subprocess
import sys
from collections import Counter
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))
sys.path.insert(0, str(FW / "bin"))

from messages import t  # noqa: E402
import rule_registry  # noqa: E402
from project_config import load_config  # noqa: E402

logger = logging.getLogger(__name__)
LIVE_START, LIVE_END = "<!-- LIVE_STATE_START -->", "<!-- LIVE_STATE_END -->"
A = "python3 scripts/agentctl.py"
INTENTS: list[tuple[str, str]] = [
    ("開工、接手、繼續上次的（每次對話開始）", f"{A} status --brief"),
    ("小改動、小工具、修個小 bug（不需要規格）", f'{A} quick "標題" --agent <名字>（feature 級任務卡＋TDD 四步，不需 SPEC 與計畫）'),
    ("新工作、新功能", f'{A} task create "標題" --agent <名字> --scope <feature|module|system>'),
    ("接手 TASK-NNN", f"{A} task claim TASK-NNN --agent <名字>"),
    ("檢查一下、跑測試", f"{A} check --tests（開發途中可加 --changed）"),
    ("只跑相關的測試、改完快速確認", f"{A} test --changed（graphify → import 找相關測試；核心修改會跑全部；--json 給 Agent 解析）"),
    ("存檔、commit", f"{A} commit --agent <名字> --model <模型>（訊息用英文）"),
    ("去上課、先暫停、等一下回來", f'{A} pause "<English reason>"'),
    ("換人做、交給 Antigravity", f"{A} task handoff TASK-NNN --to <agent> --done-items ... --todo-items ..."),
    ("暫停這個任務、等我測試", f'{A} task defer|wait-user TASK-NNN --reason "..."'),
    ("結束對話、收工、手工、今天先這樣", f"先更新所有 md（session-closeout skill），再 {A} closeout --agent <名字> --goal ... --next ... "
     "--habit project:…／template:…／check:…／skill:<名稱>:…／conflict:…"),
    ("發版並更新、發版並更新各專案（母版）", f"（在母版）{A} release ship --yes → python3 scripts/update_all.py 預覽 → "
     "--apply --yes（只在本機 commit）→ 列出各專案待推送的 commit，使用者同意後才推送"),
    ("更新各專案、更新所有專案的框架（母版）", "（在母版）python3 scripts/update_all.py 先預覽，同意後 --apply --yes；"
     "--only／--exclude 選專案，lifecycle = paused／archived 的專案自動略過"),
    ("推上去、推送、推送並等 CI", f"先列出未推送的 commit 並確認，同意後 {A} commit --push --wait-ci（推送後等 CI 結果）"),
    ("出版本、專案完成了", f"{A} finish（依規模檢查完成定義；成功只印 ❌ 與統計，--verbose 列出全部）"),
    ("發版前先檢查、發版會不會過", f"{A} release preflight（幾秒內列出所有快速檢查的問題；不跑測試、不升版）"),
    ("發版、出新版", f"{A} release prepare --bump <patch|minor|major>（= finish --tag：快速檢查 → 測試（同一份程式碼已通過就沿用）→ 升版 → 本機 tag）"),
    ("發版並推送、推送發版、推 tag", f"{A} release push 先預覽，使用者同意再加 --yes（分支與 tag 一起推送並等 CI；失敗只往前修）"),
    ("一次發版推送並建立 Release", f"{A} release ship 先預覽三個步驟，使用者同意推送與發布後 {A} release ship --yes"),
    ("記錄驗收結果、記下這個決定", f'{A} task note TASK-NNN "<內容>"（寫進任務卡，對話被壓縮也不會遺失）'),
    ("寫 ADR、做了架構取捨", f'{A} adr new <slug> --title "..." --summary ... --decision ...（--status Proposed 為草稿）；改狀態 {A} adr status ADR-NNN <狀態>'),
    ("找到錯誤根因、寫 ISSUE", f'{A} issue new <slug> --title "..." --symptom ... --cause ... --fix ... --test tests/test_x.py::test_y；'
     f'修好後 {A} issue status ISSUE-NNN resolved（防回歸的測試要存在）'),
    ("列出 ADR、列出已知問題、列出規格", f"{A} adr list／{A} issue list／{A} spec list"),
    ("寫規格、改規格狀態", f'{A} spec new "<標題>" --slug <english-slug>；{A} spec status SPEC-NNN <Draft|Approved|Implemented>'),
    ("commit 被擋：修正沒有 ISSUE、決策沒有 ADR", "先 agentctl issue new／adr new 並在訊息寫編號；真的不需要：commit --no-issue \"原因\"／--no-adr \"原因\"（SPEC-012）"),
    ("規格做完、結束規格、規格完成", f"{A} spec done SPEC-NNN（場景都有測試才會把規格、計畫、任務一起改成完成）"),
    ("ROADMAP 新增、改狀態", f'{A} roadmap add <類別> "<項目>"；{A} roadmap set R-NN <狀態> --note "..."'),
    ("計畫步驟完成、勾選計畫", f"{A} plan done PLAN-NNN <步驟...>（--all 全部勾選並改成完成）"),
    ("補文件反向連結", f"{A} docs fix（commit 時也會自動補）"),
    ("看新專案會產生什麼（母版）", f"{A} probe --with api,db,web（--keep 保留暫時的專案）"),
    ("總控台 CSP 驗收、檢查總控台網頁", "用 Claude 內建瀏覽器開 http://127.0.0.1:8766/（preview_start template-web-ui），"
     "把 tests/e2e/hub_csp_probe.js 的內容交給 javascript_tool 執行，回傳 violations、errors、tabs"),
    ("專案變大了、升級、降級、改規模", f'{A} scale show；{A} scale set <feature|module|system>（先看 dry-run，降級加 --reason "..."，確認後 --yes）'),
    ("這次工作算多大、改工作規模", f'{A} task scope TASK-NNN <feature|module|system> --reason "..."'),
    ("工作跑到哪了、是不是卡住了", f"{A} runs（列出執行與可能卡住的）；{A} runs <run_id> --tail 50（進度與該次 log）"),
    ("CI 過了嗎、等 CI", f"{A} ci --wait（只讀）"),
    ("發 GitHub Release", f"{A} release vX.Y.Z（先預覽；使用者同意且 tag 已推送後加 --yes）"),
    ("文件連結對不對、文件聯動檢查", f"{A} docs check（必須修的項目沒清完，closeout 不會執行）"),
    ("規格的場景都有測試嗎（spec trace）", f"{A} spec trace（測試 docstring 標 @spec SPEC-NNN Sx）"),
    ("寫計畫、多角色計畫", f'{A} plan "<標題>" --scope <module|system> --task TASK-NNN'),
    ("啟用 skill 草稿", f"{A} skill list；{A} skill promote <名稱>（先預覽，使用者同意後 --yes）"),
    ("整理回饋", "（在母版）python3 scripts/hub.py feedback-consolidate"),
    ("刪掉測試檔", f'{A} commit --reason "<為什麼刪>" --refs ISSUE-NNN'),
    ("做一個網頁、給 Open WebUI / Ollama / Agent 用", "先依 LOCAL_AI_ENVIRONMENT.md §2 的清單確認，再做 FastAPI + MCP（RULE-CORE-013）"),
    ("架構合規嗎、專案健檢、全面掃描、有沒有更新", f"{A} scan"),
    ("專案結束、交接給別人、保留對話紀錄", "python3 scripts/agentctl.py conversations bundle（--encrypt 加密逐字稿；交接包在 DATA_DIR/handover/）"),
    ("上一次對話沒收尾、別人做到一半的檔案", "python3 scripts/agentctl.py status --brief（依任務卡分組）；commit 只提交自己的：commit --paths <檔案…>"),
    ("測試太慢、平行跑測試", "python3 scripts/agentctl.py test --parallel [N]（每個測試類別一個程序）"),
    ("編號重複、合併後 ISSUE／ADR／SPEC／任務撞號", "python3 scripts/agentctl.py records check；records renumber <較新的檔案>（SPEC-011）"),
    ("框架在哪裡、執行框架腳本、hook 找不到框架", "python3 scripts/agentctl.py framework path；framework exec <腳本> [參數]（SPEC-009）"),
    ("框架移出專案、框架模式、external、vendored、切回複製進專案",
     "python3 scripts/agentctl.py framework mode external|vendored（預設預覽，--yes 執行；external 用 ~/.cache/agentctl/<版本>/）"),
    ("結案前稽核、對話紀錄有沒有漏記 ADR 或 ISSUE", "python3 scripts/agentctl.py framework exec audit_project_integrity.py（--fix 補建；agentctl finish 會自動執行）"),
    ("環境怪怪的、換電腦了", f"{A} doctor --fix"),
    ("讀某一節規格或決策", f"{A} docs show SPEC-NNN R1.2 / ADR-NNN / RULE-CORE-001"),
    ("規範體檢", f"{A} docs lint（--semantic 產生語意建議報告）"),
    ("目前載入多少內容", f"{A} context report"),
    ("token 用太多、Agent 環境有沒有重複、skill 重疊", f"{A} doctor --agents（重複 hook、同名或失效的全域 skill、MCP 數量、常駐字數；--json）"),
]


COMMON_INTENTS = ("開工", "檢查一下", "存檔、commit", "推上去", "發版並更新", "收工")


def find_one(folder: Path, number: str) -> Path | None:
    """Find `NNN-*.md` in a folder.

    Args:
        folder: Folder such as `docs/specs`.
        number: Three-digit number.

    Returns:
        The file, or None.
    """
    return next(iter(sorted(folder.glob(f"{number}-*.md"))), None)


def block_after(lines: list[str], start: int) -> str:
    """Return the bullet block starting at `start` (until the next bullet at the same or lower indent).

    Args:
        lines: File lines.
        start: Index of the first line of the block.

    Returns:
        The block text.
    """
    indent = len(lines[start]) - len(lines[start].lstrip())
    out = [lines[start]]
    for line in lines[start + 1:]:
        stripped = line.lstrip()
        if line.startswith("#") or (stripped.startswith(("- ", "* ")) and len(line) - len(stripped) <= indent):
            break
        out.append(line)
    return "\n".join(out).rstrip()


def show_spec(number: str, sub: str) -> str:
    """Show a spec, or one requirement / scenario of it.

    Args:
        number: Three-digit spec number.
        sub: Requirement or scenario ID such as `R0.7` or `S5`; empty for the whole file.

    Returns:
        Text, or an empty string when not found.
    """
    path = find_one(ROOT / "docs" / "specs", number)
    if path is None:
        return ""
    lines = path.read_text(encoding="utf-8").splitlines()
    if not sub:
        return "\n".join(lines)
    pattern = re.compile(rf"^\s*[-*]\s+\*\*{re.escape(sub)}(?![\d.])")
    start = next((i for i, ln in enumerate(lines) if pattern.match(ln)), None)
    return block_after(lines, start) if start is not None else ""


def show_rule(rule_id: str) -> str:
    """Show a rule definition.

    Args:
        rule_id: ID such as `RULE-CORE-001`.

    Returns:
        `file:Lnn` and the rule block, or an empty string.
    """
    import docs_lint  # noqa: E402

    rule = next((r for r in docs_lint.collect_rules(ROOT) if r.rule_id == rule_id), None)
    if rule is None:
        return ""
    lines = (ROOT / rule.file).read_text(encoding="utf-8").splitlines()
    return f"{rule.file}:L{rule.line}\n{block_after(lines, rule.line - 1)}"


def show_heading(path: Path, item: str) -> str:
    """Show a `### <item>.` section of a Markdown file (TEMPLATE_FEEDBACK items such as `A2`).

    Args:
        path: Markdown file.
        item: Item ID.

    Returns:
        The section, or an empty string.
    """
    if not path.exists():
        return ""
    text = path.read_text(encoding="utf-8")
    match = re.search(rf"^### {re.escape(item)}[.．\s].*?(?=^#{{2,3}} |\Z)", text, re.M | re.S)
    return match.group(0).rstrip() if match else ""


def show(ident: str, sub: str = "", file: str = "") -> str:
    """Dispatch `docs show` by ID shape.

    Args:
        ident: SPEC-NNN, ADR-NNN, ISSUE-NNN, RULE-…, or a feedback item such as `A2`.
        sub: Optional requirement / scenario ID for specs.
        file: Markdown file for feedback items (default `docs/TEMPLATE_FEEDBACK.md`).

    Returns:
        Text, or an empty string when not found.
    """
    kind = re.match(r"(SPEC|ADR|ISSUE)-(\d{3})$", ident)
    if kind and kind.group(1) == "SPEC":
        return show_spec(kind.group(2), sub)
    if kind:
        folder = ROOT / "docs" / ("adr" if kind.group(1) == "ADR" else "known-issues")
        path = find_one(folder, kind.group(2))
        return path.read_text(encoding="utf-8") if path else ""
    if ident.startswith("RULE-"):
        return show_rule(ident)
    return show_heading(Path(file) if file else ROOT / "docs" / "TEMPLATE_FEEDBACK.md", ident)


def rule_stats() -> Counter:
    """Count rule hits recorded in `DATA_DIR/logs/rule-hits.jsonl`.

    Returns:
        Rule ID -> number of hits.
    """
    path = rule_registry.hits_file(ROOT)
    counts: Counter = Counter()
    if path is None or not path.exists():
        return counts
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            counts[json.loads(line)["rule"]] += 1
        except (ValueError, KeyError):
            continue
    return counts


def board_lines(root: Path) -> int:
    """Lines an agent reads from the board at start: live section plus the newest handoff entry.

    Args:
        root: Project root directory.

    Returns:
        Line count (0 without a board).
    """
    board = root / ".agents" / "handoff" / "LATEST.md"
    if not board.exists():
        return 0
    text = board.read_text(encoding="utf-8")
    live = text.split(LIVE_START, 1)[-1].split(LIVE_END, 1)[0] if LIVE_START in text else ""
    entries = text.split(LIVE_END, 1)[-1].split("\n### ")[1:]
    return len(live.strip().splitlines()) + (len(entries[0].strip().splitlines()) + 1 if entries else 0)


def skill_descriptions(root: Path) -> int:
    """Total length of the skill descriptions every conversation loads.

    Args:
        root: Project root directory.

    Returns:
        Characters.
    """
    total = 0
    for skill in (root / ".agents" / "skills").glob("*/SKILL.md"):
        front = skill.read_text(encoding="utf-8").split("---")
        total += len(front[1]) if len(front) > 2 else 0
    return total


def mcp_chars(root: Path, command: str) -> int | None:
    """Measure the MCP tool descriptions and input schemas an agent loads (SPEC-010 R13).

    The framework uses only the standard library, so the project's own Python measures its server:
    `[context] mcp_measure` is a command that prints one number.

    Args:
        root: Project root directory.
        command: The measuring command ("" when the project has not set one).

    Returns:
        Characters, or None when there is no command or it failed.
    """
    if not command.strip():
        return None
    try:
        res = subprocess.run(shlex.split(command), cwd=root, capture_output=True, text=True, timeout=120, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("mcp measure failed: %s", exc)
        return None
    numbers = re.findall(r"^\d+$", res.stdout, re.M)
    return int(numbers[-1]) if res.returncode == 0 and numbers else None


def context_report(root: Path) -> dict:
    """Measure what every conversation loads, against the `[context]` budgets.

    Args:
        root: Project root directory.

    Returns:
        Report dict (sizes, limits, volatile hits, `within_limits`).
    """
    import docs_lint  # noqa: E402

    limits = load_config(root).get("context", {})
    agents = root / "AGENTS.md"
    agents_chars = len(agents.read_text(encoding="utf-8")) if agents.exists() else 0
    skills = skill_descriptions(root)
    std = root / "docs" / "standards"
    report = {
        "agents_md_chars": agents_chars,
        "skill_description_chars": skills,
        "always_loaded_chars": agents_chars + skills,
        "board_lines": board_lines(root),
        "volatile": [f"{rel}: {hit}" for rel, hit in docs_lint.volatile_hits(root)],
        "modules": {p.relative_to(std).as_posix(): len(p.read_text(encoding="utf-8")) for p in sorted(std.rglob("*.md"))},
        "limits": limits,
    }
    import agent_env  # noqa: E402  (global skills: shown, never part of the pass/fail budget — SPEC-004 R4.5)

    others = [g for g in agent_env.global_skills(Path.home()) if g["name"] not in agent_env.project_skills(root)]
    report["global_skill_chars"] = sum(g["chars"] for g in others)
    report["global_skill_count"] = len(others)
    report["mcp_chars"] = mcp_chars(root, str(limits.get("mcp_measure", "")))
    report["within_limits"] = (
        (report["mcp_chars"] is None or report["mcp_chars"] <= int(limits.get("mcp_max_chars", 8000)))
        and agents_chars <= int(limits.get("agents_md_max_chars", 4000))
        and report["always_loaded_chars"] <= int(limits.get("always_loaded_max_chars", 12000))
        and report["board_lines"] <= int(limits.get("board_max_lines", 40))
        and not report["volatile"]
    )
    return report


def print_context(report: dict) -> None:
    """Print a context report for humans.

    Args:
        report: Output of `context_report()`.
    """
    lim = report["limits"]
    print(t('context.agents_md', ROOT, agents_md_chars=report['agents_md_chars'], agents_md_max_chars=lim.get('agents_md_max_chars')))
    print(t('context.skills', ROOT, skill_description_chars=report['skill_description_chars'], always_loaded_chars=report['always_loaded_chars'], always_loaded_max_chars=lim.get('always_loaded_max_chars')))
    if report.get("mcp_chars") is not None:
        print(t('context.mcp', ROOT, mcp_chars=report['mcp_chars'], mcp_max_chars=lim.get('mcp_max_chars', 8000)))
    elif lim.get("mcp_measure"):
        print(t('context.mcp_failed', ROOT))
    print(t('context.global_skills', ROOT, global_skill_count=report.get('global_skill_count', 0), global_skill_chars=report.get('global_skill_chars', 0)))
    print(t('context.board', ROOT, board_lines=report['board_lines'], board_max_lines=lim.get('board_max_lines')))
    for hit in report["volatile"]:
        print(t('context.volatile', ROOT, hit=hit))
    print(t('context.modules', ROOT, modules_count=len(report['modules']), modules_chars=sum(report['modules'].values())))
    print(t("context.within", ROOT) if report["within_limits"] else t("context.over", ROOT))


def print_help(words: str) -> None:
    """Print the user-words -> command table (framework rows plus `[help] intents`).

    Args:
        words: Optional filter; rows whose words contain it are shown.
    """
    extra = [(str(i.get("words", "")), str(i.get("command", ""))) for i in load_config(ROOT).get("help", {}).get("intents", [])]
    table = INTENTS + extra
    if not words:  # the few intents used every day first (third review: 26 commands, 5-6 daily intents)
        print(t("docs.help_common", ROOT))
        for phrase in COMMON_INTENTS:
            row = next((r for r in table if phrase in r[0]), None)
            if row:
                print(f"  「{row[0]}」 → {row[1]}")
        print(t("docs.help_all", ROOT))
    rows = [r for r in table if not words or phrase_matches(words, r)]
    if words and not rows:  # ISSUE-060: say so, and show only the closest rows instead of the whole table
        print(t("docs.help_no_match", ROOT, words=words))
        rows = closest_rows(words, table)
    for said, command in rows:
        print(f"「{said}」 → {command}")
    if not words:
        print(t('docs.subcommands', ROOT, command=A))


def phrase_matches(words: str, row: tuple[str, str]) -> bool:
    """Whether what the user said matches one row of the help table (ISSUE-060).

    Each phrase in the row (split at 、 and parentheses) matches when it appears in the user's words or the
    words appear in it; the command text matches on a plain substring.

    Args:
        words: What the user said.
        row: `(phrases, command)`.

    Returns:
        True on a match.
    """
    phrases = [p.strip() for p in re.split(r"[、（）()／/]", row[0]) if len(p.strip()) >= 2]
    return words in row[1] or any(p in words or words in p for p in phrases)


def closest_rows(words: str, table: list[tuple[str, str]], limit: int = 5) -> list[tuple[str, str]]:
    """The rows sharing the most characters with the user's words.

    Args:
        words: What the user said.
        table: Help rows.
        limit: How many to return.

    Returns:
        Up to `limit` rows with at least one shared character, best first.
    """
    wanted = set(words)
    scored = sorted(((len(wanted & set(said)), index) for index, (said, _cmd) in enumerate(table)), reverse=True)
    return [table[index] for score, index in scored[:limit] if score > 0]


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    command, rest = (args[0], args[1:]) if args else ("", [])
    if command == "lint":
        import docs_lint  # noqa: E402

        return docs_lint.main(rest)
    if command == "help":
        print_help(" ".join(rest))
        return 0
    if command == "fix":  # add missing back-links (SPEC-007 R2.6)
        import docs_check  # noqa: E402

        return docs_check.main(["--fix", *rest])
    if command == "check":  # document linkage (SPEC-003 R4.4)
        import docs_check  # noqa: E402

        return docs_check.main(rest)
    parser = argparse.ArgumentParser(prog=f"agentctl docs {command}")
    parser.add_argument("ident", nargs="?", default="")
    parser.add_argument("sub", nargs="?", default="")
    parser.add_argument("--file", default="")
    parser.add_argument("--json", action="store_true")
    opts = parser.parse_args(rest)
    if command == "show":
        text = show(opts.ident, opts.sub, opts.file)
        print(text or t("docs.not_found", ROOT, ident=opts.ident, sub=opts.sub).rstrip())
        return 0 if text else 1
    if command == "stats":
        counts = rule_stats()
        print(json.dumps(dict(counts.most_common()), ensure_ascii=False) if opts.json else
              "\n".join(f"{rule}: {n}" for rule, n in counts.most_common()) or "（尚無規則命中紀錄）")
        return 0
    if command == "context":
        report = context_report(ROOT)
        print(json.dumps(report, ensure_ascii=False, indent=2)) if opts.json else print_context(report)
        return 0 if report["within_limits"] else 1
    print(t('docs.usage', ROOT), file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
