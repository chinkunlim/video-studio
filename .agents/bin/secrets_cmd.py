#!/usr/bin/env python3
"""`agentctl secrets` — keep API keys and tokens out of the project folder (ADR-018, RULE-CORE-005).

Purpose:
    `secrets check` lists the keys in `.env` that hold secrets (names only, never values).
    `secrets move` previews moving them to `~/.config/<project>/secrets.env` (permission 600, protected by
    the deny list); `secrets move --yes` does it after a backup of `.env` into the same folder. The
    generated config layer reads `secrets.env` after `.env`, so the program keeps working.

Usage:
    python3 scripts/agentctl.py secrets check
    python3 scripts/agentctl.py secrets move          # preview
    python3 scripts/agentctl.py secrets move --yes    # move (asks the user first: their secrets)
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
import secret_env  # noqa: E402
from messages import t  # noqa: E402
from project_config import load_config  # noqa: E402

logger = logging.getLogger(__name__)


def project_name(root: Path) -> str:
    """The project's name.

    Args:
        root: Project root directory.

    Returns:
        `[project] name`, else the folder name.
    """
    try:
        return str(load_config(root)["project"].get("name") or root.name)
    except (OSError, ValueError, KeyError):
        return root.name


def main(argv: list[str] | None = None) -> int:
    """Run `secrets check` or `secrets move`.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        0, or 1 when `check` finds secrets in `.env`.
    """
    parser = argparse.ArgumentParser(prog="agentctl secrets", description=t("secrets.description", ROOT))
    parser.add_argument("action", choices=["check", "move"])
    parser.add_argument("--yes", action="store_true", help=t("secrets.yes_help", ROOT))
    args = parser.parse_args(argv)
    name = project_name(ROOT)
    env_file = ROOT / ".env"
    keys = secret_env.secret_keys(env_file.read_text(encoding="utf-8") if env_file.is_file() else "")
    target = secret_env.credentials_dir(name) / secret_env.SECRETS_FILE
    if not keys:
        print(t("secrets.none", ROOT, target=target))
        return 0
    if args.action == "check" or not args.yes:
        print(t("secrets.found", ROOT, keys="、".join(keys), target=target))
        return 1 if args.action == "check" else 0
    moved, target, backup = secret_env.move(ROOT, name)
    print(t("secrets.moved", ROOT, keys="、".join(moved), target=target, backup=backup))
    return 0


if __name__ == "__main__":
    sys.exit(main())
