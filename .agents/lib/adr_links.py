"""Accepted ADRs related to the files being changed (SPEC-007 R1.1, RULE-CORE-003).

Purpose:
    Agents should read the Accepted decisions before changing the code they govern, but a rule
    that lives only in AGENTS.md is easy to forget in a long conversation. `docs/adr/DECISIONS.md`
    already lists the code each ADR is about (the last column); this module matches those paths
    against the changed files so `agentctl commit` and `agentctl check --changed` can name the
    relevant decisions at the moment they matter.

Matching:
    Each back-quoted path in the column is a pattern. `{a,b}` expands, `*` is a glob, a trailing
    `/` is a folder prefix, and a path written without its leading folders (e.g.
    `services/update_all.py`) matches any changed file that ends with it. Text in parentheses
    after the path is ignored.
"""

from __future__ import annotations

import fnmatch
import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)
ROW_RE = re.compile(r"^\|\s*\[(ADR-\d{3})\]\([^)]*\)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|[^|]*\|\s*(.*?)\s*\|\s*$", re.M)
CODE_RE = re.compile(r"`([^`]+)`")
BRACE_RE = re.compile(r"\{([^{}]*)\}")


def expand(pattern: str) -> list[str]:
    """Expand `{a,b}` groups in a path pattern.

    Args:
        pattern: Path such as `entrypoints/{web_routes,template_mcp}.py`.

    Returns:
        Every expanded path (the pattern itself when it has no braces).
    """
    match = BRACE_RE.search(pattern)
    if not match:
        return [pattern]
    head, tail = pattern[: match.start()], pattern[match.end():]
    return [p for option in match.group(1).split(",") for p in expand(head + option.strip() + tail)]


def patterns_of(cell: str) -> list[str]:
    """Path patterns written in the 「相關程式」 cell.

    Args:
        cell: Markdown cell text.

    Returns:
        Patterns; plain text without back-quotes is split on 、 and commas.
    """
    raw = CODE_RE.findall(cell) or re.split(r"[、,，]\s*", cell)
    found = []
    for item in raw:
        path = re.sub(r"（.*?）|\(.*?\)", "", item).strip()
        if path and ("/" in path or "." in path):
            found += expand(path)
    return found


def matches(pattern: str, changed: str) -> bool:
    """Whether a changed file falls under one ADR path pattern.

    Args:
        pattern: Pattern from `patterns_of()`.
        changed: Repo-relative path of a changed file.

    Returns:
        True when the file is covered.
    """
    if pattern.endswith("/"):
        return changed.startswith(pattern) or f"/{pattern}" in f"/{changed}"
    if any(ch in pattern for ch in "*?["):
        return fnmatch.fnmatch(changed, pattern) or fnmatch.fnmatch(changed, f"*/{pattern}")
    return changed == pattern or changed.endswith(f"/{pattern}")


def related_adrs(root: Path, changed: list[str]) -> list[tuple[str, str]]:
    """Accepted ADRs whose 「相關程式」 covers at least one changed file.

    Args:
        root: Project root.
        changed: Repo-relative paths of the changed files.

    Returns:
        `(ADR id, title)` pairs in index order; empty when there is no index.
    """
    index = root / "docs" / "adr" / "DECISIONS.md"
    if not index.is_file() or not changed:
        return []
    found = []
    for adr, title, status, cell in ROW_RE.findall(index.read_text(encoding="utf-8")):
        if not status.strip().startswith("Accepted"):
            continue
        pats = patterns_of(cell)
        if any(matches(p, c) for p in pats for c in changed):
            found.append((adr, title.strip()))
    logger.debug("related ADRs for %d files: %s", len(changed), [a for a, _ in found])
    return found


def hint_lines(root: Path, changed: list[str]) -> list[str]:
    """Reminder lines for the related ADRs: one heading, then one short line per ADR.

    Args:
        root: Project root.
        changed: Repo-relative paths of the changed files.

    Returns:
        `[]` when nothing is related; otherwise the heading followed by `  ADR-NNN 標題` lines.
    """
    found = related_adrs(root, changed)
    if not found:
        return []
    return ["📐 相關決策（docs/adr/；改動和它衝突時先停下來問使用者，RULE-CORE-003）："] + [f"   {adr} {title}" for adr, title in found]
