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

logger = logging.getLogger(__name__)

PUNCT = ";&|()<>"
WRAPPERS = {"env", "command", "exec", "nice", "nohup", "time", "builtin", "xargs"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
GIT_OPTS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
SUBSTITUTION_RE = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")
ASSIGNMENT_RE = re.compile(r"[A-Za-z_]\w*=.*")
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


def normalize(words: list[str]) -> list[str]:
    """Strip leading assignments and wrappers (with their options), and the path of the program.

    Args:
        words: One simple command.

    Returns:
        The words starting at the real program, whose name has no folder part; empty when none is left.
    """
    rest = list(words)
    while rest and (ASSIGNMENT_RE.fullmatch(rest[0]) or os.path.basename(rest[0]) in WRAPPERS):
        rest = rest[1:]
        while rest and rest[0].startswith("-"):
            rest = rest[1:]
    return [os.path.basename(rest[0]), *rest[1:]] if rest else []


def _shell_reads_commands(args: list[str]) -> bool:
    """Whether a shell invocation runs commands from `-c` / `-s` or stdin rather than a script file.

    Args:
        args: The shell's arguments (after its name).

    Returns:
        True when no script file is given, or an option cluster contains `c` or `s`.
    """
    for arg in args:
        if arg == "--":
            continue
        if arg.startswith("-") and not arg.startswith("--"):
            if set(arg[1:]) & {"c", "s"}:
                return True
            continue
        if arg.startswith("--"):
            continue
        return False  # a script file: `bash scripts/setup.sh`
    return True


def _is_force_push(args: list[str]) -> bool:
    """Whether a git invocation is a force push.

    Args:
        args: git's arguments (after `git`).

    Returns:
        True for `push` with `-f`, `--force*`, a short-option cluster containing `f`, or a `+refspec`.
    """
    rest = list(args)
    while rest and rest[0].startswith("-"):
        rest = rest[2:] if rest[0] in GIT_OPTS_WITH_VALUE else rest[1:]
    if not rest or rest[0] != "push":
        return False
    for arg in rest[1:]:
        if arg.startswith("--force") or arg.startswith("+"):
            return True
        if arg.startswith("-") and not arg.startswith("--") and "f" in arg[1:]:
            return True
    return False


def judge_words(words: list[str]) -> Verdict:
    """Decide one simple command.

    Args:
        words: The simple command's words.

    Returns:
        A block verdict for a framework intent, else PASS.
    """
    argv = normalize(words)
    if not argv:
        return PASS
    name, args, fragment = argv[0], argv[1:], " ".join(argv)[:80]
    if (name in SHELLS and _shell_reads_commands(args)) or name == "eval":
        return Verdict("block", "RULE-CORE-017", "guard.blocked_shell", fragment)
    if name in {"sudo", "doas", "npm", "npx"} or (name in {"pip", "pip3"} and "install" in args):
        return Verdict("block", "RULE-CORE-008", "guard.blocked_install", fragment)
    if name == "git" and _is_force_push(args):
        return Verdict("block", "RULE-CORE-010", "guard.blocked_push", fragment)
    return PASS


def judge(command: str) -> Verdict:
    """Decide a full Bash command line.

    Args:
        command: The command Claude Code is about to run.

    Returns:
        The first block verdict among its simple commands; "ask" when it cannot be split; else PASS.
    """
    try:
        parts = simple_commands(strip_heredocs(command))
    except ValueError:
        logger.info("guard: command could not be split")
        return Verdict("ask", reason="guard.ask_unparsable")
    for words in parts:
        verdict = judge_words(words)
        if verdict.decision == "block":
            logger.info("guard: blocked rule=%s", verdict.rule)  # never log the command: it may hold secrets
            return verdict
    return PASS
