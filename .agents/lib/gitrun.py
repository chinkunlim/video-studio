"""One way for framework scripts to run git and read its output (replaces seven private copies).

Purpose:
    Several framework scripts each had their own `git()` helper with small differences (stripped or not,
    output on failure or not). They now call `out()`, so a fix to how git is run lands everywhere.
    Standard library only (framework file).
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)
NETWORK = {"fetch", "pull", "push", "ls-remote", "clone"}  # ISSUE-078: these wait on the network
NETWORK_TIMEOUT = 60  # seconds before a network git command gives up
LOCAL_TIMEOUT = 300


def out(root: Path, *args: str, strip: bool = True) -> str:
    """Run a git command in `root` and return its output.

    Args:
        root: Repository folder.
        *args: git arguments.
        strip: Strip surrounding whitespace (False keeps the exact text, e.g. diffs).

    Returns:
        Standard output, or "" when git fails, is missing or times out.
    """
    result = checked(root, *args, strip=strip)
    return "" if result is None else result


def checked(root: Path, *args: str, strip: bool = True) -> str | None:
    """Run a git command and tell a failure apart from empty output (ISSUE-079: checks must fail closed).

    Args:
        root: Repository folder.
        *args: git arguments.
        strip: Strip surrounding whitespace.

    Returns:
        Standard output, or None when git fails, is missing or times out.
    """
    timeout = NETWORK_TIMEOUT if args and args[0] in NETWORK else LOCAL_TIMEOUT
    try:
        res = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False, errors="replace",
                             timeout=timeout)
    except OSError:
        logger.warning("git is not available")
        return None
    except subprocess.TimeoutExpired:  # a dead network must not hang the command (ISSUE-078)
        logger.warning("git %s gave up after %s s", args[:1], timeout)
        return None
    if res.returncode != 0:
        logger.debug("git %s failed: %s", args[:1], res.stderr.strip()[-200:])
        return None
    return res.stdout.strip() if strip else res.stdout
