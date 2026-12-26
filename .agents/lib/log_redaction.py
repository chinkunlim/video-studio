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
        The record, with its message replaced by the masked text when anything was masked.
    """
    record = _PLAIN_RECORD_FACTORY(*args, **kwargs)
    try:
        message = record.getMessage()
    except (TypeError, ValueError):  # a malformed message is left for logging to report
        return record
    cleaned = _redact(message)
    if cleaned != message:
        record.msg, record.args = cleaned, None
    return record


logging.setLogRecordFactory(_masked_record)
'''


@dataclass(frozen=True)
class Target:
    """One package's logging setup and its masking state.

    Attributes:
        logging_setup: `src/<pkg>/config/logging_setup.py`.
        has_rules: `config/redaction.py` exists next to it.
        hooked: The logging setup already uses the rules.
    """

    logging_setup: Path
    has_rules: bool
    hooked: bool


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
        found.append(Target(path, (path.parent / "redaction.py").is_file(), hooked))
    return found


def place_rules(root: Path, template_dir: Path) -> list[Path]:
    """Copy the template's `config/redaction.py` next to every logging setup that has none.

    Args:
        root: Project root.
        template_dir: Template root (the source of the rules).

    Returns:
        The files written (never overwrites an existing one).
    """
    source = template_dir / "src" / "project_template" / "config" / "redaction.py"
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


def adopt(target: Target) -> bool:
    """Append the masking hook to one logging setup.

    Args:
        target: A target with rules and no hook yet.

    Returns:
        True when the file was changed.
    """
    if target.hooked or not target.has_rules:
        return False
    text = target.logging_setup.read_text(encoding="utf-8")
    target.logging_setup.write_text(text.rstrip("\n") + "\n" + HOOK_BLOCK, encoding="utf-8")
    logger.info("hooked %s", target.logging_setup)
    return True
