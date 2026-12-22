"""Safe writes for the shared records: task cards, the handoff board, indexes (SPEC-011 R7, R8).

Purpose:
    Several agents (or an agent and a hook) can write the same record at once. Every write goes to
    a temporary file that is renamed over the target (a reader never sees half a file), and a
    read-modify-write or "next number" step runs inside one cross-process lock
    (`.agents/.records.lock`, ignored by git) so two writers cannot lose each other's update or
    take the same number.
"""

from __future__ import annotations

import contextlib
import logging
import os
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

logger = logging.getLogger(__name__)
LOCK_NAME = "agentctl-records.lock"

try:  # POSIX
    import fcntl
except ImportError:  # pragma: no cover - not on macOS/Linux
    fcntl = None  # type: ignore[assignment]
try:  # Windows: a one-byte lock at the start of the lock file (ROADMAP R-18)
    import msvcrt
except ImportError:  # pragma: no cover - not on Windows
    msvcrt = None  # type: ignore[assignment]


def git_dir(root: Path, common: bool = False) -> Path:
    """The repository's git folder (or the common one shared by all worktrees).

    Args:
        root: Project root.
        common: The folder shared by every worktree (`--git-common-dir`) instead of this worktree's.

    Returns:
        The folder; `root/.agents` when the project is not a git repository.
    """
    res = subprocess.run(["git", "rev-parse", "--git-common-dir" if common else "--git-dir"], cwd=root,
                         capture_output=True, text=True, check=False)
    if res.returncode != 0 or not res.stdout.strip():
        return root / ".agents"
    folder = Path(res.stdout.strip())
    return folder if folder.is_absolute() else (root / folder).resolve()


def atomic_write(path: Path, text: str) -> None:
    """Write text through a temporary file in the same folder, then rename it over `path`.

    Args:
        path: Target file (its folder is created).
        text: Full new content.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


@contextlib.contextmanager
def records_lock(root: Path) -> Iterator[None]:
    """Hold the project's records lock (re-entrant per process is not supported: take it once).

    Args:
        root: Project root.

    Yields:
        Nothing; other processes wait until the block ends.
    """
    folder = git_dir(root, common=True)  # one lock for every worktree: numbers stay unique across them
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / LOCK_NAME, "a+", encoding="utf-8") as handle:
        _lock(handle, True)
        try:
            yield
        finally:
            _lock(handle, False)


def _lock(handle, take: bool) -> None:
    """Take or release the exclusive lock on an open lock file (fcntl on POSIX, msvcrt on Windows).

    Args:
        handle: The open lock file.
        take: True to wait for and take the lock, False to release it.
    """
    if fcntl is not None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX if take else fcntl.LOCK_UN)
        return
    if msvcrt is None:
        return
    handle.seek(0)
    while True:
        try:  # LK_LOCK retries for about ten seconds, then raises: keep waiting like flock does
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK if take else msvcrt.LK_UNLCK, 1)
            return
        except OSError:
            if not take:
                raise
            logger.info("records lock still held by another process; waiting")
