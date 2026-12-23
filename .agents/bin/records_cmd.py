#!/usr/bin/env python3
"""`agentctl records`: find and fix duplicate record numbers after parallel work (SPEC-011 R9).

Purpose:
    Two branches (or two offline agents) can create `ISSUE-003` at the same time; the lock only
    protects one working tree. After a merge, `records check` lists every number used twice and
    `records renumber <file>` moves one of them to the next free number: file name, its own
    heading, its index row. Other places that mention the old number are listed for a person to
    check, because the old number still belongs to the other record.

Usage:
    python3 scripts/agentctl.py records check
    python3 scripts/agentctl.py records renumber docs/known-issues/003-slow-sync.md
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))
from messages import t  # noqa: E402

import records_io  # noqa: E402

logger = logging.getLogger(__name__)
SEARCH_DIRS = ("docs", "tests", ".agents/tasks", ".agents/handoff", "src", "README.md", "CHANGELOG.md", "changelog.d")


@dataclass(frozen=True)
class Kind:
    """One numbered record type.

    Attributes:
        prefix: `ADR`, `ISSUE`, `SPEC`, `PLAN` or `TASK`.
        folder: Repo-relative folder of the records.
        pattern: Glob of the record files.
        index: Index file in the folder ("" when none).
    """

    prefix: str
    folder: str
    pattern: str
    index: str


KINDS = (
    Kind("ADR", "docs/adr", "[0-9][0-9][0-9]-*.md", "DECISIONS.md"),
    Kind("ISSUE", "docs/known-issues", "[0-9][0-9][0-9]-*.md", "KNOWN_ISSUES.md"),
    Kind("SPEC", "docs/specs", "[0-9][0-9][0-9]-*.md", "SPECS.md"),
    Kind("PLAN", "docs/plans", "[0-9][0-9][0-9]-*.md", ""),
    Kind("TASK", ".agents/tasks", "TASK-[0-9][0-9][0-9]-*.json", ""),
)


def number_of(path: Path) -> int:
    """Read the record number from a file name.

    Args:
        path: Record file.

    Returns:
        The number.
    """
    return int(re.search(r"(\d{3})", path.name).group(1))  # type: ignore[union-attr]


def duplicates(root: Path) -> list[tuple[Kind, int, list[Path]]]:
    """Numbers used by more than one record of the same kind.

    Args:
        root: Project root.

    Returns:
        `(kind, number, files)` for every duplicate.
    """
    found = []
    for kind in KINDS:
        by_number: dict[int, list[Path]] = {}
        for path in sorted((root / kind.folder).glob(kind.pattern)):
            by_number.setdefault(number_of(path), []).append(path)
        found += [(kind, number, files) for number, files in sorted(by_number.items()) if len(files) > 1]
    return found


def kind_of(path: Path, root: Path) -> Kind:
    """Find the record kind of a file.

    Args:
        path: Record file.
        root: Project root.

    Returns:
        Its kind.

    Raises:
        ValueError: When the file is not a numbered record.
    """
    rel = path.resolve().relative_to(root.resolve()).as_posix()
    for kind in KINDS:
        if rel.startswith(kind.folder + "/") and path.match(kind.pattern):
            return kind
    raise ValueError(f"{rel} 不是有編號的紀錄（ADR、ISSUE、SPEC、PLAN、TASK）")


def mentions(root: Path, record_id: str, skip: Path) -> list[str]:
    """Places that mention a record id, for a person to check after renumbering.

    Args:
        root: Project root.
        record_id: Old id such as `ISSUE-003`.
        skip: The renamed file itself.

    Returns:
        `path:line` strings.
    """
    res = subprocess.run(["git", "grep", "-n", "-w", record_id, "--", *[d for d in SEARCH_DIRS if (root / d).exists()]],
                         cwd=root, capture_output=True, text=True, check=False)
    return [ln.split(":", 2)[0] + ":" + ln.split(":", 2)[1] for ln in res.stdout.splitlines()
            if ln.count(":") >= 2 and not ln.startswith(skip.relative_to(root).as_posix() + ":")]


def renumber(root: Path, target: Path) -> list[str]:
    """Move one record to the next free number: file name, its heading, its index row.

    Args:
        root: Project root.
        target: The record file to move.

    Returns:
        Result lines (the change, then the mentions to check).
    """
    kind = kind_of(target, root)
    old = number_of(target)
    old_id = f"{kind.prefix}-{old:03d}"
    folder = root / kind.folder
    with records_io.records_lock(root):
        new = max(number_of(p) for p in folder.glob(kind.pattern)) + 1
        new_id = f"{kind.prefix}-{new:03d}"
        new_name = target.name.replace(f"{old:03d}", f"{new:03d}", 1)
        new_path = target.with_name(new_name)
        tracked = subprocess.run(["git", "ls-files", "--error-unmatch", str(target)], cwd=root, capture_output=True).returncode == 0
        if tracked:
            subprocess.run(["git", "mv", str(target), str(new_path)], cwd=root, check=True, capture_output=True)
        else:
            target.rename(new_path)
        text = new_path.read_text(encoding="utf-8")
        if kind.prefix == "TASK":
            data = json.loads(text)
            data["id"] = new_id
            records_io.atomic_write(new_path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        else:
            records_io.atomic_write(new_path, text.replace(old_id, new_id, 1))
        if kind.index and (folder / kind.index).is_file():
            index = folder / kind.index
            rows = [ln.replace(target.name, new_name).replace(old_id, new_id, 1) if target.name in ln else ln
                    for ln in index.read_text(encoding="utf-8").split("\n")]
            records_io.atomic_write(index, "\n".join(rows))
    logger.info("renumbered %s -> %s", old_id, new_id)
    lines = [f"✅ {old_id} → {new_id}：{new_path.relative_to(root).as_posix()}（檔名、標題、索引列）"]
    found = mentions(root, old_id, new_path)
    if found:
        lines.append(f"⚠️ 這些地方提到 {old_id}，請確認指的是哪一份（另一份仍是 {old_id}）：")
        lines += [f"   {m}" for m in found[:20]]
    return lines


def main(argv: list[str] | None = None) -> int:
    """Dispatch `check` and `renumber`.

    Args:
        argv: Arguments after `records`.

    Returns:
        0 when nothing is duplicated (check) or the renumbering worked; 1 otherwise.
    """
    parser = argparse.ArgumentParser(prog="agentctl records", description="找出並修正重複的紀錄編號（SPEC-011）")
    sub = parser.add_subparsers(dest="verb", required=True)
    sub.add_parser("check", help="列出重複的 ADR／ISSUE／SPEC／PLAN／TASK 編號")
    ren = sub.add_parser("renumber", help="把一份紀錄改成下一個空號")
    ren.add_argument("file")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if args.verb == "check":
        dups = duplicates(ROOT)
        for kind, number, files in dups:
            print(t("records.duplicate", ROOT, record=f"{kind.prefix}-{number:03d}", count=len(files), files="、".join(p.relative_to(ROOT).as_posix() for p in files)))
        if dups:
            print(t('records.renumber_hint', ROOT))
            return 1
        print(t('records.no_duplicates', ROOT))
        return 0
    try:
        print("\n".join(renumber(ROOT, (ROOT / args.file) if not Path(args.file).is_absolute() else Path(args.file))))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
