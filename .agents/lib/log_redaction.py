"""Bring log masking to projects made before it existed (ISSUE-078).

Purpose:
    A project's `src/<pkg>/config/logging_setup.py` belongs to the project, so framework updates never
    change it; projects made before ISSUE-067 / ISSUE-076 log secrets and personal data unmasked.
    `agentctl update` places the template's `config/redaction.py` next to it when it is missing (a new
    file, owned by the project from then on), and `agentctl redaction adopt --yes` appends a few lines to
    `logging_setup.py` that mask every log record. The Bash guard shows a confirmation dialog for
    `adopt --yes`, because it changes the project's own code. Standard library only (framework file).
"""
from __future__ import annotations

import hashlib
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

MARK = "# --- added by `agentctl redaction adopt` (ISSUE-078)"
HOOK_BLOCK = f'''

{MARK}: mask secrets and personal data in every log record ---
from typing import Any as _Any  # noqa: E402

from .redaction import redact as _redact  # noqa: E402

_PLAIN_RECORD_FACTORY = logging.getLogRecordFactory()


def _masked_record(*args: _Any, **kwargs: _Any) -> logging.LogRecord:
    """Create a log record whose message is already masked by `config/redaction.py`.

    Args:
        *args: What `logging` passes to the record factory.
        **kwargs: Same.

    Returns:
        The record, with its message, traceback and stack text masked.
    """
    record = _PLAIN_RECORD_FACTORY(*args, **kwargs)
    try:
        message = record.getMessage()
    except (TypeError, ValueError):  # a malformed message is left for logging to report
        return record
    cleaned = _redact(message)
    if cleaned != message:
        record.msg, record.args = cleaned, None
    if record.exc_info:  # tracebacks too; formatters reuse exc_text (ISSUE-079)
        record.exc_text = _redact(logging.Formatter().formatException(record.exc_info))
    if record.stack_info:
        record.stack_info = _redact(record.stack_info)
    return record


logging.setLogRecordFactory(_masked_record)
'''


# Earlier template versions, as `sha256` of the text, so an unchanged copy can be replaced (ISSUE-079).
OLD_RULES_SHA256 = {
    "d11594d2d13d82008ba51888431bb150dd5c88f6cb00896b04a07ce01f81fd73",  # v3.26.2–v3.26.3
    "2265942e955d8c2deef5ecb5cb482b9acdcea365758d49e0dc732a68b71ddbb2",  # f1a9d0b (ISSUE-079, unreleased)
}
# The current rules' digest: inside a project the template file is not at hand (tests keep this in step).
CURRENT_RULES_SHA256 = "1949d64a9b9541a53887016029bb958537d1700288066b365c1dc91c332fdcbe"
OLD_HOOK_SHA256 = {"0e83474011872145b7dd6ff3f758e082dc95a810fbf8a3c6bd2356458b9f85d3"}  # v3.26.3


