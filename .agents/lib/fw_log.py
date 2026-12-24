"""Framework logging and DATA_DIR in one place (RULE-CORE-012 for the framework itself).

Purpose:
    Framework scripts create module loggers, but until now nothing attached a handler, so what the
    Bash guard blocked, what update_all decided or what an autosave committed left no trace.
    `setup()` is called once per framework process by `agentctl` (and by hooks that run a script
    directly). It writes INFO and above to `DATA_DIR/logs/agentctl.log` (rotated) with the script
    name and a run id, keeps warnings on stderr as before, and masks anything that looks like a
    credential before it is written. `data_dir()` is the single DATA_DIR reader for framework code.
    Standard library only (framework file).
"""
from __future__ import annotations

import logging
import os
import re
import sys
import uuid
from logging.handlers import RotatingFileHandler
from pathlib import Path

logger = logging.getLogger(__name__)

LOG_FILE = "agentctl.log"
LOG_FORMAT = "%(asctime)s %(levelname)s run=%(run_id)s %(script)s %(name)s: %(message)s"
_SECRET_RE = re.compile(
    r"AIza[0-9A-Za-z_-]{20,}|[0-9]{8,10}:AA[0-9A-Za-z_-]{30,}|gh[opsu]_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,}"
    r"|(?<![A-Za-z0-9])sk-(?:ant-|proj-)?[0-9A-Za-z_-]{20,}|(?:AKIA|ASIA)[0-9A-Z]{16}|xox[abposr]-[0-9A-Za-z-]{10,}"
)
_ASSIGNED_RE = re.compile(r"(?i)\b((?:api[_-]?key|token|secret|password|passwd|authorization)\s*[=:]\s*)(\S+)")
_BEARER_RE = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}")
_CONFIGURED = False


def redact(text: str) -> str:
    """Mask credential-looking values in a log message.

    Args:
        text: The message.

    Returns:
        The message with known token formats, `key=value` secrets and bearer tokens replaced by `***`.
    """
    text = _BEARER_RE.sub(r"\1***", _SECRET_RE.sub("***", text))  # bearer first: `Authorization: Bearer x`
    return _ASSIGNED_RE.sub(lambda m: m.group(0) if m.group(2).startswith(("Bearer", "bearer")) else m.group(1) + "***", text)


class _ContextFilter(logging.Filter):
    """Add the run id and script name, and redact the message."""

    def __init__(self, script: str, run_id: str) -> None:
        """Remember what to attach.

        Args:
            script: The framework script's name.
            run_id: Id shared by every record of this run.
        """
        super().__init__()
        self.script, self.run_id = script, run_id

    def filter(self, record: logging.LogRecord) -> bool:
        """Attach context and redact.

        Args:
            record: The record being emitted.

        Returns:
            Always True.
        """
        record.script, record.run_id = self.script, self.run_id
        message = record.getMessage()
        cleaned = redact(message)
        if cleaned != message:
            record.msg, record.args = cleaned, None
        return True


def data_dir(root: Path) -> Path | None:
    """The project's DATA_DIR, in the same order as `doctor`: `AGENTCTL_DATA_DIR`, the project's `.env`, an
    inherited `DATA_DIR` variable, then `.env.example`.

    The project's own `.env` wins over an inherited variable on purpose: Open WebUI exports a global
    `DATA_DIR`, and framework logs must not land in its folder. Only the `DATA_DIR=` line is read; other
    values in `.env` are never parsed or kept.

    Args:
        root: Project root directory.

    Returns:
        The absolute folder (relative values resolve against the project), or None when not configured.
    """
    value = (os.environ.get("AGENTCTL_DATA_DIR", "") or _file_value(root / ".env")
             or os.environ.get("DATA_DIR", "") or _file_value(root / ".env.example"))
    if not value:
        return None
    path = Path(value).expanduser()
    return path if path.is_absolute() else (root / path).resolve()


def _file_value(env_file: Path) -> str:
    """The `DATA_DIR=` value of one env file.

    Args:
        env_file: `.env` or `.env.example`.

    Returns:
        The value without quotes, or "" when the file or the line is missing.
    """
    if not env_file.is_file():
        return ""
    for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.strip().startswith("DATA_DIR="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def setup(root: Path, script: str) -> Path | None:
    """Configure logging for one framework process (once; later calls do nothing).

    Args:
        root: Project root directory.
        script: The script's name, written on every line.

    Returns:
        The log file, or None when DATA_DIR is not configured, does not exist yet or is not writable (then
        only stderr is used).
    """
    global _CONFIGURED
    if _CONFIGURED:
        return None
    _CONFIGURED = True
    run_id = os.environ.setdefault("AGENTCTL_RUN_ID", uuid.uuid4().hex[:8])  # child scripts share the run
    context = _ContextFilter(script, run_id)
    console = logging.StreamHandler(sys.stderr)  # warnings still reach the screen, as before
    console.setLevel(logging.WARNING)
    console.setFormatter(logging.Formatter("%(message)s"))
    console.addFilter(context)
    handlers: list[logging.Handler] = [console]
    target = None
    folder = data_dir(root)
    if folder is not None and folder.is_dir():  # never create DATA_DIR itself: `doctor --fix` owns that
        try:
            (folder / "logs").mkdir(parents=True, exist_ok=True)
            target = folder / "logs" / LOG_FILE
            file_handler = RotatingFileHandler(target, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
            file_handler.setLevel(logging.INFO)
            file_handler.setFormatter(logging.Formatter(LOG_FORMAT))
            file_handler.addFilter(context)
            handlers.append(file_handler)
        except OSError:
            target = None
    logging.basicConfig(level=logging.INFO, handlers=handlers, force=True)
    if target is not None:
        logger.debug("framework logging to %s", target)
    return target
