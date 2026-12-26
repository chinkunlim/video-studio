#!/usr/bin/env python3
"""Write project state with commands instead of hand edits (SPEC-007 R2.2–R2.5).

Purpose:
    Decisions, issues, specs, roadmap items and plan steps live in Markdown files and index
    tables. Editing them by hand means an agent must remember each format, and a conversation
    that gets compacted loses whatever was only "remembered". These commands change the record
    and its index row together, so the files stay the single source of truth.

    Local document state is written directly (it is in git and can be reverted); nothing here
    talks to the network.

Usage:
    agentctl adr new <slug> --title "..." [--status Proposed] [tracker_cli options]
    agentctl adr status ADR-NNN <Proposed|Accepted|Deprecated|"Superseded by ADR-NNN">
    agentctl adr list
    agentctl issue new <slug> --title "..." [--status open|mitigated|resolved] [tracker_cli options]
    agentctl issue status ISSUE-NNN <open|mitigated|resolved>   (resolved needs an existing regression test)
    agentctl issue new <slug> --title T --symptom S --cause C --fix F --test tests/test_x.py::test_y
    agentctl spec done SPEC-NNN                              (every scenario tested → spec, plans, tasks done)
    agentctl issue list
    agentctl spec new "<title>" --slug <english-slug>
    agentctl spec status SPEC-NNN <Draft|Approved|Implemented|Deprecated>
    agentctl spec trace [spec_trace options]
    agentctl roadmap add <類別> "<項目>" [--source "..."]
    agentctl roadmap set R-NN <狀態> [--note "..."]
    agentctl plan done PLAN-NNN <step...> | --all
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))
from messages import t  # noqa: E402
import records_io  # noqa: E402  (atomic writes + records lock, SPEC-011)
import state_flow  # noqa: E402  (same folder: multi-step flows, SPEC-010)

logger = logging.getLogger(__name__)
TRACKER = ROOT / ".agents" / "skills" / "adr-issue-tracker" / "scripts" / "tracker_cli.py"
STATUS_LINE = re.compile(r"^(- \*\*狀態\*\*：)([^\n]*?)(\s*<!--.*-->)?$", re.M)
ISSUE_STATUS = {"open": "🔴 未解決 (Open)", "mitigated": "🟡 已規避 (Mitigated)", "resolved": "🟢 已根治 (Resolved)"}


class StateError(Exception):
    """A record, index row or value that does not exist."""


@dataclass(frozen=True)
class Kind:
    """Where one kind of record lives.

    Attributes:
        prefix: Id prefix, e.g. `ADR`.
        folder: Repo-relative folder of the records.
        index: Index file name inside the folder.
        column: Index of the status cell in a table row (0 = first cell).
    """

    prefix: str
    folder: str
    index: str
    column: int


KINDS = {
    "adr": Kind("ADR", "docs/adr", "DECISIONS.md", 2),
    "issue": Kind("ISSUE", "docs/known-issues", "KNOWN_ISSUES.md", 1),
    "spec": Kind("SPEC", "docs/specs", "SPECS.md", 1),
}


def record_path(kind: Kind, ident: str) -> Path:
    """The file of one record.

    Args:
        kind: Record kind.
        ident: Id such as `ISSUE-018` (or just `018`).

    Returns:
        Path of `NNN-*.md`.

    Raises:
        StateError: When no such record exists.
    """
    number = ident.upper().removeprefix(f"{kind.prefix}-")
    found = sorted((ROOT / kind.folder).glob(f"{number}-*.md")) if re.fullmatch(r"\d{3}", number) else []
    if not found:
        raise StateError(f"找不到 {kind.prefix}-{number}（{kind.folder}/{number}-*.md）")
    return found[0]


def status_value(kind_name: str, value: str) -> str:
    """Validate a status and turn it into the text written in the files.

    Args:
        kind_name: `adr`, `issue` or `spec`.
        value: Status given on the command line.

    Returns:
        Text to write.

    Raises:
        StateError: When the status is not allowed for this kind.
    """
    if kind_name == "issue":
        if value.lower() not in ISSUE_STATUS:
            raise StateError(f"ISSUE 狀態只能是 {', '.join(ISSUE_STATUS)}")
        return ISSUE_STATUS[value.lower()]
    allowed = {"adr": ("Proposed", "Accepted", "Deprecated", "Superseded"), "spec": ("Draft", "Approved", "Implemented", "Deprecated")}
    for word in allowed[kind_name]:  # any case works: `accepted`, `ACCEPTED`, `Superseded by ADR-013`
        if value.lower().startswith(word.lower()):
            return word + value[len(word):]
    raise StateError(f"{kind_name.upper()} 狀態只能是 {', '.join(allowed[kind_name])}（大小寫不拘）")


def set_header_status(path: Path, value: str) -> None:
    """Rewrite the `- **狀態**：` line of a record, keeping its trailing comment.

    Args:
        path: Record file.
        value: New status text.

    Raises:
        StateError: When the record has no status line.
    """
    text = path.read_text(encoding="utf-8")
    new, count = STATUS_LINE.subn(lambda m: f"{m.group(1)}{value}{m.group(3) or ''}", text, count=1)
    if not count:
        raise StateError(f"{path.name} 沒有「- **狀態**：」這一行")
    path.write_text(new, encoding="utf-8")


def set_index_status(kind: Kind, path: Path, value: str) -> None:
    """Rewrite the status cell of the record's row in the index table.

    Args:
        kind: Record kind.
        path: Record file (its name identifies the row).
        value: New status text.

    Raises:
        StateError: When the index has no row for this record.
    """
    index = ROOT / kind.folder / kind.index
    lines = index.read_text(encoding="utf-8").split("\n")
    for i, line in enumerate(lines):
        if line.startswith("|") and f"({path.name})" in line:
            cells = line.split("|")
            cells[kind.column + 1] = f" {value} "
            lines[i] = "|".join(cells)
            index.write_text("\n".join(lines), encoding="utf-8")
            return
    raise StateError(f"{kind.index} 沒有 {path.name} 那一列")


def set_status(kind_name: str, ident: str, value: str) -> str:
    """Change the status of a record and its index row together.

    Args:
        kind_name: `adr`, `issue` or `spec`.
        ident: Record id.
        value: New status.

    Returns:
        A one-line result.

    Raises:
        StateError: When the record cannot take the new status (for example a missing regression test).
    """
    kind = KINDS[kind_name]
    text = status_value(kind_name, value)
    path = record_path(kind, ident)
    if kind_name == "issue" and value.lower() == "resolved":  # SPEC-010 R12: resolved needs a real regression test
        problem = state_flow.regression_problem(path)
        if problem:
            raise StateError(f"{kind.prefix}-{path.name[:3]}：{problem}")
    set_header_status(path, text)
    set_index_status(kind, path, text)
    logger.info("%s %s -> %s", kind_name, path.name, text)
    return f"✅ {kind.prefix}-{path.name[:3]} 狀態：{text}（檔案與 {kind.index}）"


def list_rows(kind_name: str) -> str:
    """The index rows of one kind, as short lines.

    Args:
        kind_name: `adr`, `issue` or `spec`.

    Returns:
        One line per record: id, status, title.
    """
    kind = KINDS[kind_name]
    index = (ROOT / kind.folder / kind.index).read_text(encoding="utf-8")
    rows = [ln.split("|")[1:-1] for ln in index.split("\n") if re.match(r"^\|\s*\[", ln)]
    return "\n".join(" | ".join(cell.strip() for cell in row[:3]) for row in rows)


def default_title(slug: str, symptom: str) -> str:
    """A readable title when `--title` was not given: the first clause of the symptom, else the slug.

    Args:
        slug: The record's English slug.
        symptom: `--symptom` text, possibly empty.

    Returns:
        At most 60 characters.
    """
    first = re.split(r"[，。；;,.\n]", symptom.strip(), maxsplit=1)[0].strip()
    return (first or slug.replace("-", " "))[:60]


def new_record(kind_name: str, rest: list[str]) -> int:
    """Create an ADR or ISSUE through `tracker_cli.py`, then apply `--status` when given.

    Args:
        kind_name: `adr` or `issue`.
        rest: `<slug>` followed by tracker options (`--title`, `--summary`, ...).

    Returns:
        Exit code.
    """
    parser = argparse.ArgumentParser(prog=f"agentctl {kind_name} new", add_help=False)
    parser.add_argument("slug")
    parser.add_argument("--status", default="")
    parser.add_argument("--symptom", default="")  # SPEC-010 R11: names the help uses; tracker_cli calls them --summary
    parser.add_argument("--code", dest="code_refs", default="", help="相關程式（逗號分隔的路徑）")
    parser.add_argument("--test", default="")  # and --prevention (--cause and --fix pass through unchanged)
    known, passthrough = parser.parse_known_args(rest)
    passthrough += ["--summary", known.symptom] if known.symptom else []
    passthrough += ["--prevention", known.test] if known.test else []
    if known.code_refs:  # ISSUE-077: name the code directly
        passthrough += ["--code-refs", "、".join(f"`{p.strip()}`" for p in known.code_refs.split(",") if p.strip())]
    if "--title" not in passthrough:  # never leave a placeholder title in the index (ISSUE-061)
        passthrough += ["--title", default_title(known.slug, known.symptom)]
    if "--code-refs" not in passthrough:  # the index row names the code, not TODO
        import records_audit  # noqa: E402

        fields = ("--cause", "--fix") if kind_name == "issue" else ("--decision", "--consequences", "--summary")
        text = " ".join(passthrough[i + 1] for i, a in enumerate(passthrough[:-1]) if a in fields)
        refs = records_audit.code_paths(text, ROOT)
        passthrough += ["--code-refs", "、".join(f"`{r}`" for r in refs)] if refs else []
    status = known.status
    extra = ["--status", status] if kind_name == "issue" and status else []
    res = subprocess.run([sys.executable, str(TRACKER), f"--add-{kind_name}", known.slug, *passthrough, *extra], cwd=ROOT, check=False)
    if not res.returncode and "--code-refs" not in passthrough:  # ISSUE-077: say so instead of leaving TODO silently
        print(t("records.code_refs_todo", ROOT, kind=KINDS[kind_name].prefix))
    if res.returncode or kind_name != "adr" or not status or status == "Accepted":
        return res.returncode
    newest = sorted((ROOT / KINDS["adr"].folder).glob(f"[0-9][0-9][0-9]-{known.slug}.md"))[-1]
    print(set_status("adr", newest.name[:3], status))
    return 0


def spec_new(title: str, slug: str) -> str:
    """Create the next numbered spec from `_TEMPLATE.md` and add it to `SPECS.md` as Draft.

    Args:
        title: Spec title.
        slug: English file-name slug.

    Returns:
        A one-line result.

    Raises:
        StateError: When the slug is not a plain English slug.
    """
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise StateError("--slug 只能是小寫英文、數字與 -（例：login-api）")
    folder = ROOT / KINDS["spec"].folder
    template = (folder / "_TEMPLATE.md").read_text(encoding="utf-8")
    index = folder / KINDS["spec"].index
    with records_io.records_lock(ROOT):  # number, file and index row together (SPEC-011 R8)
        numbers = [int(p.name[:3]) for p in folder.glob("[0-9][0-9][0-9]-*.md")]
        number = f"{max(numbers, default=0) + 1:03d}"
        text = template.replace("SPEC-NNN：<功能名稱>", f"SPEC-{number}：{title}").replace("YYYY-MM-DD", date.today().isoformat())
        path = folder / f"{number}-{slug}.md"
        records_io.atomic_write(path, text)
        records_io.atomic_write(index, index.read_text(encoding="utf-8").rstrip("\n") + f"\n| [`{path.name}`]({path.name}) | Draft | {title} |\n")
    import path_rules  # noqa: E402  (same .agents/lib already on sys.path)

    return f"✅ 已建立 {path.relative_to(ROOT).as_posix()} 並加入 SPECS.md（Draft）\n{path_rules.JUDGMENT_REMINDER}"


def roadmap_set(ident: str, status: str, note: str) -> str:
    """Change the status (and optionally the note) of one ROADMAP requirement row.

    Args:
        ident: `R-NN`.
        status: New status, e.g. `完成`.
        note: New note ("" keeps the current one).

    Returns:
        A one-line result.

    Raises:
        StateError: When the row does not exist.
    """
    path = ROOT / "docs" / "ROADMAP.md"
    lines = path.read_text(encoding="utf-8").split("\n")
    for i, line in enumerate(lines):
        cells = line.split("|")
        if len(cells) >= 8 and cells[1].strip() == ident.upper():
            cells[4] = f" {status} "
            cells[6] = f" {note} " if note else cells[6]
            lines[i] = "|".join(cells)
            path.write_text("\n".join(lines), encoding="utf-8")
            return f"✅ {ident.upper()}：{status}"
    raise StateError(f"ROADMAP.md 沒有 {ident} 這一列")


def roadmap_add(category: str, item: str, source: str) -> str:
    """Add one requirement row to ROADMAP.md (the first table).

    Args:
        category: Category, e.g. `改進`.
        item: What to do.
        source: Where it came from.

    Returns:
        A one-line result.
    """
    import roadmap  # noqa: E402

    added = roadmap.append(ROOT / "docs" / "ROADMAP.md", [(category, item)], source)
    return f"✅ 已加入 ROADMAP：{', '.join(added) or '（已存在）'}"


def plan_done(ident: str, steps: list[str], all_steps: bool) -> str:
    """Tick plan steps; with `--all`, tick every step and mark the plan 完成.

    Args:
        ident: `PLAN-NNN` or `NNN`.
        steps: Step numbers to tick.
        all_steps: Tick all and finish the plan.

    Returns:
        A one-line result.

    Raises:
        StateError: When the plan or a step does not exist.
    """
    number = ident.upper().removeprefix("PLAN-")
    found = sorted((ROOT / "docs" / "plans").glob(f"{number}-*.md"))
    if not found:
        raise StateError(f"找不到 PLAN-{number}")
    text = found[0].read_text(encoding="utf-8")
    targets = r"\d+" if all_steps else "|".join(re.escape(s) for s in steps)
    text, count = re.subn(rf"^({targets})\. \[ \]", r"\1. [x]", text, flags=re.M)
    if all_steps:
        text = STATUS_LINE.sub(lambda m: f"{m.group(1)}完成{m.group(3) or ''}", text, count=1)
    elif count != len(steps):
        raise StateError(f"PLAN-{number} 找不到未勾選的步驟：{', '.join(steps)}")
    found[0].write_text(text, encoding="utf-8")
    return f"✅ PLAN-{number}：勾選 {count} 步" + ("，狀態改為完成" if all_steps else "")


def build_parser() -> argparse.ArgumentParser:
    """Command-line parser for every noun and verb.

    Returns:
        The parser.
    """
    parser = argparse.ArgumentParser(prog="agentctl", description="用指令寫入 ADR／ISSUE／規格／ROADMAP／計畫的狀態")
    nouns = parser.add_subparsers(dest="noun", required=True)
    for name in ("adr", "issue", "spec"):
        verbs = nouns.add_parser(name).add_subparsers(dest="verb", required=True)
        verbs.add_parser("list")
        status = verbs.add_parser("status")
        status.add_argument("ident")
        status.add_argument("value")
        if name == "spec":
            new = verbs.add_parser("new")
            new.add_argument("title")
            new.add_argument("--slug", required=True)
            verbs.add_parser("done").add_argument("ident")  # SPEC-010 R10
    road = nouns.add_parser("roadmap").add_subparsers(dest="verb", required=True)
    add = road.add_parser("add")
    add.add_argument("category")
    add.add_argument("item")
    add.add_argument("--source", default=f"agentctl {date.today().isoformat()}")
    rset = road.add_parser("set")
    rset.add_argument("ident")
    rset.add_argument("value")
    rset.add_argument("--note", default="")
    plan = nouns.add_parser("plan").add_subparsers(dest="verb", required=True)
    done = plan.add_parser("done")
    done.add_argument("ident")
    done.add_argument("steps", nargs="*")
    done.add_argument("--all", action="store_true")
    return parser


def dispatch(args: argparse.Namespace) -> str:
    """Run the parsed noun and verb.

    Args:
        args: Parsed arguments.

    Returns:
        The one-line (or list) output.
    """
    if args.verb == "status":
        return set_status(args.noun, args.ident, args.value)
    if args.verb == "list":
        return list_rows(args.noun)
    if args.noun == "spec" and args.verb == "done":
        return "\n".join(state_flow.spec_done(args.ident, set_status, plan_done))
    if args.noun == "spec":
        return spec_new(args.title, args.slug)
    if args.noun == "roadmap":
        return roadmap_set(args.ident, args.value, args.note) if args.verb == "set" else roadmap_add(args.category, args.item, args.source)
    return plan_done(args.ident, args.steps, args.all)


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        0 on success, 1 when a record or value is wrong.
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] in (["adr"], ["issue"]) and argv[1:2] == ["new"]:
        return new_record(argv[0], argv[2:])
    if argv[:2] == ["spec", "trace"]:
        return subprocess.run([sys.executable, str(FW / "bin" / "spec_trace.py"), *argv[2:]], cwd=ROOT, check=False).returncode
    try:
        print(dispatch(build_parser().parse_args(argv)))
    except (StateError, state_flow.FlowError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
