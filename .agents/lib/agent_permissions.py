"""The framework's deny list for Claude Code's project settings (SPEC-019 R2, R3, R11).

Purpose:
    Text an agent reads (files, web pages, tool output) can carry instructions. RULE-CORE-017 tells the
    agent to treat it as data; this deny list is the seatbelt behind that rule: Claude Code refuses
    reading credentials, piping a download into a shell, installs that break RULE-CORE-008, and force
    pushes. `sync` merges the list into `.claude/settings.json` without touching the user's own items;
    `doctor` reports items that are missing. Matching is by pattern, so it is not a full defence.
    Standard library only (framework file).
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# `{project}` becomes `[project] name` (RULE-CORE-005 keeps credential files in ~/.config/<project>/)
FRAMEWORK_DENY: tuple[str, ...] = (
    "Read(./.env)",
    "Read(./.env.local)",
    "Read(~/.ssh/**)",
    "Read(~/.aws/**)",
    "Read(~/.config/{project}/**)",
    "Bash(curl * | sh)",
    "Bash(curl * | bash)",
    "Bash(wget * | sh)",
    "Bash(wget * | bash)",
    "Bash(sudo *)",
    "Bash(pip install *)",
    "Bash(npm *)",
    "Bash(npx *)",
    "Bash(git push --force*)",
    "Bash(git push -f*)",
)


def framework_deny(project: str) -> list[str]:
    """The framework deny items for one project.

    Args:
        project: The project name (`[project] name`, else the folder name).

    Returns:
        The items in their fixed order, with the project name filled in.
    """
    return [item.replace("{project}", project) for item in FRAMEWORK_DENY]


def merge_deny(settings: dict, project: str) -> tuple[list[str], list[str]]:
    """Add the missing framework deny items to a settings table, keeping the user's items as they are.

    Args:
        settings: Parsed `.claude/settings.json` (changed in place).
        project: The project name.

    Returns:
        `(added, overridden)`: the deny items added, and the user's allow items that a framework deny
        item now overrides (deny wins in Claude Code; they are kept, only reported).
    """
    permissions = settings.setdefault("permissions", {})
    deny = permissions.setdefault("deny", [])
    ours = framework_deny(project)
    added = [item for item in ours if item not in deny]
    deny.extend(added)
    overridden = [item for item in permissions.get("allow", []) if item in ours]
    logger.info("merge deny added=%d overridden=%d", len(added), len(overridden))
    return added, overridden


def missing_deny(settings: dict, project: str) -> list[str]:
    """The framework deny items a settings table lacks.

    Args:
        settings: Parsed `.claude/settings.json` (an empty dict when the file is missing).
        project: The project name.

    Returns:
        The missing items in their fixed order; empty when complete.
    """
    deny = settings.get("permissions", {}).get("deny", []) if isinstance(settings.get("permissions"), dict) else []
    return [item for item in framework_deny(project) if item not in deny]
