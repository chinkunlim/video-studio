#!/usr/bin/env python3
"""commit-msg check: deleting a test file needs a reason and a reference (SPEC-003 R0.6, S23).

Purpose:
    "Tests only grow" is a protection that never depends on the project scale. A commit that
    deletes a test file must say why (`Reason:` line) and what it relates to (`Refs:` line, e.g.
    `Refs: ISSUE-012` or `Refs: ADR-008`). Renames are not deletions. Called by
    `.agents/hooks/commit-msg` with the message file; `agentctl commit --reason ... --refs ...`
    writes both lines.

Usage:
    python3 .agents/bin/check_commit_msg.py .git/COMMIT_EDITMSG
"""
from __future__ import annotations

import logging
from pathlib import Path
import re
import subprocess
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))  # framework library (messages)
from messages import t  # noqa: E402

logger = logging.getLogger(__name__)
TEST_RE = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+\.py$|_test\.(py|go)$|\.(test|spec)\.[jt]sx?$")


def deleted_tests(root: Path) -> list[str]:
    """Staged test files that are deleted (not renamed).

    Args:
        root: Repository root.

    Returns:
        Repo-relative paths.
    """
    res = subprocess.run(["git", "diff", "--cached", "--name-status", "-M", "--diff-filter=D"],
                         cwd=root, capture_output=True, text=True, check=False)
    paths = [ln.split("\t", 1)[1] for ln in res.stdout.splitlines() if "\t" in ln]
    framework = (".agents/bin/", ".agents/lib/")  # framework code such as test_cmd.py, moved out in external mode (Refs: ISSUE-021)
    return [p for p in paths if TEST_RE.search(p) and not p.endswith(("__init__.py", ".md")) and not p.startswith(framework)]


def message_ok(message: str) -> bool:
    """Whether the message has both a `Reason:` and a `Refs:` line with content.

    Args:
        message: Full commit message.

    Returns:
        True when both are present.
    """
    lines = [ln for ln in message.splitlines() if not ln.startswith("#")]
    has = {key: any(re.match(rf"^{key}:\s*\S", ln, re.I) for ln in lines) for key in ("Reason", "Refs")}
    return all(has.values())


def main(argv: list[str] | None = None) -> int:
    """Check the commit message file.

    Args:
        argv: `[message_file]`; defaults to `sys.argv[1:]`.

    Returns:
        1 when a test file is deleted without `Reason:` and `Refs:`, else 0.
    """
    args = sys.argv[1:] if argv is None else argv
    if not args:
        return 0
    root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False).stdout.strip() or ".")
    removed = deleted_tests(root)
    if not removed or message_ok(Path(args[0]).read_text(encoding="utf-8")):
        return 0
    logger.info("blocked test deletion without reason: %s", removed)
    print(t('commit_msg.deleted_test'))
    for path in removed:
        print(f"   - {path}")
    print(t('commit_msg.deleted_test_fix'))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
