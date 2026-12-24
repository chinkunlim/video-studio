#!/usr/bin/env python3
"""ADR and known-issue tracker: numbered decision and bug records with index tables.

Purpose:
    Keeps "why did we decide X?" (Architecture Decision Records) and "what went wrong and
    why?" (known issues) in fixed places with stable IDs, so agents can reference them
    from code comments (`# Refs: ADR-003`), commits and session logs.

Commands:
    --add-adr <slug> --title "..."     Create `docs/adr/NNN-<slug>.md` and add a row to `DECISIONS.md`.
    --add-issue <slug> --title "..."   Create `docs/known-issues/NNN-<slug>.md` and add a row to `KNOWN_ISSUES.md`.
    New records follow the folder's `_TEMPLATE.md` ({{NUM}}, {{TITLE}}, {{DATE}}, {{AGENT}},
    {{TASK}}, {{SUMMARY}}, {{STATUS}} are filled in); a built-in format is used when it is missing.
    --list                             Print both index tables (default).

Usage:
    python3 .agents/skills/adr-issue-tracker/scripts/tracker_cli.py --add-adr cache-strategy \
        --title "Use in-memory LRU cache" --summary "API latency too high" --agent claude-code --task TASK-004
"""
from __future__ import annotations

import argparse
from datetime import date
import logging
import os
from pathlib import Path
import re
import sys

logger = logging.getLogger(__name__)

STATUS_MAP = {
    "open": "🔴 未解決 (Open)",
    "mitigated": "🟡 已規避 (Mitigated)",
    "resolved": "🟢 已根治 (Resolved)",
}
TEMPLATE_NAME = "_TEMPLATE.md"
FALLBACK_ADR = (
    "# ADR-{{NUM}}：{{TITLE}}\n\n- **狀態**：Accepted\n- **日期**：{{DATE}}\n- **Agent**：`{{AGENT}}`\n- **任務**：`{{TASK}}`\n\n"
    "## 1. 背景與問題\n\n{{SUMMARY}}\n\n## 2. 評估過的方案\n\nTODO\n\n## 3. 決策與理由\n\nTODO\n\n## 4. 影響與代價\n\nTODO\n"
)
FALLBACK_ISSUE = (
    "# ISSUE-{{NUM}}：{{TITLE}}\n\n- **狀態**：{{STATUS}}\n- **發現日期**：{{DATE}}\n- **Agent**：`{{AGENT}}`\n- **任務**：`{{TASK}}`\n\n"
    "## 1. 現象\n\n{{SUMMARY}}\n\n## 2. 根本原因\n\nTODO\n\n## 3. 修正或規避方式\n\nTODO（程式碼加註 `Refs: ISSUE-{{NUM}}`）\n\n## 4. 防回歸\n\nTODO\n"
)
ADR_INDEX_HEADER = "# 架構決策總表 (ADR Index)\n\n| ADR | 標題 | 狀態 | 日期 | 相關程式 |\n|---|---|---|---|---|\n"
ISSUE_INDEX_HEADER = "# 已知問題總表 (Known Issues Index)\n\n| ISSUE | 狀態 | 標題 | 現象 | 程式與測試 |\n|---|---|---|---|---|\n"
KINDS = {
    "adr": {"folder": "docs/adr", "index": "DECISIONS.md", "header": ADR_INDEX_HEADER, "fallback": FALLBACK_ADR, "prefix": "ADR"},
    "issue": {"folder": "docs/known-issues", "index": "KNOWN_ISSUES.md", "header": ISSUE_INDEX_HEADER, "fallback": FALLBACK_ISSUE, "prefix": "ISSUE"},
}


def tr(key: str, **values: object) -> str:
    """A framework message in the project's language (SPEC-017, ROADMAP R-10).

    Args:
        key: Message key in `.agents/lib/messages.py`.
        **values: Values for the message's fields.

    Returns:
        The message text (run from the project root, so its language setting applies).
    """
    lib = str(framework_lib(Path.cwd()))
    if lib not in sys.path:
        sys.path.insert(0, lib)
    import messages  # type: ignore

    return str(messages.t(key, Path.cwd(), **values))


