"""Decide whether a Bash command should be blocked before Claude Code runs it (SPEC-021, ADR-016).

Purpose:
    The deny list in `.claude/settings.json` matches strings, so `sh -c "$(curl …)"`, `/usr/bin/npm`,
    `git -C . push --force` and `eval` slip past it (ROADMAP R-28). This module splits a command into
    simple commands, strips environment assignments, wrappers (`env`, `command`, `xargs`…) and paths,
    and matches the same intents as `agent_permissions.FRAMEWORK_DENY`. It only tightens: the result is
    "pass" (say nothing), "block" or "ask" (the command cannot be split). It is not a security boundary:
    interpreter tricks (`python3 -c`, a script written then run) still get through (RULE-CORE-017).
    Standard library only (framework file).
"""
from __future__ import annotations

import logging
import os
import re
import shlex
from dataclasses import dataclass

import guard_paths  # noqa: E402  (same folder: ISSUE-066 checks)

logger = logging.getLogger(__name__)

PUNCT = ";&|()<>"
WRAPPERS = {"env", "command", "exec", "nice", "nohup", "time", "builtin", "xargs"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
GIT_OPTS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
SUBSTITUTION_RE = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")
ASSIGNMENT_RE = re.compile(r"[A-Za-z_]\w*=.*")
PYTHON_RE = re.compile(r"python(\d+(\.\d+)?)?")
FIND_EXEC = {"-exec", "-execdir", "-ok", "-okdir"}
OTHER_NODE_TOOLS = {"yarn", "yarnpkg", "bun", "bunx", "corepack"}
WIDE_TARGETS = {"", "~", "$HOME", "${HOME}", ".."}  # after stripping trailing `/` and `*`: `/` becomes ""
VARIABLE_TARGET_RE = re.compile(r"\$\{?\w+\}?/?\*?")  # `rm -rf "$DATA_DIR"`: the folder is unknown here (ISSUE-075)
HEREDOC_RE = re.compile(r"<<(-?)\s*(['\"]?)([A-Za-z_]\w*)\2")


def strip_heredocs(command: str) -> str:
    """Remove heredoc bodies: their lines are data for the command, not commands.

    Args:
        command: The full Bash command.

    Returns:
        The command with each heredoc's body and end marker removed (the `<<WORD` stays, so a shell
        fed by a heredoc is still seen as a shell reading stdin).
    """
    lines = command.split("\n")
    kept: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        kept.append(line)
        index += 1
        for dash, _quote, word in HEREDOC_RE.findall(line):
            while index < len(lines):
                body = lines[index].lstrip("\t") if dash else lines[index]
                index += 1
                if body == word:
                    break
    return "\n".join(kept)


@dataclass(frozen=True)
class Verdict:
    """The decision for one command.

    Attributes:
        decision: "pass", "block" or "ask".
        rule: The rule id the block cites (empty for pass / ask).
        reason: Message key in `messages.py` explaining the block or the question.
        fragment: The simple command that matched, for the message (empty for pass).
    """

    decision: str
    rule: str = ""
    reason: str = ""
    fragment: str = ""


PASS = Verdict("pass")


def simple_commands(command: str) -> list[list[str]]:
    """Split a command line into its simple commands, including those inside `$(…)` and backticks.

    Args:
        command: The full Bash command.

    Returns:
        Each simple command as a list of words (quotes removed).

    Raises:
        ValueError: When the command cannot be split (for example an unterminated quote).
    """
    lexer = shlex.shlex(command, posix=True, punctuation_chars=PUNCT + "\n")
    lexer.whitespace = " \t\r"  # a newline separates commands, like `;`
    lexer.whitespace_split = True
    found: list[list[str]] = []
    current: list[str] = []
    for token in lexer:
        if token and set(token) <= set(PUNCT + "\n"):
            if current:
                found.append(current)
            current = []
        else:
            current.append(token)
    if current:
        found.append(current)
    for groups in SUBSTITUTION_RE.findall(command):
        for inner in groups:
            if inner.strip():
                found.extend(simple_commands(inner))
    return found


def strip_wrappers(words: list[str]) -> list[str]:
    """Strip leading assignments and wrappers (with their options), keeping the program as written.

    Args:
        words: One simple command.

    Returns:
        The words starting at the real program (its path unchanged); empty when none is left.
    """
    rest = list(words)
    while rest and (ASSIGNMENT_RE.fullmatch(rest[0]) or os.path.basename(rest[0]) in WRAPPERS):
        rest = rest[1:]
        while rest and rest[0].startswith("-"):
            rest = rest[1:]
    return rest


def normalize(words: list[str]) -> list[str]:
    """Strip leading assignments and wrappers, and the folder part of the program.

    Args:
        words: One simple command.

    Returns:
        The words starting at the real program, whose name has no folder part; empty when none is left.
    """
    rest = strip_wrappers(words)
    return [os.path.basename(rest[0]), *rest[1:]] if rest else []


def _short_flags(arg: str) -> set[str]:
    """The letters of a short-option cluster (`-uf` → {u, f}); empty for anything else.

    Args:
        arg: One argument.

    Returns:
        The option letters.
    """
    return set(arg[1:]) if arg.startswith("-") and not arg.startswith("--") and len(arg) > 1 else set()


def _shell_reads_commands(args: list[str]) -> bool:
    """Whether a shell invocation runs commands from `-c` / `-s` or stdin rather than a script file.

    Args:
        args: The shell's arguments (after its name).

    Returns:
        True when no script file is given, or an option cluster contains `c` or `s`.
    """
    for arg in args:
        if _short_flags(arg) & {"c", "s"}:
            return True
        if not arg.startswith("-"):
            return False  # a script file: `bash scripts/setup.sh`
    return True


def _git_parts(args: list[str]) -> tuple[list[str], list[str]]:
    """Split git's arguments into its `-c key=value` settings and the subcommand with its arguments.

    Args:
        args: git's arguments (after `git`).

    Returns:
        `(settings, rest)`: the `-c` values, and the subcommand onwards.
    """
    settings: list[str] = []
    rest = list(args)
    while rest and rest[0].startswith("-"):
        if rest[0] in GIT_OPTS_WITH_VALUE:
            if rest[0] == "-c" and len(rest) > 1:
                settings.append(rest[1])
            rest = rest[2:]
        else:
            rest = rest[1:]
    return settings, rest


def _git_verdict(args: list[str], fragment: str) -> Verdict:
    """Decide a git invocation: skipped hooks, force pushes and pushes that delete remote refs.

    Args:
        args: git's arguments (after `git`).
        fragment: The command text for the message.

    Returns:
        A block verdict, or PASS.
    """
    settings, rest = _git_parts(args)
    if any(item.lower().startswith("core.hookspath") for item in settings):
        return Verdict("block", "RULE-CORE-010", "guard.blocked_hooks", fragment)
    sub, sub_args = (rest[0], rest[1:]) if rest else ("", [])
    if guard_paths.hooks_path_change(rest):  # ISSUE-066: `git config core.hooksPath x` turns hooks off for good
        return Verdict("block", "RULE-CORE-010", "guard.blocked_hooks", fragment)
    if sub == "commit" and any(a == "--no-verify" or "n" in _short_flags(a) for a in sub_args):
        return Verdict("block", "RULE-CORE-010", "guard.blocked_hooks", fragment)
    if guard_paths.discards_work(rest):  # ISSUE-075: reset --hard, branch -D, clean -f …
        return Verdict("ask", "", "guard.ask_discard", fragment)
    if sub.startswith("credential"):  # ISSUE-080: `git credential fill` prints the stored password
        return Verdict("ask", "RULE-CORE-005", "guard.ask_secret", fragment)
    if guard_paths.changes_remote(rest):  # ISSUE-080: a later push would go somewhere else
        return Verdict("ask", "RULE-CORE-010", "guard.ask_remote", fragment)
    if sub != "push":
        return PASS
    if "--no-verify" in sub_args:
        return Verdict("block", "RULE-CORE-010", "guard.blocked_hooks", fragment)
    for arg in sub_args:
        destructive = arg in ("--delete", "--mirror", "--prune") or "d" in _short_flags(arg)
        refspec_delete = arg.startswith(":") and len(arg) > 1
        forced = arg.startswith("--force") or arg.startswith("+") or "f" in _short_flags(arg)
        if destructive or refspec_delete or forced:
            return Verdict("block", "RULE-CORE-010", "guard.blocked_push", fragment)
    return PASS


def _installer(name: str, args: list[str]) -> bool:
    """Whether a command installs packages around `uv add` / `pnpm add` (RULE-CORE-008).

    Args:
        name: The program name.
        args: Its arguments.

    Returns:
        True for sudo, npm, npx, yarn, bun, corepack (ISSUE-079), pip install, `python -m pip install`,
        `uv pip install`, `pnpm dlx` and `pnpm … -g`.
    """
    if name in {"sudo", "doas", "npm", "npx"}:
        return True
    if name in OTHER_NODE_TOOLS:  # only pnpm manages Node packages (RULE-CORE-008)
        return args not in (["--version"], ["-v"])
    if name in {"pip", "pip3"}:
        return "install" in args
    if PYTHON_RE.fullmatch(name):
        return args[:2] == ["-m", "pip"] and "install" in args
    if name == "uv":
        return args[:2] == ["pip", "install"]
    return name == "pnpm" and (args[:1] == ["dlx"] or bool({"-g", "--global"} & set(args)))  # ISSUE-080: -g


def _wide_delete(name: str, args: list[str]) -> bool:
    """Whether `rm` recursively deletes the home folder, the root or everything here.

    Args:
        name: The program name.
        args: Its arguments.

    Returns:
        True for `rm -r` with a target such as `~`, `/`, `$HOME`, `*` or a bare variable (`"$DATA_DIR"`).
    """
    if name != "rm":
        return False
    recursive = any(a in ("--recursive",) or _short_flags(a) & {"r", "R"} for a in args)
    targets = [a for a in args if not a.startswith("-")]
    wide = any(a.rstrip("/*") in WIDE_TARGETS or a in ("*", "/*", "~/*") for a in targets)
    return recursive and (wide or any(VARIABLE_TARGET_RE.fullmatch(a) for a in targets))


def _push_consent(words: list[str], argv: list[str]) -> bool:
    """Whether a command pushes, or grants push consent, so the user must confirm it (ADR-017).

    Args:
        words: The simple command as written (assignments included).
        argv: The same command after `normalize()`.

    Returns:
        True for `git push`, any `ALLOW_PUSH=…`, and agentctl's pushing commands (`release push|ship --yes`,
        `commit --push`, `closeout`).
    """
    if any(word.startswith("ALLOW_PUSH=") for word in words):
        return True
    name, args = argv[0], argv[1:]
    if name == "git":
        rest = _git_parts(args)[1]
        return rest[:1] == ["push"]
    if not (PYTHON_RE.fullmatch(name) and any(a.endswith("agentctl.py") for a in args[:1])):
        return False
    sub = args[1:]
    if sub[:2] in (["release", "push"], ["release", "ship"]):
        return "--yes" in sub
    moves_secrets = sub[:2] == ["secrets", "move"] and "--yes" in sub  # ADR-018: the user's own secrets
    return (sub[:1] == ["commit"] and "--push" in sub) or sub[:1] == ["closeout"] or moves_secrets


def _changes_project(argv: list[str]) -> bool:
    """Whether an agentctl command changes the project's own code or deletes records for good (ISSUE-078).

    Args:
        argv: The command after `normalize()`.

    Returns:
        True for `redaction adopt --yes` and `conversations prune … --yes`.
    """
    name, args = argv[0], argv[1:]
    if not (PYTHON_RE.fullmatch(name) and any(a.endswith("agentctl.py") for a in args[:1])):
        return False
    sub = args[1:]
    return "--yes" in sub and sub[:2] in (["redaction", "adopt"], ["conversations", "prune"])


def judge_words(words: list[str]) -> Verdict:
    """Decide one simple command.

    Args:
        words: The simple command's words.

    Returns:
        A block or ask verdict for a framework intent, else PASS.
    """
    argv = normalize(words)
    if not argv:
        return PASS
    name, args, fragment = argv[0], argv[1:], " ".join(argv)[:80]
    if guard_paths.hooks_env(words):  # ISSUE-075: `GIT_CONFIG_KEY_0=core.hooksPath … git commit`
        return Verdict("block", "RULE-CORE-010", "guard.blocked_hooks", fragment)
    if (name in SHELLS and _shell_reads_commands(args)) or name == "eval":
        return Verdict("block", "RULE-CORE-017", "guard.blocked_shell", fragment)
    if name == "find":  # `find … -exec sh -c '…' \;` hides the shell in the arguments
        for index, arg in enumerate(args):
            if arg in FIND_EXEC:
                inner = judge_words(args[index + 1:])
                if inner.decision != "pass":
                    return inner
    if _installer(name, args):
        return Verdict("block", "RULE-CORE-008", "guard.blocked_install", fragment)
    if name == "git":
        verdict = _git_verdict(args, fragment)
        if verdict.decision != "pass":
            return verdict
    if _push_consent(words, argv):  # ADR-017: the user confirms in Claude Code's dialog, not the agent
        return Verdict("ask", "RULE-CORE-010", "guard.ask_push", fragment)
    if _changes_project(argv):  # ISSUE-078: the user confirms in Claude Code's dialog
        return Verdict("ask", "", "guard.ask_project_code", fragment)
    if _wide_delete(name, args):
        return Verdict("ask", "", "guard.ask_destructive", fragment)
    if guard_paths.deletes_unknown(words, name, args):  # ISSUE-079, decision S9
        return Verdict("ask", "", "guard.ask_bulk_delete", fragment)
    return _extra_verdict(words, name, args, fragment)


def _extra_verdict(words: list[str], name: str, args: list[str], fragment: str) -> Verdict:
    """ISSUE-066: the guard's own files, secret files, uploads and GitHub writes ask the user.

    Args:
        words: The simple command as written.
        name: Program name after `normalize()`.
        args: Its arguments.
        fragment: The command text for the message.

    Returns:
        An ask verdict, or PASS.
    """
    if guard_paths.touches_protected(words, name):
        return Verdict("ask", "RULE-CORE-017", "guard.ask_protected", fragment)
    if guard_paths.reads_secret(words) or guard_paths.reads_keychain(name, args) \
            or guard_paths.prints_credentials(name, args):
        return Verdict("ask", "RULE-CORE-005", "guard.ask_secret", fragment)
    if guard_paths.uploads(name, args):
        return Verdict("ask", "RULE-CORE-017", "guard.ask_upload", fragment)
    if guard_paths.github_write(name, args):
        return Verdict("ask", "RULE-CORE-010", "guard.ask_github", fragment)
    return PASS


def downloaded_files(parts: list[list[str]]) -> set[str]:
    """Files that curl / wget write in this command line.

    Args:
        parts: The simple commands.

    Returns:
        The output paths, without a leading `./`.
    """
    found: set[str] = set()
    for words in parts:
        argv = normalize(words)
        if not argv or argv[0] not in ("curl", "wget"):
            continue
        flag = "o" if argv[0] == "curl" else "O"
        long_names = ("--output",) if argv[0] == "curl" else ("--output-document",)
        args = argv[1:]
        for index, arg in enumerate(args):
            if index + 1 < len(args) and (arg in long_names or (_short_flags(arg) and arg.endswith(flag))):
                found.add(args[index + 1].removeprefix("./"))
            for name in long_names:
                if arg.startswith(name + "="):
                    found.add(arg.split("=", 1)[1].removeprefix("./"))
    return found


def runs_download(words: list[str], downloads: set[str]) -> bool:
    """Whether a simple command runs a file downloaded earlier in the same line.

    Args:
        words: One simple command.
        downloads: Files written by curl / wget before it.

    Returns:
        True when the program itself, or the script given to a shell / interpreter, is a downloaded file.
    """
    rest = strip_wrappers(words)
    if not rest or not downloads:
        return False
    program = os.path.basename(rest[0])
    if rest[0].removeprefix("./") in downloads:
        return True
    interpreters = program in SHELLS or PYTHON_RE.fullmatch(program) or program in ("node", "perl", "ruby", "source", ".")
    return bool(interpreters) and any(a.removeprefix("./") in downloads for a in rest[1:] if not a.startswith("-"))


def judge(command: str) -> Verdict:
    """Decide a full Bash command line.

    Args:
        command: The command Claude Code is about to run.

    Returns:
        The first block verdict among its simple commands; else the first ask (including a command that
        cannot be split); else PASS.
    """
    try:
        parts = simple_commands(strip_heredocs(command))
    except ValueError:
        logger.info("guard: command could not be split")
        return Verdict("ask", reason="guard.ask_unparsable")
    downloads = downloaded_files(parts)
    asked = PASS
    for words in parts:
        if runs_download(words, downloads):
            verdict = Verdict("block", "RULE-CORE-017", "guard.blocked_download", " ".join(words)[:80])
        else:
            verdict = judge_words(words)
        if verdict.decision == "block":
            logger.info("guard: blocked rule=%s", verdict.rule)  # never log the command: it may hold secrets
            return verdict
        if verdict.decision == "ask" and asked.decision == "pass":
            asked = verdict
    return asked
