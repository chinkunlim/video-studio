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
import posixpath
import re

logger = logging.getLogger(__name__)

HOOKS_DIR = ".agents/hooks"  # the framework's git hooks (`doctor` sets core.hooksPath to this)
PROTECTED = (".agents/hooks/", ".git/hooks/", ".claude/settings.json", ".claude/settings.local.json",
             ".agents/lib/bash_guard.py", ".agents/lib/guard_paths.py", ".agents/bin/guard_bash.py",
             # ISSUE-075 (S7): what the hooks run, CI (it sees the repository's secrets) and the MCP servers
             ".agents/bin/check_staged.py", ".agents/bin/check_commit_msg.py", ".agents/bin/push_scan.py",
             ".agents/skills/code-review-guard/scripts/review_guard.py", ".github/workflows/", ".mcp.json")
READ_ONLY = {"cat", "less", "more", "head", "tail", "grep", "rg", "wc", "diff", "ls", "stat", "file", "git", "bat"}
SECRET_RE = re.compile(r"(^|/)(secrets\.env|\.env|\.env\.local|id_[a-z0-9]+|credentials(\.json)?)$|(^|/)\.(ssh|aws)(/|$)"
                       r"|(^|/)\.config(/[^/]+)?/?$")  # `grep -r TOKEN ~/.config` reads every secrets.env (ISSUE-075)
UPLOAD_FLAGS = {"-T", "--upload-file", "--post-file", "--body-file"}
HOOKS_ENV_RE = re.compile(r"(?i)^GIT_CONFIG_(KEY_\d+|PARAMETERS)=.*core\.hookspath")
KEYCHAIN_READS = {"find-generic-password", "find-internet-password"}
GH_WRITES = {("pr", "merge"), ("pr", "close"), ("repo", "delete"), ("repo", "archive"), ("repo", "rename"),
             ("repo", "edit"), ("release", "delete"), ("release", "create"), ("issue", "delete"), ("secret", "set"),
             ("secret", "delete"), ("variable", "set"), ("variable", "delete"), ("workflow", "run"), ("run", "cancel"),
             # ISSUE-075 (S8): public writes on GitHub (the user's repositories are public)
             ("pr", "comment"), ("pr", "create"), ("pr", "review"), ("pr", "edit"), ("pr", "reopen"),
             ("pr", "ready"), ("issue", "create"), ("issue", "comment"), ("issue", "edit"), ("issue", "close"),
             ("issue", "reopen"), ("issue", "transfer"), ("release", "upload"), ("release", "edit"),
             ("gist", "create"), ("gist", "edit"), ("repo", "create"), ("label", "create"), ("label", "edit"),
             ("label", "delete")}
API_FIELD_FLAGS = ("-f", "-F", "--field", "--raw-field", "--input")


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
    """Whether a path is one of the guard's own files (hooks, Claude Code settings, the guard, what hooks run).

    Args:
        path: A path as written (relative or absolute); `a/../b` is normalised first (ISSUE-075).

    Returns:
        True when it names a protected file or a file inside a protected folder.
    """
    clean = "/" + posixpath.normpath(_clean(path)).lstrip("/")
    for item in PROTECTED:
        if item.endswith("/"):
            if "/" + item in clean + "/":
                return True
        elif clean.endswith("/" + item):
            return True
    return False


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
    for index, arg in enumerate(args):
        if arg.startswith("@") or "=@" in arg or arg in UPLOAD_FLAGS:
            return True
        if arg.startswith(("--post-file=", "--body-file=", "--data-urlencode=")) and "@" in arg:
            return True
        if arg.startswith(("--post-file=", "--body-file=")):
            return True
        if arg == "--data-urlencode" and index + 1 < len(args) and "@" in args[index + 1]:
            return True
    return False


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
        if arg.startswith("--method="):
            method = arg.split("=", 1)[1]
        elif arg.startswith("-X") and len(arg) > 2:  # `-XPOST` (ISSUE-075, S2)
            method = arg[2:].lstrip("=")
        if method and method.upper() != "GET":
            return True
        attached = arg.startswith(("-f", "-F")) and not arg.startswith("--") and len(arg) > 2
        if arg in API_FIELD_FLAGS or attached or arg.startswith(tuple(f + "=" for f in API_FIELD_FLAGS if f.startswith("--"))):
            return True
    return False


def hooks_env(words: list[str]) -> bool:
    """Whether a command sets core.hooksPath through git's environment variables (ISSUE-075, S1).

    Args:
        words: The simple command as written (assignments and `export` arguments included).

    Returns:
        True for `GIT_CONFIG_KEY_<n>=core.hooksPath` and `GIT_CONFIG_PARAMETERS=…core.hooksPath…`.
    """
    return any(HOOKS_ENV_RE.match(word) for word in words)


def reads_keychain(name: str, args: list[str]) -> bool:
    """Whether a command prints a password from the macOS Keychain (ISSUE-075, S5).

    Args:
        name: Program name.
        args: Its arguments.

    Returns:
        True for `security find-…-password -w|-g`, `security dump-keychain` and `security export`.
    """
    if name != "security" or not args:
        return False
    if args[0] in KEYCHAIN_READS:
        return "-w" in args or "-g" in args
    return args[0] in {"dump-keychain", "export"}


def discards_work(rest: list[str]) -> bool:
    """Whether a git command throws away uncommitted changes or local history (ISSUE-075, S9).

    Args:
        rest: git's subcommand and its arguments.

    Returns:
        True for `reset --hard`, `branch -D`, `tag -d`, `update-ref`, `clean -f`, `checkout -- …`,
        `restore` of the working tree and `stash drop|clear`.
    """
    if not rest:
        return False
    sub, args = rest[0], rest[1:]
    flags = {letter for arg in args if arg.startswith("-") and not arg.startswith("--") for letter in arg[1:]}
    if sub == "reset":
        return "--hard" in args
    if sub == "branch":
        deleting = "d" in flags or "--delete" in args
        return "D" in flags or (deleting and ("f" in flags or "--force" in args))
    if sub == "tag":
        return "d" in flags or "--delete" in args
    if sub == "clean":
        return ("f" in flags or "--force" in args) and not ("n" in flags or "--dry-run" in args)
    if sub == "checkout":
        return "--" in args or "." in args or "f" in flags or "--force" in args
    if sub == "restore":
        staged_only = ("S" in flags or "--staged" in args) and not ("W" in flags or "--worktree" in args)
        return not staged_only
    if sub == "stash":
        return args[:1] in (["drop"], ["clear"])
    return sub == "update-ref"
