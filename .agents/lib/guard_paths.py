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
import os
import posixpath
import re

logger = logging.getLogger(__name__)

HOOKS_DIR = ".agents/hooks"  # the framework's git hooks (`doctor` sets core.hooksPath to this)
PROTECTED = (".agents/hooks/", ".git/hooks/", ".claude/settings.json", ".claude/settings.local.json",
             ".agents/lib/bash_guard.py", ".agents/lib/guard_paths.py", ".agents/bin/guard_bash.py",
             # ISSUE-075 (S7): what the hooks run, CI (it sees the repository's secrets) and the MCP servers
             ".agents/bin/check_staged.py", ".agents/bin/check_commit_msg.py", ".agents/bin/push_scan.py",
             ".agents/skills/code-review-guard/scripts/review_guard.py", ".github/workflows/", ".mcp.json",
             ".git/config", ".gitconfig")  # ISSUE-081: an edit there turns hooks off or redirects pushes
READ_ONLY = {"cat", "less", "more", "head", "tail", "grep", "rg", "wc", "diff", "ls", "stat", "file", "git", "bat"}
SECRET_RE = re.compile(r"(^|/)(secrets\.env|\.env|\.env\.local|id_[a-z0-9]+|credentials(\.json)?)$|(^|/)\.(ssh|aws)(/|$)"
                       r"|(^|/)\.config(/[^/]+)?/?$"  # `grep -r TOKEN ~/.config` reads every secrets.env (ISSUE-075)
                       # ISSUE-080: other tools' login tokens
                       r"|(^|/)(\.netrc|\.git-credentials)$|(^|/)\.config/gh/hosts\.ya?ml$"
                       r"|^(~|\$\{?HOME\}?|/(Users|home)/[^/]+)/\.(npmrc|pypirc)$"  # a project's own .npmrc holds settings
                       r"|(^|/)\.docker/config\.json$|(^|/)\.kube/config$")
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
    if {"--unset", "--unset-all", "unset"} & set(rest):  # ISSUE-081: git 2.46 `git config unset <key>`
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


DELETERS = {"rm", "shred", "unlink", "rmdir"}
CONFIG_WRITES = {"--unset", "--unset-all", "--add", "--replace-all", "--remove-section", "--rename-section"}
CONFIG_READS = {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "-l"}
CONFIG_VALUE_FLAGS = {"--file", "-f", "--blob", "--type", "--default", "--comment", "--value"}
CONFIG_WRITE_ACTIONS = {"set", "unset", "rename-section", "remove-section"}  # git 2.46 `git config <action>`
CONFIG_ACTIONS = CONFIG_WRITE_ACTIONS | {"get", "list", "get-color", "get-colorbool"}
REMOTE_KEY_RE = re.compile(r"remote\..+\.(push)?url|url\..+\.(push)?insteadof")


def prints_credentials(name: str, args: list[str]) -> bool:
    """Whether a command prints a stored login token (ISSUE-080).

    Args:
        name: Program name after normalising.
        args: Its arguments.

    Returns:
        True for `gh auth token` and `gh auth status --show-token` / `-t`.
    """
    if name != "gh" or args[:1] != ["auth"]:
        return False
    return args[1:2] == ["token"] or (args[1:2] == ["status"] and bool({"--show-token", "-t"} & set(args)))


def _config_words(args: list[str]) -> list[str]:
    """The words of a `git config` call that are not options or option values, lower-cased.

    Args:
        args: `git config`'s arguments.

    Returns:
        The action (`set`, `unset`, `get` …, when given), the key and the value, in order.
    """
    words: list[str] = []
    skip = False
    for arg in args:
        if skip:
            skip = False
        elif arg in CONFIG_VALUE_FLAGS:  # `--file .git/config`: the next word is the option's value
            skip = True
        elif not arg.startswith("-"):
            words.append(arg.lower())
    return words


def changes_remote(rest: list[str]) -> bool:
    """Whether a git command changes where fetches and pushes go (ISSUE-080, ISSUE-081).

    Args:
        rest: git's subcommand and its arguments.

    Returns:
        True for `remote add|set-url|rename|remove|rm`, `config --edit` and `config` setting, unsetting or removing
        `remote.*.url`, `remote.*.pushurl` or `url.*.insteadOf` / `pushInsteadOf`, in the old form and the
        newer `git config set|unset` form, with or without `--file`.
    """
    if not rest:
        return False
    sub, args = rest[0], rest[1:]
    if sub == "remote":
        return args[:1] in (["add"], ["set-url"], ["rename"], ["remove"], ["rm"])
    if sub != "config" or CONFIG_READS & set(args):
        return False
    words = _config_words(args)
    if {"-e", "--edit"} & set(args) or words[:1] == ["edit"]:  # GIT_EDITOR can rewrite the whole file
        return True
    action = words.pop(0) if words and words[0] in CONFIG_ACTIONS else ""
    if not words or action in CONFIG_ACTIONS - CONFIG_WRITE_ACTIONS:
        return False
    if action in ("rename-section", "remove-section") or {"--rename-section", "--remove-section"} & set(args):
        return bool(re.match(r"(remote|url)\.", words[0]))
    writes = bool(action) or len(words) > 1 or bool(CONFIG_WRITES & set(args))  # `git config <key>` alone reads
    return writes and bool(REMOTE_KEY_RE.fullmatch(words[0]))


def deletes_unknown(words: list[str], name: str, args: list[str]) -> bool:
    """Whether a command deletes or overwrites files it does not name (ISSUE-079, decision S9).

    Args:
        words: The simple command as written (wrappers such as `xargs` included).
        name: Program name after normalising.
        args: Its arguments.

    Returns:
        True for `xargs rm`, `find -delete`, `find -exec rm`, `truncate`, `shred`, `dd of=<file>` and
        `rsync --delete…` / `--remove-source-files`.
    """
    if name in DELETERS and "xargs" in {os.path.basename(word) for word in words}:
        return True
    if name == "find":
        execs = [args[i + 1] for i, arg in enumerate(args[:-1]) if arg in ("-exec", "-execdir", "-ok", "-okdir")]
        return "-delete" in args or any(os.path.basename(cmd) in DELETERS for cmd in execs)
    if name in ("truncate", "shred"):
        return True
    if name == "rsync":  # ISSUE-080: deletes what the destination has and the source does not
        return any(arg.startswith("--delete") or arg in ("--del", "--remove-source-files") for arg in args)
    return name == "dd" and any(arg.startswith("of=") and arg != "of=/dev/null" for arg in args)
