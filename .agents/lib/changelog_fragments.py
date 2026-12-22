"""CHANGELOG fragments: one small file per change, merged at release (SPEC-008, ADR-010).

Purpose:
    Writing every commit into the shared `## [Unreleased]` section of `CHANGELOG.md` makes two
    sessions working in parallel conflict on the same lines. Each change instead adds its own
    file under `changelog.d/`; `finish --tag` merges them into the release section and deletes
    them in the release commit.

Fragment format (two lines, Keep a Changelog section plus one bullet)::

    ### Added
    - feat(agent): add changelog fragments (by `@claude-code`)
"""

from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from project_config import add_unreleased_entry, unreleased_entries

logger = logging.getLogger(__name__)
FRAGMENT_DIR = "changelog.d"
TEMPLATE = "_TEMPLATE.md"  # the only README in a project is the root one; docs folders keep a `_TEMPLATE.md`
TEMPLATE_TEXT = (
    "# changelog.d 片段範本\n\n"
    "每個變更一個片段檔，由 `agentctl commit` 自動建立；`agentctl finish --tag` 發版時合併進\n"
    "`CHANGELOG.md` 並刪除（SPEC-008、ADR-010）。平行工作的 session 各寫各的檔案，不會衝突。\n\n"
    "格式：第一行 `### Added|Changed|Fixed|...`，第二行 `- 摘要`。請勿手動合併。\n\n"
    "```markdown\n### Added\n- feat(scope): what changed (by `@agent`)\n```\n"
)


class FragmentError(ValueError):
    """A fragment file that cannot be read as `### Section` plus bullets."""


@dataclass(frozen=True)
class Fragment:
    """One parsed fragment.

    Attributes:
        path: The fragment file.
        section: Keep a Changelog section such as `Added`.
        lines: Bullet texts without the leading `- `.
    """

    path: Path
    section: str
    lines: tuple[str, ...]


def write_fragment(root: Path, section: str, line: str) -> Path:
    """Write one change as a new fragment file (never touches a shared file).

    Args:
        root: Project root.
        section: Keep a Changelog section such as `Added` or `Fixed`.
        line: Bullet text without the leading `- `.

    Returns:
        Path of the new fragment.
    """
    folder = root / FRAGMENT_DIR
    folder.mkdir(exist_ok=True)
    template = folder / TEMPLATE
    if not template.exists():
        template.write_text(TEMPLATE_TEXT, encoding="utf-8")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    path = folder / f"{stamp}-{secrets.token_hex(3)}.md"
    path.write_text(f"### {section}\n- {line}\n", encoding="utf-8")
    logger.info("changelog fragment written path=%s section=%s", path.name, section)
    return path


def parse_fragment(path: Path) -> Fragment:
    """Read one fragment file.

    Args:
        path: Fragment file.

    Returns:
        The parsed fragment.

    Raises:
        FragmentError: No `### Section` heading first, or no bullet.
    """
    rows = [r.rstrip() for r in path.read_text(encoding="utf-8").splitlines() if r.strip()]
    if not rows or not rows[0].startswith("### ") or not rows[0][4:].strip():
        raise FragmentError(f"{path.name}：第一行要是 `### 分類`")
    bullets = tuple(r[2:].strip() for r in rows[1:] if r.startswith("- "))
    if not bullets or len(bullets) != len(rows) - 1:
        raise FragmentError(f"{path.name}：分類下要有 `- 摘要`，且只能是項目行")
    return Fragment(path, rows[0][4:].strip(), bullets)


def read_fragments(root: Path) -> list[Fragment]:
    """Read every fragment in name (time) order, skipping `_TEMPLATE.md` (any `_` name) and non-Markdown files.

    Args:
        root: Project root.

    Returns:
        Parsed fragments, oldest first.

    Raises:
        FragmentError: When any fragment is malformed (all bad names are listed).
    """
    folder = root / FRAGMENT_DIR
    if not folder.is_dir():
        return []
    found: list[Fragment] = []
    errors: list[str] = []
    for path in sorted(folder.glob("*.md")):
        if path.name.startswith("_"):
            continue
        try:
            found.append(parse_fragment(path))
        except FragmentError as exc:
            errors.append(str(exc))
    if errors:
        raise FragmentError("片段格式不對：\n  " + "\n  ".join(errors))
    return found


def pending_entries(root: Path, text: str) -> dict[str, list[str]]:
    """Unreleased changes: the CHANGELOG's Unreleased section plus the fragments.

    Args:
        root: Project root.
        text: CHANGELOG content.

    Returns:
        Mapping section -> bullet lines (empty when nothing is pending).
    """
    grouped = unreleased_entries(text)
    try:
        fragments = read_fragments(root)
    except FragmentError as exc:
        logger.warning("fragments unreadable: %s", exc)
        fragments = []
    for frag in fragments:
        grouped.setdefault(frag.section, []).extend(frag.lines)
    return grouped


def merge_into(root: Path, text: str) -> tuple[str, list[Path]]:
    """Fold every fragment into the Unreleased section (the files are not deleted here).

    Args:
        root: Project root.
        text: CHANGELOG content.

    Returns:
        `(new_text, fragment_paths)`; the caller deletes the paths once the release is safe.

    Raises:
        FragmentError: When any fragment is malformed; nothing is changed.
    """
    fragments = read_fragments(root)
    for frag in fragments:
        for line in frag.lines:
            text = add_unreleased_entry(text, frag.section, line)
    return text, [f.path for f in fragments]
