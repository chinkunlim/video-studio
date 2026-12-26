"""Tell a network failure from a real result (SPEC-010 R15).

Purpose:
    A check that could not reach its server found nothing: it must say "unchecked" or "could not
    read", never "failed" or "passed". Twice a timeout was taken for a result (ISSUE-022: a pypi.org
    timeout reported as a known vulnerability; ISSUE-025: a GitHub API timeout reported as a failed
    CI). Every online check classifies its error output here.
"""

from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)
NETWORK_ERROR_RE = re.compile(
    r"ReadTimeout|ConnectTimeout|ConnectionError|ConnectionResetError|Max retries exceeded|timed out|"
    r"TLS handshake timeout|Temporary failure in name resolution|Could not resolve host|no such host|"
    r"Network is unreachable|ETIMEDOUT|ECONNRESET|ECONNREFUSED|ENOTFOUND|EAI_AGAIN|error connecting to",
    re.I,
)


def is_network_error(text: str) -> bool:
    """Whether an error output comes from the network (timeout, DNS, TLS, refused connection).

    Args:
        text: Standard error or combined output of the failed command.

    Returns:
        True for network failures; False for other errors (or empty text).
    """
    return bool(text) and bool(NETWORK_ERROR_RE.search(text))


GH_TIMEOUT = 30  # seconds; `gh` waits on the network (ISSUE-078)


def run_gh(args: list[str], cwd: Path, timeout: int = GH_TIMEOUT) -> subprocess.CompletedProcess[str]:
    """Run `gh` with a time limit, so a dead network or a login prompt never hangs a framework command.

    Args:
        args: gh's arguments (without `gh`).
        cwd: Folder to run in.
        timeout: Seconds before giving up.

    Returns:
        The finished process; on a timeout, a failed one (exit code 124) whose stderr says so.
    """
    try:
        return subprocess.run(["gh", *args], cwd=cwd, capture_output=True, text=True, check=False, timeout=timeout)
    except subprocess.TimeoutExpired:
        logger.warning("gh %s gave up after %s s", args[:2], timeout)
        return subprocess.CompletedProcess(["gh", *args], 124, "", f"gh timed out after {timeout} s (network?)")
