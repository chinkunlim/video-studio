#!/usr/bin/env python3
"""`agentctl redaction` — check and turn on log masking in a project's own logging setup (ISSUE-078).

Purpose:
    `redaction` (status) lists every `src/<pkg>/config/logging_setup.py`: whether the masking rules
    `config/redaction.py` are there (`agentctl update` places them) and whether the logging setup uses them.
    `redaction adopt` shows what would be appended; `redaction adopt --yes` appends it. That changes the
    project's own code, so the Bash guard asks the user in Claude Code's dialog first.

Usage:
    python3 scripts/agentctl.py redaction
    python3 scripts/agentctl.py redaction adopt          # preview
    python3 scripts/agentctl.py redaction adopt --yes    # after the user confirms
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))
import log_redaction  # noqa: E402
from messages import t  # noqa: E402

logger = logging.getLogger(__name__)


def status_lines(root: Path) -> list[str]:
    """One line per logging setup.

    Args:
        root: Project root.

    Returns:
        Human-readable lines.
    """
    lines = []
    for target in log_redaction.targets(root):
        rel = target.logging_setup.relative_to(root).as_posix()
        if target.hooked:
            lines.append(t("redaction.on", root, path=rel))
        elif target.has_rules:
            lines.append(t("redaction.ready", root, path=rel))
        else:
            lines.append(t("redaction.no_rules", root, path=rel))
    return lines or [t("redaction.none", root)]


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        0, or 1 when `adopt` finds a logging setup without its rules file.
    """
    parser = argparse.ArgumentParser(description=t("redaction.description", ROOT))
    parser.add_argument("action", nargs="?", choices=("status", "adopt"), default="status")
    parser.add_argument("--yes", action="store_true", help=t("redaction.yes_help", ROOT))
    args = parser.parse_args(argv)
    if args.action == "status":
        print("\n".join(status_lines(ROOT)))
        return 0
    pending = [target for target in log_redaction.targets(ROOT) if not target.hooked]
    missing = [target for target in pending if not target.has_rules]
    for target in missing:
        print(t("redaction.no_rules", ROOT, path=target.logging_setup.relative_to(ROOT).as_posix()))
    ready = [target for target in pending if target.has_rules]
    if not ready:
        print(t("redaction.nothing", ROOT))
        return 1 if missing else 0
    if not args.yes:
        print(t("redaction.preview", ROOT, paths=", ".join(x.logging_setup.relative_to(ROOT).as_posix() for x in ready)))
        print(log_redaction.HOOK_BLOCK)
        return 0
    for target in ready:
        log_redaction.adopt(target)
        print(t("redaction.adopted", ROOT, path=target.logging_setup.relative_to(ROOT).as_posix()))
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
