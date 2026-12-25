#!/usr/bin/env python3
"""`agentctl guard bash|mcp|edit` — Claude Code PreToolUse hooks that block or ask about risky tool calls (SPEC-021, ADR-016, ISSUE-066).

Purpose:
    Claude Code sends the tool call as JSON on stdin before running it. This reads
    `tool_input.command`, asks `bash_guard.judge`, and answers the way hooks expect:
      - pass  → exit 0, no output (the normal permission flow continues);
      - block → exit 2, one line on stderr (Claude Code shows it to the agent);
      - ask   → exit 0, `permissionDecision: "ask"` JSON on stdout (the user decides).
    Anything unexpected (not JSON, not Bash, an internal error) passes: a broken hook must not stop
    the agent from working (ADR-016). It never answers "allow", so it cannot loosen the deny list.

Usage:
    python3 scripts/agentctl.py guard bash < hook-input.json   # `sync` writes this into .claude/settings.json
"""
from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))
import bash_guard  # noqa: E402
import guard_paths  # noqa: E402
from messages import t  # noqa: E402

logger = logging.getLogger(__name__)


def read_command(text: str) -> str:
    """The Bash command in a PreToolUse payload.

    Args:
        text: The raw stdin text.

    Returns:
        The command, or an empty string when the payload is not a Bash call with a command.
    """
    try:
        data = json.loads(text)
    except ValueError:
        return ""
    if not isinstance(data, dict) or data.get("tool_name") != "Bash" or not isinstance(data.get("tool_input"), dict):
        return ""
    command = data["tool_input"].get("command")
    return command if isinstance(command, str) else ""


def ask(reason: str) -> None:
    """Print the hook answer that makes Claude Code ask the user.

    Args:
        reason: Why, shown to the user.
    """
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                             "permissionDecisionReason": reason}}, ensure_ascii=False))


def guard_mcp(text: str) -> int:
    """PreToolUse hook for MCP tools: a call with `confirm=true` asks the user (ADR-017).

    The agent fills `confirm` itself, so without this the user's agreement is only the agent's word.

    Args:
        text: The raw stdin text.

    Returns:
        Always 0 (ask or pass, never block).
    """
    try:
        data = json.loads(text)
        tool = data.get("tool_name", "") if isinstance(data, dict) else ""
        params = data.get("tool_input") if isinstance(data, dict) else None
        if isinstance(params, dict) and params.get("confirm") is True and str(tool).startswith("mcp__"):
            logger.info("guard mcp: ask confirm tool=%s", tool)
            ask(t("guard.ask_mcp_confirm", ROOT, tool=tool))
    except Exception:  # noqa: BLE001  ADR-016: a broken hook lets the call through
        logger.exception("guard mcp failed; letting the call through")
    return 0


def guard_edit(text: str) -> int:
    """PreToolUse hook for Edit / Write: changing the guard's own files asks the user (ISSUE-066).

    Args:
        text: The raw stdin text.

    Returns:
        Always 0 (ask or pass, never block).
    """
    try:
        data = json.loads(text)
        params = data.get("tool_input") if isinstance(data, dict) else None
        path = params.get("file_path") or params.get("notebook_path") if isinstance(params, dict) else None
        if isinstance(path, str) and guard_paths.is_protected(path):
            logger.info("guard edit: ask protected file")
            ask(t("guard.ask_edit", ROOT, path=path))
    except Exception:  # noqa: BLE001  ADR-016: a broken hook lets the call through
        logger.exception("guard edit failed; letting the call through")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run the hook.

    Args:
        argv: Arguments; only `bash` is supported (defaults to `sys.argv[1:]`).

    Returns:
        2 to block the call, else 0.
    """
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["mcp"]:
        return guard_mcp(sys.stdin.read())
    if args[:1] == ["edit"]:
        return guard_edit(sys.stdin.read())
    if args[:1] != ["bash"]:
        print("usage: agentctl guard bash|mcp|edit < hook-input.json", file=sys.stderr)
        return 0
    try:
        command = read_command(sys.stdin.read())
        if not command:
            return 0
        verdict = bash_guard.judge(command)
        if verdict.decision == "block":
            print(t(verdict.reason, ROOT, fragment=verdict.fragment, rule=verdict.rule), file=sys.stderr)
            return 2
        if verdict.decision == "ask":
            logger.info("guard: ask reason=%s", verdict.reason)
            ask(t(verdict.reason, ROOT, fragment=verdict.fragment))
        return 0
    except Exception:  # noqa: BLE001  ADR-016: a broken hook lets the call through
        logger.exception("guard bash failed; letting the call through")
        return 0


if __name__ == "__main__":
    sys.exit(main())
