"""Helpers every skill script needs: find the framework library and print a framework message.

Purpose:
    Ten skill scripts each carried the same `framework_lib()` and eight the same `tr()` (fourth review,
    code health). They now import them from here. A skill script loads this module from the framework it
    ships with (`.agents/lib` next to its `skills/` folder); `tr()` still reads messages from the project
    it runs in, so the project's language setting applies. Standard library only (framework file).
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


def framework_lib(root: Path) -> Path:
    """Folder of the framework library: the project's own `.agents/lib`, else the shared copy (SPEC-009 R1.4).

    Args:
        root: Project root directory.

    Returns:
        `root/.agents/lib`, or `$AGENTCTL_FRAMEWORK_DIR/lib` when the project keeps no copy.
    """
    own = root / ".agents" / "lib"
    shared = os.environ.get("AGENTCTL_FRAMEWORK_DIR", "")
    return own if own.is_dir() or not shared else Path(shared) / "lib"


def tr(key: str, **values: object) -> str:
    """A framework message in the project's language (SPEC-017, ROADMAP R-10).

    Args:
        key: Message key in `.agents/lib/messages.py`.
        **values: Values for the message's fields.

    Returns:
        The message text (run from the project root, so its language setting applies).
    """
    lib = str(framework_lib(Path.cwd()))
    if lib not in sys.path:
        sys.path.insert(0, lib)
    import messages  # type: ignore

    return str(messages.t(key, Path.cwd(), **values))
