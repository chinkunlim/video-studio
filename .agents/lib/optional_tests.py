"""Optional, slower tests switched on in `[testing.optional]` and run by `agentctl check --extra` (SPEC-003 R6.4, S15).

Purpose:
    Load, security-scan, accessibility and visual tests are too slow or tool-heavy for every
    `check` and CI run. Each one is a switch; when on, `check --extra` runs its commands.
    `security` has default commands (Bandit and Semgrep through `uv run --with`, so they are not
    project dependencies); the others need a command in `[testing.optional.commands]` because they
    depend on the project (a CRUD matrix, a locustfile, an axe script).
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

SWITCHES = ("crud", "load", "security", "a11y", "visual")
DEFAULT_COMMANDS: dict[str, list[tuple[str, str]]] = {
    "security": [
        ("bandit", "uv run --with bandit bandit -q -r {src}"),
        ("semgrep", "uv run --with semgrep semgrep scan --config p/python --error --quiet {src}"),
    ],
}


def plan(config: dict[str, Any]) -> tuple[list[tuple[str, str]], list[str]]:
    """Commands to run for the switched-on optional tests.

    Args:
        config: Loaded project configuration.

    Returns:
        `(gates, notes)`: `(gate name, shell command)` pairs, and notes for switches without a command.
    """
    optional = config.get("testing", {}).get("optional", {})
    overrides = optional.get("commands", {}) if isinstance(optional.get("commands"), dict) else {}
    src = " ".join(config.get("architecture", {}).get("source_roots", ["src"])) or "src"
    gates: list[tuple[str, str]] = []
    notes: list[str] = []
    for switch in SWITCHES:
        if optional.get(switch) is not True:
            continue
        custom = overrides.get(switch)
        if custom:
            commands = [(switch, c) for c in ([custom] if isinstance(custom, str) else list(custom))]
        else:
            commands = DEFAULT_COMMANDS.get(switch, [])
        if not commands:
            notes.append(f"ℹ️ [testing.optional] {switch} 已打開但沒有指令：在 [testing.optional.commands] 設定 {switch} = \"...\"")
        gates += [(f"extra: {switch} ({name})" if name != switch else f"extra: {switch}", cmd.replace("{src}", src))
                  for name, cmd in commands]
    logger.debug("optional test plan: %s", gates)
    return gates, notes
