#!/usr/bin/env python3
"""Run one framework script with framework logging set up first (used by `agentctl`).

Purpose:
    `agentctl` starts every framework script as its own process. Each process needs logging set up
    before the script's code runs, and the scripts themselves stay unchanged: this launcher calls
    `fw_log.setup()`, then runs the script as `__main__` with its own folder first on `sys.path`
    (scripts import their neighbours) and the original arguments. Exit codes, stdin and stdout pass
    through unchanged. Standard library only (framework file).

Usage:
    python3 .agents/lib/fw_run.py <script.py> [arguments...]   # cwd = project root
"""
from __future__ import annotations

import logging
import runpy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fw_log  # noqa: E402

logger = logging.getLogger(__name__)


def main(argv: list[str]) -> None:
    """Set up logging and run the script.

    Args:
        argv: `[script, *arguments]`.
    """
    script = Path(argv[0]).resolve()
    fw_log.setup(Path.cwd(), script.stem)
    sys.argv = [str(script), *argv[1:]]
    sys.path[0] = str(script.parent)
    runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__":
    main(sys.argv[1:])
