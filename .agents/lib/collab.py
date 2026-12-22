"""Who owns which uncommitted file when several agents share one working tree (SPEC-011 R6).

Purpose:
    A task card that is `in_progress` and lists `paths` claims those files for its agent. Before
    `commit` or `closeout` stages everything, files inside another agent's claimed paths are listed
    so one agent never commits another agent's half-finished work.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)


def path_matches_scope(rel: str, scopes: list[str]) -> bool:
    """Check whether `rel` falls inside one of the path prefixes of a task card.

    Args:
        rel: Repo-relative POSIX path.
        scopes: Path prefixes listed on a task card.

    Returns:
        True when `rel` equals a prefix or lies under it.
    """
    norm = rel.strip("/")
    for scope in scopes:
        prefix = str(scope).strip("/")
        if prefix and (norm == prefix or norm.startswith(prefix + "/")):
            return True
    return False


def active_cards(root: Path) -> list[dict]:
    """In-progress task cards that claim paths.

    Args:
        root: Project root.

    Returns:
        Card dicts (`id`, `agent`, `paths`, ...); unreadable cards are skipped with a warning.
    """
    cards = []
    for path in sorted((root / ".agents" / "tasks").glob("TASK-*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("task card unreadable path=%s: %s", path.name, exc)
            continue
        if data.get("status") == "in_progress" and data.get("paths"):
            cards.append(data)
    return cards


def foreign_in_progress_files(root: Path, agent: str, changed: list[str]) -> list[tuple[str, str, str]]:
    """Uncommitted files that belong to another agent's in-progress task card.

    Args:
        root: Project root.
        agent: The agent about to commit.
        changed: Uncommitted repo-relative paths.

    Returns:
        `(task_id, owner, path)` for every conflicting file.
    """
    conflicts: list[tuple[str, str, str]] = []
    for card in active_cards(root):
        owner = str(card.get("agent", "")).strip()
        if not owner or owner == agent:
            continue
        conflicts += [(str(card.get("id")), owner, rel) for rel in changed if path_matches_scope(rel, list(card["paths"]))]
    return conflicts


def group_by_task(root: Path, changed: list[str]) -> dict[str, list[str]]:
    """Group uncommitted files by the in-progress task card that claims them (SPEC-011 R12).

    Args:
        root: Project root.
        changed: Uncommitted repo-relative paths.

    Returns:
        `"TASK-NNN @agent"` (or `"-"` for unclaimed files) -> paths.
    """
    groups: dict[str, list[str]] = {}
    cards = active_cards(root)
    for rel in changed:
        card = next((c for c in cards if path_matches_scope(rel, list(c["paths"]))), None)
        key = f"{card.get('id')} @{card.get('agent', '?')}" if card else "-"
        groups.setdefault(key, []).append(rel)
    return groups
