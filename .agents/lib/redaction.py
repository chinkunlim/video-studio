"""One way to mask secrets and personal data in text that is logged or saved (ISSUE-067).

Purpose:
    The framework log, conversation transcripts, the template's run log and its logging setup each had
    their own `redact()` with different patterns: one leaked AWS keys and Bearer tokens, all of them leaked
    passwords inside URLs (`https://user:pass@host`), and only transcripts masked e-mail addresses. They now
    call `redact()` here. Token formats come from `project_config.SECRET_PATTERNS`, the list the secrets
    scan uses, so a new format is added in one place. Standard library only (framework file).
"""
from __future__ import annotations

import logging
import re

from project_config import SECRET_PATTERNS

logger = logging.getLogger(__name__)

_TOKENS = re.compile("|".join(f"(?:{pattern})" for pattern, _label in SECRET_PATTERNS))
_BEARER = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}")
_ASSIGNED = re.compile(r"(?i)\b((?:api[_-]?key|token|secret|password|passwd|pwd|authorization)\s*[=:]\s*)(\S+)")
_URL_USERINFO = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def redact(text: str, mark: str = "***", email_mark: str = "[EMAIL]") -> str:
    """Mask credentials and e-mail addresses.

    Args:
        text: Text about to be logged or saved.
        mark: What replaces a credential.
        email_mark: What replaces an e-mail address ("" keeps addresses).

    Returns:
        The text with token formats, Bearer tokens, `key=value` secrets, URL passwords and e-mail addresses masked.
    """
    text = _URL_USERINFO.sub(lambda m: f"{m.group(1)}{mark}@", text)  # before e-mail: `user:pw@host` is not an address
    text = _BEARER.sub(lambda m: m.group(1) + mark, _TOKENS.sub(mark, text))
    text = _ASSIGNED.sub(lambda m: m.group(0) if m.group(2).lower().startswith("bearer") else m.group(1) + mark, text)
    return _EMAIL.sub(email_mark, text) if email_mark else text
