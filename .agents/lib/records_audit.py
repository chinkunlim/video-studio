"""Records that claim more than the repository holds (SPEC-011 follow-up, RULE-DOCS-010).

Purpose:
    A record can say "resolved, regression test X" when X was never written, or point an ADR at
    a file that does not exist. Reviewing by hand found both (ISSUE-005, ADR-011); these checks let
    `agentctl check` catch them every time instead.

    - `regression_problem`: a resolved ISSUE's 防回歸 section must name tests (method `test_…` or
      class `…Test`) that exist under `tests/`, or a JS/TS test file (`test/x.test.mjs`) that exists (ISSUE-045).
    - `adr_code_problems`: every path pattern in the 相關程式 column of `DECISIONS.md` must match a
      tracked file.
"""

from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)
TEST_FILE_RE = re.compile(r"(tests/[\w/.-]+\.py)")
TEST_NAME_RE = re.compile(r"\b(test_\w+)\b(?!\.py)")
TEST_CLASS_RE = re.compile(r"\b([A-Z]\w*Test)\b")
JS_TEST_FILE_RE = re.compile(r"([\w./-]+\.(?:test|spec)\.(?:mjs|cjs|js|jsx|ts|tsx))")


def regression_section(text: str) -> str:
    """The body of the `## 4.` (防回歸) section of an ISSUE.

    Args:
        text: ISSUE file content.

    Returns:
        The section text ("" when missing).
    """
    if "## 4." not in text:
        return ""
    return text.split("## 4.", 1)[1].split("\n## ", 1)[0]


def regression_problem(root: Path, text: str) -> str:
    """Why a resolved ISSUE's regression test cannot be found.

    Args:
        root: Project root.
        text: ISSUE file content.

    Returns:
        A reason, or "" when every named test exists.
    """
    section = regression_section(text)
    js_files = list(dict.fromkeys(JS_TEST_FILE_RE.findall(section)))  # JS/TS tests are named by their file (ISSUE-045)
    if js_files:
        gone = [f for f in js_files if not (root / f).is_file()]
        return "「防回歸」寫的測試找不到：" + "、".join(gone) if gone else ""
    names = list(dict.fromkeys(TEST_NAME_RE.findall(section)))
    classes = list(dict.fromkeys(TEST_CLASS_RE.findall(section)))
    if not names and not classes:
        return "「防回歸」沒有寫測試名稱（`test_…`、`…Test` 類別，或 `x.test.mjs` 這類 JS/TS 測試檔）"
    files = [root / f for f in TEST_FILE_RE.findall(section) if (root / f).is_file()]
    if not files:
        files = sorted((root / "tests").rglob("*.py")) if (root / "tests").is_dir() else []
    source = "\n".join(f.read_text(encoding="utf-8", errors="ignore") for f in files)
    missing = [n for n in names if f"def {n}(" not in source] + [c for c in classes if f"class {c}(" not in source]
    return "「防回歸」寫的測試找不到：" + "、".join(missing) if missing else ""


def tracked_files(root: Path) -> list[str]:
    """Files git knows about (tracked or new but not ignored).

    Args:
        root: Project root.

    Returns:
        Repo-relative paths.
    """
    res = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=root,
                         capture_output=True, text=True, check=False)
    return res.stdout.splitlines() if res.returncode == 0 else []


def adr_code_problems(root: Path) -> list[tuple[str, str]]:
    """ADR rows whose 相關程式 column is still TODO or names a path that matches no file.

    Args:
        root: Project root.

    Returns:
        `(ADR-NNN, pattern)` pairs; `pattern` is `TODO` / `（空白）` / `（沒有路徑）` for an unfilled column. Patterns
        outside the repository (`~/…`) are skipped.
    """
    index = root / "docs" / "adr" / "DECISIONS.md"
    if not index.is_file():
        return []
    import adr_links  # noqa: E402  (same folder)

    files = tracked_files(root)
    problems = []
    for adr, _title, _status, code in adr_links.ROW_RE.findall(index.read_text(encoding="utf-8")):
        if code.strip() in ("", "-", "TODO"):
            problems.append((adr, code.strip() or "（空白）"))
            continue
        if not adr_links.patterns_of(code):  # ISSUE-061: prose with no path says nothing about the code
            problems.append((adr, "（沒有路徑）"))
            continue
        for pattern in adr_links.patterns_of(code):
            outside = pattern.startswith(("~", "/"))  # e.g. ~/.claude/skills: not in this repository
            if not outside and not any(adr_links.matches(pattern, f) for f in files):
                problems.append((adr, pattern))
    return problems


PATH_RE = re.compile(r"(?<![\w/.-])((?:\.agents|src|scripts|tests|docs|web|\.github)/[\w/.-]+\.\w+)")


def code_paths(text: str, root: Path | None = None) -> list[str]:
    """Repository paths mentioned in a piece of text, in order, without repeats.

    Args:
        text: Prose such as an ISSUE's root cause and fix.
        root: When given, only paths that exist under it are kept.

    Returns:
        Repo-relative paths.
    """
    found = list(dict.fromkeys(PATH_RE.findall(text)))
    return [p for p in found if root is None or (root / p).exists()]


PLACEHOLDER_TITLE = "未命名紀錄"  # what `adr new` / `issue new` write when no --title is given


def untitled_rows(root: Path) -> list[str]:
    """ADR and ISSUE index rows still carrying the placeholder title (ISSUE-061).

    Args:
        root: Project root.

    Returns:
        `ADR-NNN` / `ISSUE-NNN` ids, ADRs first.
    """
    found: list[str] = []
    for rel in ("docs/adr/DECISIONS.md", "docs/known-issues/KNOWN_ISSUES.md"):
        index = root / rel
        if index.is_file():
            pattern = rf"^\| \[((?:ADR|ISSUE)-\d{{3}})\][^\n]*\| {PLACEHOLDER_TITLE} \|"
            found += re.findall(pattern, index.read_text(encoding="utf-8"), re.M)
    return found


def issue_index_problems(root: Path) -> list[str]:
    """ISSUE index rows whose 相關程式 column is still TODO.

    Args:
        root: Project root.

    Returns:
        `ISSUE-NNN` ids.
    """
    index = root / "docs" / "known-issues" / "KNOWN_ISSUES.md"
    if not index.is_file():
        return []
    return [m.group(1) for m in re.finditer(r"^\| \[(ISSUE-\d{3})\][^\n]*\| TODO \|\s*$", index.read_text(encoding="utf-8"), re.M)]
