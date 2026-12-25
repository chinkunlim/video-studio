#!/usr/bin/env python3
"""Module map: every Python module, what it is for, and which design records mention it.

Purpose:
    The third review found 65 of 80 code files that no spec, ADR or ISSUE pointed at, so the question
    "why is this file like this?" had no answer to follow. This writes `docs/architecture/MODULES.md`
    from the code itself: one row per module under `src/` and the framework (`.agents/bin`, `.agents/lib`,
    skill scripts) with the first line of its docstring and the record ids (SPEC/ADR/ISSUE) whose text
    names the file. A module no record names is marked, so new design decisions can link it.
    `--check` exits 1 when the file is out of date. Only files that exist are read; nothing is executed.

Usage:
    python3 scripts/agentctl.py modules            # write docs/architecture/MODULES.md
    python3 scripts/agentctl.py modules --check    # exit 1 when it is out of date
"""
from __future__ import annotations

import argparse
import ast
import logging
import os
import re
import sys
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))
from messages import t  # noqa: E402

logger = logging.getLogger(__name__)
TARGET = Path("docs/architecture/MODULES.md")
RECORD_DIRS = (("SPEC", "docs/specs"), ("ADR", "docs/adr"), ("ISSUE", "docs/known-issues"))
MODULE_GLOBS = ("src/**/*.py", ".agents/bin/*.py", ".agents/lib/*.py", ".agents/skills/*/scripts/*.py")


def modules(root: Path) -> list[Path]:
    """The Python modules to list.

    Args:
        root: Project root.

    Returns:
        Repo-relative paths, sorted; package `__init__.py` files and caches are skipped.
    """
    found = {p.relative_to(root) for pattern in MODULE_GLOBS for p in root.glob(pattern)
             if p.name != "__init__.py" and "__pycache__" not in p.parts and ".egg-info" not in str(p)}
    return sorted(found)


def purpose(path: Path) -> str:
    """The first line of a module's docstring.

    Args:
        path: The module file.

    Returns:
        The line (Markdown table pipes escaped), or "（沒有說明）" when the module has no docstring.
    """
    try:
        doc = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8")))
    except (OSError, SyntaxError, ValueError):
        return "（無法讀取）"
    first = (doc or "").strip().splitlines()[0] if doc else "（沒有說明）"
    return first.replace("|", "\\|")[:140]


def record_texts(root: Path) -> dict[str, str]:
    """Each design record's id and text.

    Args:
        root: Project root.

    Returns:
        `SPEC-NNN` / `ADR-NNN` / `ISSUE-NNN` -> file text.
    """
    texts: dict[str, str] = {}
    for prefix, folder in RECORD_DIRS:
        for path in sorted((root / folder).glob("[0-9][0-9][0-9]-*.md")):
            texts[f"{prefix}-{path.name[:3]}"] = path.read_text(encoding="utf-8")
    return texts


def test_texts(root: Path) -> dict[str, str]:
    """Each test file's name and text.

    Args:
        root: Project root.

    Returns:
        `test_x.py` -> file text (empty when there is no `tests/` folder).
    """
    return {p.name: p.read_text(encoding="utf-8", errors="replace") for p in sorted((root / "tests").glob("test_*.py"))}


def tests_for(rel: Path, tests: dict[str, str]) -> str:
    """The test files that import or run a module (tests are named after specs, so this is the way to find them).

    Args:
        rel: Repo-relative module path.
        tests: Output of `test_texts()`.

    Returns:
        Up to four file names joined by 、, or "-" when none mention it.
    """
    stem = re.escape(rel.stem)
    pattern = re.compile(rf"\b(?:import|from)\s+[\w.]*\b{stem}\b|[/\"']{re.escape(rel.name)}\b")
    found = [name for name, text in tests.items() if pattern.search(text)]
    return "、".join(f.removesuffix(".py") for f in found[:4]) + ("…" if len(found) > 4 else "") if found else "-"


def render(root: Path) -> str:
    """Build the module map.

    Args:
        root: Project root.

    Returns:
        The Markdown text.
    """
    texts, tests = record_texts(root), test_texts(root)
    lines = [t("modules.title", root), "", t("modules.intro", root), "",
             "| 模組 | 用途 | 相關紀錄 | 測試 |", "|---|---|---|---|"]
    unlinked = 0
    for rel in modules(root):
        name = rel.as_posix()
        pattern = re.compile(rf"(?<![\w/]){re.escape(name)}|(?<![\w./-]){re.escape(rel.name)}(?![\w-])")
        refs = [rid for rid, text in texts.items() if pattern.search(text)]
        unlinked += not refs
        shown = "、".join(refs[:8]) + ("…" if len(refs) > 8 else "") if refs else "⚠️ 沒有紀錄"
        lines.append(f"| `{name}` | {purpose(root / rel)} | {shown} | {tests_for(rel, tests)} |")
    lines += ["", t("modules.summary", root, total=len(modules(root)), unlinked=unlinked)]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Write or check the module map.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        0, or 1 with `--check` when the file is out of date.
    """
    parser = argparse.ArgumentParser(prog="agentctl modules", description=t("modules.description", ROOT))
    parser.add_argument("--check", action="store_true", help=t("modules.check_help", ROOT))
    args = parser.parse_args(argv)
    text = render(ROOT)
    target = ROOT / TARGET
    current = target.read_text(encoding="utf-8") if target.is_file() else ""
    if args.check:
        if current != text:
            print(t("modules.stale", ROOT, path=TARGET))
            return 1
        return 0
    if current != text:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        logger.info("module map written: %s", TARGET)
    print(t("modules.written", ROOT, path=TARGET))
    return 0


if __name__ == "__main__":
    sys.exit(main())
