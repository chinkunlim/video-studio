"""What the guard protects beyond single commands: its own files, secret files, uploads and GitHub writes.

Purpose:
    ISSUE-066: the Bash guard let through `git config core.hooksPath /dev/null`, edits to the hooks and to
    the guard itself, `cat` of secret files, `curl -d @.env`, and `gh pr merge` / `gh repo delete`. These
    helpers decide those cases for `bash_guard.judge_words` (Bash) and for `agentctl guard edit`
    (Edit / Write). They only answer "ask" or "block"; the user decides in Claude Code's dialog.
    Standard library only (framework file).
"""
from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

HOOKS_DIR = ".agents/hooks"  # the framework's git hooks (`doctor` sets core.hooksPath to this)
PROTECTED = (".agents/hooks/", ".git/hooks/", ".claude/settings.json", ".claude/settings.local.json",
             ".agents/lib/bash_guard.py", ".agents/lib/guard_paths.py", ".agents/bin/guard_bash.py")
READ_ONLY = {"cat", "less", "more", "head", "tail", "grep", "rg", "wc", "diff", "ls", "stat", "file", "git", "bat"}
SECRET_RE = re.compile(r"(^|/)(secrets\.env|\.env|\.env\.local|id_[a-z0-9]+|credentials(\.json)?)$|(^|/)\.(ssh|aws)(/|$)")
UPLOAD_FLAGS = {"-T", "--upload-file", "--post-file"}
GH_WRITES = {("pr", "merge"), ("pr", "close"), ("repo", "delete"), ("repo", "archive"), ("repo", "rename"),
             ("repo", "edit"), ("release", "delete"), ("release", "create"), ("issue", "delete"), ("secret", "set"),
             ("secret", "delete"), ("variable", "set"), ("variable", "delete"), ("workflow", "run"), ("run", "cancel")}


def _clean(word: str) -> str:
    """A path word without quotes and a leading `./`.

    Args:
        word: One word of a command.

    Returns:
        The cleaned word.
    """
    word = word.strip("'\"")
    return word[2:] if word.startswith("./") else word


def is_protected(path: str) -> bool:
    """Whether a path is one of the guard's own files (hooks, Claude Code settings, the guard).

    Args:
        path: A path as written (relative or absolute).

    Returns:
        True when it names a protected file or folder.
    """
    clean = "/" + _clean(path).lstrip("/")
    return any("/" + item in clean or clean.endswith("/" + item.rstrip("/")) for item in PROTECTED)


def is_secret(path: str) -> bool:
    """Whether a path is a secret file (`.env`, `secrets.env`, SSH / AWS keys); `.env.example` is not.

    Args:
        path: A path as written.

    Returns:
        True for secret files.
    """
    return bool(SECRET_RE.search(_clean(path)))


def hooks_path_change(args: list[str]) -> bool:
    """Whether `git config …` sets or unsets core.hooksPath to anything but the framework's hooks.

    Args:
        args: git's arguments from the subcommand on (`["config", …]`).

    Returns:
        True when the change turns the framework hooks off.
    """
    if args[:1] != ["config"]:
        return False
    rest = [a for a in args[1:] if a not in ("--local", "--global", "--system", "--worktree")]
    if not rest or "--get" in rest or "--list" in rest or "-l" in rest:
        return False
    keys = [i for i, a in enumerate(rest) if a.lower() == "core.hookspath"]
    if not keys:
        return False
    if "--unset" in rest or "--unset-all" in rest:
        return True
    value = rest[keys[0] + 1] if len(rest) > keys[0] + 1 else None
    return value is not None and _clean(value).rstrip("/") != HOOKS_DIR


def touches_protected(words: list[str], name: str) -> bool:
    """Whether a simple command changes a protected file (or is a redirect target that is one).

    Args:
        words: The simple command as written.
        name: Its program name after `normalize()`.

    Returns:
        True when a protected path appears and the program is not read-only, or the path itself starts the
        part (what follows `>` in `echo x > .git/hooks/pre-push`).
    """
    hits = [w for w in words if is_protected(w)]
    return bool(hits) and (name not in READ_ONLY or is_protected(words[0]))


def reads_secret(words: list[str]) -> bool:
    """Whether a simple command names a secret file.

    Args:
        words: The simple command as written.

    Returns:
        True when any word is a secret path.
    """
    return any(is_secret(w) for w in words[1:]) or (bool(words) and is_secret(words[0]))


def uploads(name: str, args: list[str]) -> bool:
    """Whether curl / wget sends a local file (`-d @file`, `-F k=@file`, `-T`, `--post-file`).

    Args:
        name: Program name.
        args: Its arguments.

    Returns:
        True for an upload.
    """
    if name not in {"curl", "wget"}:
        return False
    return any(a.startswith("@") or "=@" in a or a in UPLOAD_FLAGS or a.startswith("--post-file=") for a in args)


def github_write(name: str, args: list[str]) -> bool:
    """Whether a gh command merges, deletes or changes something on GitHub.

    Args:
        name: Program name.
        args: Its arguments.

    Returns:
        True for the writes in `GH_WRITES` and `gh api` calls that are not GET.
    """
    if name != "gh" or not args:
        return False
    if tuple(args[:2]) in GH_WRITES:
        return True
    if args[0] != "api":
        return False
    for index, arg in enumerate(args):
        method = args[index + 1] if arg in ("-X", "--method") and index + 1 < len(args) else ""
        if (method and method.upper() != "GET") or arg in ("-f", "-F", "--field", "--raw-field", "--input"):
            return True
    return False