def framework_lib(root: Path) -> Path:
    """Folder of the framework library: the project's own `.agents/lib`, else the shared copy (SPEC-009 R1.4).

    Args:
        root: Project root directory.

    Returns:
        `root/.agents/lib`, or `$AGENTCTL_FRAMEWORK_DIR/lib` when the project keeps no copy.
    """
    own = root / ".agents" / "lib"
    shared = os.environ.get("AGENTCTL_FRAMEWORK_DIR", "")
    return own if own.is_dir() or not shared else Path(shared) / "lib"


def find_root() -> Path:
    """Locate the project root (folder containing `.agents/project.toml`).

    Returns:
        The project root, or the current working directory when none is found.
    """
    current = Path.cwd().resolve()
    for candidate in (current, *current.parents, *Path(__file__).resolve().parents):
        if (candidate / ".agents" / "project.toml").exists():
            return candidate
    return current


def cell(text: str) -> str:
    """Escape text for a Markdown table cell.

    Args:
        text: Raw text.

    Returns:
        Text with `|` escaped and newlines replaced by spaces.
    """
    return text.replace("|", "\\|").replace("\n", " ")


def next_number(folder: Path) -> int:
    """Compute the next record number in a folder (`_TEMPLATE.md` and index files are ignored).

    Args:
        folder: `docs/adr` or `docs/known-issues`.

    Returns:
        Highest existing `NNN-*.md` number + 1 (at least 1).
    """
    nums = [int(m.group(1)) for f in folder.glob("[0-9][0-9][0-9]-*.md") if (m := re.match(r"^(\d{3})-", f.name))]
    return max([0, *nums]) + 1


def fill_section(content: str, heading: str, text: str) -> str:
    """Replace the first paragraph under `## <heading>` with `text`, taken literally.

    A function replacement keeps backslashes in `text` (regex notes such as `\\w`) as they are;
    a plain replacement string would treat them as escapes and crash (ISSUE-008 follow-up).

    Args:
        content: Record text rendered from the template.
        heading: Heading without `## `, e.g. `2. 根本原因`.
        text: Paragraph to put under it.

    Returns:
        Updated record text.
    """
    pattern = rf"## {re.escape(heading)}\n\n[^\n#]+"
    return re.sub(pattern, lambda _m: f"## {heading}\n\n{text}", content, count=1)


def slugify(slug: str) -> str:
    """Normalise a slug to lower-case ASCII words joined by `-`.

    Args:
        slug: User-supplied slug.

    Returns:
        Clean slug (`record` when nothing remains).
    """
    return re.sub(r"[^a-z0-9-]+", "-", slug.lower()).strip("-") or "record"


def append_index_row(index_file: Path, header: str, row: str) -> None:
    """Append a row to an index table, creating the index when missing.

    Args:
        index_file: `DECISIONS.md` or `KNOWN_ISSUES.md`.
        header: Header used when the file must be created.
        row: Markdown table row.
    """
    text = index_file.read_text(encoding="utf-8") if index_file.exists() else header
    index_file.write_text(text.rstrip() + "\n" + row + "\n", encoding="utf-8")