def _sha(text: str) -> str:
    """The sha256 of a text.

    Args:
        text: Any text.

    Returns:
        Hex digest.
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _state(text: str, current: str, old: set[str]) -> str:
    """Compare a project's copy with the template's.

    Args:
        text: The project's copy.
        current: Digest of the template's current version.
        old: Digests of earlier template versions.

    Returns:
        `current`, `old` (an unchanged earlier version) or `modified`.
    """
    digest = _sha(text)
    return "current" if digest == current else "old" if digest in old else "modified"


def template_rules(template_dir: Path) -> Path:
    """The template's masking rules.

    Args:
        template_dir: Template root.

    Returns:
        `src/project_template/config/redaction.py` under it.
    """
    return template_dir / "src" / "project_template" / "config" / "redaction.py"


def _hook_text(logging_setup_text: str) -> str:
    """The block `adopt` appended, from its mark to the end of the file.

    Args:
        logging_setup_text: Text of `logging_setup.py`.

    Returns:
        The block, stripped; "" when there is none.
    """
    return logging_setup_text[logging_setup_text.index(MARK):].strip() if MARK in logging_setup_text else ""


@dataclass(frozen=True)
class Target:
    """One package's logging setup and its masking state.

    Attributes:
        logging_setup: `src/<pkg>/config/logging_setup.py`.
        has_rules: `config/redaction.py` exists next to it.
        hooked: The logging setup already uses the rules.
        rules_state: `missing`, `current`, `old` (an unchanged earlier template copy) or `modified`.
        hook_state: `none`, `current`, `old`, `modified`, or `other` (masking written another way).
    """

    logging_setup: Path
    has_rules: bool
    hooked: bool
    rules_state: str = "missing"
    hook_state: str = "none"


def targets(root: Path) -> list[Target]:
    """Every package's logging setup in a project.

    Args:
        root: Project root.

    Returns:
        One entry per `src/<pkg>/config/logging_setup.py`.
    """
    found = []
    for path in sorted(root.glob("src/*/config/logging_setup.py")):
        text = path.read_text(encoding="utf-8")
        hooked = MARK in text or "from .redaction import" in text or "config import redaction" in text
        rules = path.parent / "redaction.py"
        rules_state = _state(rules.read_text(encoding="utf-8"), CURRENT_RULES_SHA256, OLD_RULES_SHA256) \
            if rules.is_file() else "missing"
        hook = _hook_text(text)
        hook_state = _state(hook, _sha(HOOK_BLOCK.strip()), OLD_HOOK_SHA256) if hook else "other" if hooked else "none"
        found.append(Target(path, rules.is_file(), hooked, rules_state, hook_state))
    return found


def place_rules(root: Path, template_dir: Path) -> list[Path]:
    """Copy the template's `config/redaction.py` next to every logging setup that has none.

    Args:
        root: Project root.
        template_dir: Template root (the source of the rules).

    Returns:
        The files written (never overwrites an existing one).
    """
    source = template_rules(template_dir)
    if not source.is_file():
        return []
    written = []
    for target in targets(root):
        dest = target.logging_setup.parent / "redaction.py"
        if not dest.exists():
            shutil.copyfile(source, dest)
            logger.info("placed %s", dest)
            written.append(dest)
    return written


def _write_hook(target: Target) -> None:
    """Put the current masking block at the end of a logging setup, replacing an earlier one.

    Args:
        target: The logging setup.
    """
    text = target.logging_setup.read_text(encoding="utf-8")
    if MARK in text:
        text = text[:text.index(MARK)]
    target.logging_setup.write_text(text.rstrip("\n") + "\n" + HOOK_BLOCK, encoding="utf-8")


def refresh(root: Path, template_dir: Path) -> list[Path]:
    """Replace unchanged copies of earlier masking code with the current ones (user decision, ISSUE-079).

    A copy that matches an earlier template version byte for byte was never edited by the project, so
    `agentctl update` swaps it; edited copies are left for `redaction adopt --yes` after the user confirms.

    Args:
        root: Project root.
        template_dir: Template root.

    Returns:
        The files changed.
    """
    changed: list[Path] = []
    if not template_rules(template_dir).is_file():
        return changed
    for target in targets(root):
        if target.rules_state == "old":
            dest = target.logging_setup.parent / "redaction.py"
            shutil.copyfile(template_rules(template_dir), dest)
            changed.append(dest)
        if target.hook_state == "old":
            _write_hook(target)
            changed.append(target.logging_setup)
    for path in changed:
        logger.info("refreshed %s", path)
    return changed


def replace_modified(target: Target, template_dir: Path) -> bool:
    """Replace edited copies with the template's (only after the user confirms `adopt --yes`).

    Args:
        target: The logging setup.
        template_dir: Template root (the source of the rules).

    Returns:
        True when a file was changed.
    """
    changed = False
    rules = template_rules(template_dir)
    if target.rules_state in ("old", "modified") and rules.is_file():
        shutil.copyfile(rules, target.logging_setup.parent / "redaction.py")
        changed = True
    if target.hook_state in ("old", "modified"):
        _write_hook(target)
        changed = True
    if changed:
        logger.info("replaced masking code in %s", target.logging_setup.parent)
    return changed


def adopt(target: Target) -> bool:
    """Append the masking hook to one logging setup.

    Args:
        target: A target with rules and no hook yet.

    Returns:
        True when the file was changed.
    """
    if target.hooked or not target.has_rules:
        return False
    _write_hook(target)
    logger.info("hooked %s", target.logging_setup)
    return True
