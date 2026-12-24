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
# Bare `.env` matches at any depth (`.env.example` stays readable). Claude Code splits `a | b` into
# subcommands before matching, so a pattern containing `|` never matches; the exact `sh` / `bash`
# (a shell reading commands from stdin) is what `curl … | sh` leaves after the split (ISSUE-050).
FRAMEWORK_DENY: tuple[str, ...] = (
    "Read(.env)",
    "Read(.env.local)",
    "Read(~/.ssh/**)",
    "Read(~/.aws/**)",
    "Read(~/.config/{project}/**)",
    "Bash(sh)",
    "Bash(bash)",
    "Bash(sudo *)",
    "Bash(pip install *)",
    "Bash(npm *)",
    "Bash(npx *)",
    "Bash(git push --force*)",
    "Bash(git push -f*)",
)

# Items earlier versions added and `sync` now removes (ISSUE-050: pipe patterns never match;
# `./.env` only matched the root `.env`). Only these exact strings are removed.
RETIRED_DENY: tuple[str, ...] = (
    "Read(./.env)",
    "Read(./.env.local)",
    "Bash(curl * | sh)",
    "Bash(curl * | bash)",
    "Bash(wget * | sh)",
    "Bash(wget * | bash)",
)


# SPEC-021: the PreToolUse hook `sync` adds next to the deny list; GUARD_LABEL names it when missing.
GUARD_COMMAND = 'python3 "$CLAUDE_PROJECT_DIR/scripts/agentctl.py" guard bash'
GUARD_LABEL = "hooks.PreToolUse: agentctl guard bash"


def has_guard_hook(settings: dict) -> bool:
    """Whether the settings already run the framework Bash guard hook.

    Args:
        settings: Parsed `.claude/settings.json`.

    Returns:
        True when some PreToolUse entry runs `GUARD_COMMAND`.
    """
    hooks = settings.get("hooks")
    entries = hooks.get("PreToolUse", []) if isinstance(hooks, dict) else []
    return any(isinstance(h, dict) and h.get("command") == GUARD_COMMAND
               for e in entries if isinstance(e, dict) for h in e.get("hooks", []))


def merge_guard_hook(settings: dict) -> bool:
    """Add the framework Bash guard hook once, keeping the user's own hooks (SPEC-021 R8).

    Args:
        settings: Parsed `.claude/settings.json` (changed in place).

    Returns:
        True when the hook was added.
    """
    if has_guard_hook(settings):
        return False
    hooks = settings.setdefault("hooks", {})
    hooks.setdefault("PreToolUse", []).append({"matcher": "Bash", "hooks": [{"type": "command", "command": GUARD_COMMAND}]})
    logger.info("merge guard hook added")
    return True


def framework_deny(project: str) -> list[str]:
    """The framework deny items for one project.

    Args:
        project: The project name (`[project] name`, else the folder name).

    Returns:
        The items in their fixed order, with the project name filled in.
    """
    return [item.replace("{project}", project) for item in FRAMEWORK_DENY]


def merge_deny(settings: dict, project: str) -> tuple[list[str], list[str], list[str]]:
    """Add the missing framework deny items and drop retired ones, keeping the user's items as they are.

    Args:
        settings: Parsed `.claude/settings.json` (changed in place).
        project: The project name.

    Returns:
        `(added, overridden, removed)`: the deny items added; the user's allow items that a framework
        deny item now overrides (deny wins in Claude Code; kept, only reported); and the retired
        framework items removed (ISSUE-050).
    """
    permissions = settings.setdefault("permissions", {})
    deny = permissions.setdefault("deny", [])
    removed = [item for item in deny if item in RETIRED_DENY]
    deny[:] = [item for item in deny if item not in RETIRED_DENY]
    ours = framework_deny(project)
    added = [item for item in ours if item not in deny]
    deny.extend(added)
    overridden = [item for item in permissions.get("allow", []) if item in ours]
    logger.info("merge deny added=%d overridden=%d removed=%d", len(added), len(overridden), len(removed))
    return added, overridden, removed


def missing_deny(settings: dict, project: str) -> list[str]:
    """The framework deny items a settings table lacks.

    Args:
        settings: Parsed `.claude/settings.json` (an empty dict when the file is missing).
        project: The project name.

    Returns:
        The missing items in their fixed order, then `GUARD_LABEL` when the guard hook is missing
        (SPEC-021 R9); empty when complete.
    """
    deny = settings.get("permissions", {}).get("deny", []) if isinstance(settings.get("permissions"), dict) else []
    missing = [item for item in framework_deny(project) if item not in deny]
    return missing if has_guard_hook(settings) else [*missing, GUARD_LABEL]