def render_record(folder: Path, fallback: str, values: dict[str, str]) -> str:
    """Fill the folder's `_TEMPLATE.md` (or the built-in fallback) with record values.

    Args:
        folder: `docs/adr` or `docs/known-issues`.
        fallback: Template used when the folder has no `_TEMPLATE.md`.
        values: Placeholder name -> value, e.g. `{"NUM": "003", "TITLE": "..."}`.

    Returns:
        The rendered Markdown.
    """
    template_file = folder / TEMPLATE_NAME
    text = template_file.read_text(encoding="utf-8") if template_file.exists() else fallback
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def create_record(root: Path, kind: str, args: argparse.Namespace) -> Path:
    """Create a numbered ADR or ISSUE file from the template and add it to the index.

    Args:
        root: Project root.
        kind: `adr` or `issue`.
        args: Parsed arguments (`add_adr` / `add_issue`, `title`, `summary`, `status`, `agent`, `task`, etc.).

    Returns:
        Path of the new record.
    """
    spec = KINDS[kind]
    folder = root / spec["folder"]
    folder.mkdir(parents=True, exist_ok=True)
    num = f"{next_number(folder):03d}"
    target = folder / f"{num}-{slugify(args.add_adr if kind == 'adr' else args.add_issue)}.md"
    today = date.today().isoformat()
    status = STATUS_MAP[args.status] if kind == "issue" else "Accepted"
    values = {
        "NUM": num, "TITLE": args.title, "DATE": today, "AGENT": args.agent or "-", "TASK": args.task or "-",
        "SUMMARY": args.summary or "TODO", "STATUS": status,
    }
    content = render_record(folder, spec["fallback"], values)
    if kind == "issue":
        if getattr(args, "cause", None):
            content = fill_section(content, "2. 根本原因", args.cause)
        if getattr(args, "fix", None):
            content = fill_section(content, "3. 修正或規避方式", f"{args.fix}（相關程式碼註解加 `Refs: ISSUE-{num}`）")
        if getattr(args, "prevention", None):
            content = fill_section(content, "4. 防回歸", args.prevention)
    elif kind == "adr":
        if getattr(args, "decision", None):
            content = fill_section(content, "3. 決策與理由", args.decision)
        if getattr(args, "consequences", None):
            content = fill_section(content, "4. 影響與代價", args.consequences)

    target.write_text(content, encoding="utf-8")
    link = f"[{spec['prefix']}-{num}]({target.name})"
    code_refs = getattr(args, "code_refs", "") or "TODO"
    row = (
        f"| {link} | {cell(args.title)} | {status} | {today} | {cell(code_refs)} |" if kind == "adr"
        else f"| {link} | {status} | {cell(args.title)} | {cell(args.summary or '-')} | {cell(code_refs)} |"
    )
    append_index_row(folder / spec["index"], spec["header"], row)
    logger.info("Created %s record: %s", kind.upper(), target)
    return target


def link_roadmap(root: Path, record_id: str, title: str) -> str:
    """Open a ROADMAP item for a new record (`--roadmap`, SPEC-003 R4.5).

    Args:
        root: Project root.
        record_id: `ADR-NNN` or `ISSUE-NNN`.
        title: Record title.

    Returns:
        The new `R-NN` id, or "" when the project has no ROADMAP.
    """
    road = root / "docs" / "ROADMAP.md"
    if not road.is_file():
        print(tr('tracker.no_roadmap'))
        return ""
    sys.path.insert(0, str(framework_lib(root)))
    import roadmap

    category = "決策" if record_id.startswith("ADR") else "問題"
    ids = roadmap.append(road, [(category, f"{record_id} {cell(title)}")], f"{record_id} {date.today().isoformat()}")
    return ids[0] if ids else ""


def supersede(root: Path, old_id: str, new_id: str, new_file: Path) -> list[str]:
    """Mark an ADR as superseded and list the ROADMAP items that mention it (`--supersedes`, R4.5).

    Args:
        root: Project root.
        old_id: ADR being replaced, e.g. `ADR-003`.
        new_id: The new ADR's id.
        new_file: The new ADR file (gets a link back to the old one).

    Returns:
        ROADMAP lines that mention `old_id` (to review), empty when none.

    Raises:
        FileNotFoundError: When `old_id` does not exist.
    """
    folder = root / KINDS["adr"]["folder"]
    old = next(folder.glob(f"{old_id[4:]}-*.md"), None)
    if old is None:
        raise FileNotFoundError(f"找不到 {old_id}")
    text = re.sub(r"(\*\*狀態\*\*[：:]\s*)[^<\n]+", lambda m: f"{m.group(1)}Superseded by {new_id} ", old.read_text(encoding="utf-8"), count=1)
    old.write_text(text.rstrip("\n") + f"\n\n- 已被 [{new_id}]({new_file.name}) 取代（{date.today().isoformat()}）。\n", encoding="utf-8")
    index = folder / KINDS["adr"]["index"]
    if index.is_file():
        rows = index.read_text(encoding="utf-8").split("\n")
        rows = [r.replace("Accepted", f"Superseded by {new_id}") if f"]({old.name})" in r else r for r in rows]
        index.write_text("\n".join(rows), encoding="utf-8")
    new_text = new_file.read_text(encoding="utf-8").rstrip("\n")
    new_file.write_text(new_text + f"\n\n- 取代 [{old_id}]({old.name})。\n", encoding="utf-8")
    road = root / "docs" / "ROADMAP.md"
    return [ln for ln in road.read_text(encoding="utf-8").splitlines() if old_id in ln] if road.is_file() else []


def print_indexes(root: Path) -> None:
    """Print both index tables.

    Args:
        root: Project root.
    """
    for rel in ("docs/adr/DECISIONS.md", "docs/known-issues/KNOWN_ISSUES.md"):
        path = root / rel
        if path.exists():
            print(f"\n=== {rel} ===\n{path.read_text(encoding='utf-8')}")


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments to parse; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser(description="ADR 與 Known Issues 編號紀錄工具")
    parser.add_argument("--add-adr", metavar="SLUG", help="新增 ADR（英文短代稱，例如 cache-strategy）")
    parser.add_argument("--add-issue", metavar="SLUG", help="新增 ISSUE（英文短代稱，例如 api-timeout）")
    parser.add_argument("--title", default="未命名紀錄", help="標題")
    parser.add_argument("--summary", default="", help="背景（ADR）或現象（ISSUE）")
    parser.add_argument("--cause", default="", help="ISSUE 根本原因")
    parser.add_argument("--fix", default="", help="ISSUE 修正方式")
    parser.add_argument("--prevention", default="", help="ISSUE 防回歸測試/說明")
    parser.add_argument("--decision", default="", help="ADR 決策與理由")
    parser.add_argument("--consequences", default="", help="ADR 影響與代價")
    parser.add_argument("--code-refs", default="", help="相關程式碼或測試路徑（寫入總表）")
    parser.add_argument("--status", type=str.lower, choices=list(STATUS_MAP), default="open", help="ISSUE 狀態（大小寫不拘）")
    parser.add_argument("--agent", default="", help="記錄者 Agent 名稱")
    parser.add_argument("--task", default="", help="相關任務編號")
    parser.add_argument("--list", action="store_true", help="列出總表")
    parser.add_argument("--roadmap", action="store_true", help="同時在 docs/ROADMAP.md 開一個 R-NN 項目")
    parser.add_argument("--supersedes", default="", metavar="ADR-NNN", help="新 ADR 取代這份舊 ADR（舊的改狀態並互相連結）")
    args = parser.parse_args(argv)
    root = find_root()
    if not (args.add_adr or args.add_issue):
        print_indexes(root)
        return 0
    kind = "adr" if args.add_adr else "issue"
    if args.supersedes and kind == "adr" and not next((root / KINDS["adr"]["folder"]).glob(f"{args.supersedes[4:]}-*.md"), None):
        print(tr('tracker.no_superseded', supersedes=args.supersedes))
        return 1
    sys.path.insert(0, str(framework_lib(root)))
    try:
        import records_io  # number, file and index row in one lock (SPEC-011 R8)
    except ImportError:  # a framework older than SPEC-011
        records_io = None
    if records_io is None:
        target = create_record(root, kind, args)
    else:
        with records_io.records_lock(root):
            target = create_record(root, kind, args)
    record_id = f"{KINDS[kind]['prefix']}-{target.name[:3]}"
    print(tr('tracker.created', path=target.relative_to(root)))
    if args.roadmap:
        rid = link_roadmap(root, record_id, args.title)
        if rid:
            print(tr('tracker.roadmap_added', rid=rid))
    if args.supersedes and kind == "adr":
        affected = supersede(root, args.supersedes, record_id, target)
        print(tr('tracker.superseded', supersedes=args.supersedes, record_id=record_id))
        for line in affected:
            print(tr('tracker.roadmap_affected', line=line))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
