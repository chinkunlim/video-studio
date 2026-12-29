"""Mask secrets and personal data in text before it is logged or stored (ISSUE-067, ISSUE-076).

Purpose:
    One set of rules for the product side: `config/logging_setup.py` and `adapters/storage/run_status.py`
    import `redact()` from here, and a new project gets this file copied as is (standard library only,
    no package names), so the rules no longer drift between copies. The framework's
    `.agents/lib/redaction.py` keeps the same rules; `tests/test_issue067.py` feeds every copy the same
    samples.
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

_TOKENS = re.compile(
    r"AIza[0-9A-Za-z_-]{20,}|[0-9]{8,10}:AA[0-9A-Za-z_-]{30,}|gh[opsu]_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,}"
    r"|(?<![A-Za-z0-9])sk-(?:ant-|proj-)?[0-9A-Za-z_-]{20,}|(?:AKIA|ASIA)[0-9A-Z]{16}|xox[abposr]-[0-9A-Za-z-]{10,}"
    r"|(?<![A-Za-z0-9])[sr]k_(?:live|test)_[0-9A-Za-z]{16,}"
    r"|eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"
)
_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:.*?-----END [A-Z ]*PRIVATE KEY-----|.*\Z)", re.S)
_SECRET_QUERY = re.compile(r"(?i)([?&](?:api_?key|key|token|access_token|secret|password|sig)=)[^&\s'\"]+")
_BEARER = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}")
_FLAG = re.compile(r"(?i)(--[\w-]{0,64}(?:password|passwd|token|secret|api-?key)(?:=|\s+))([^\s-]\S*)")
_ASSIGNED = re.compile(
    r"(?i)([\"']?(?<![\w.-])[\w.-]{0,256}?(?:api[_-]?key|access[_-]?key|token|secret|password|passwd|pwd|authorization|cookie"
    r"|session[_-]?id)[\"']?\s*[=:]\s*[\"']?)([^\s\"',;&]+)"
)
_URL_USERINFO = re.compile(r"(?i)\b([a-z][a-z0-9+.-]{0,31}://)[^/\s:@]{1,256}:[^/\s@]{1,256}@")
_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}")
_TW_MOBILE = re.compile(r"(?<![\d-])(?:\+886[-\s]?|0)9\d{2}[-\s]?\d{3}[-\s]?\d{3}(?![\d-])")
_TW_ID = re.compile(r"(?<![A-Za-z0-9])[A-Z][1289]\d{8}(?![A-Za-z0-9])")
_ID_LETTERS = "ABCDEFGHJKLMNPQRSTUVXYWZIO"  # A=10 … in the order the national ID assigns codes


def _valid_tw_id(value: str) -> bool:
    """Whether a Taiwan national ID / resident certificate number has a correct check digit.

    Args:
        value: One letter and nine digits.

    Returns:
        True when the weighted sum is a multiple of 10 (so random codes are rarely masked).
    """
    code = _ID_LETTERS.index(value[0]) + 10
    digits = [int(c) for c in value[1:]]
    weights = (8, 7, 6, 5, 4, 3, 2, 1, 1)
    total = code // 10 + (code % 10) * 9 + sum(d * w for d, w in zip(digits, weights, strict=True))
    return total % 10 == 0


def _mask_assigned(match: re.Match[str], mark: str) -> str:
    """Mask the value of a `key=value` secret, leaving `Authorization: Bearer` to the Bearer rule.

    Args:
        match: An `_ASSIGNED` match.
        mark: What replaces the value.

    Returns:
        The replacement text.
    """
    return match.group(0) if match.group(2).lower().startswith("bearer") else match.group(1) + mark


def redact(text: str, mark: str = "***", email_mark: str = "[EMAIL]", pii: bool = True) -> str:
    """Mask credentials, e-mail addresses and Taiwanese phone / ID numbers.

    Args:
        text: Text about to be logged or saved.
        mark: What replaces a credential.
        email_mark: What replaces an e-mail address ("" keeps addresses).
        pii: Also mask Taiwanese mobile numbers (`[PHONE]`) and national ID numbers (`[ID]`).

    Returns:
        The masked text: private keys, token formats (GitHub, AWS, Stripe, JWT…), URL passwords and query
        secrets, Bearer tokens, `--password x` flags, `key=value` / `"key": "value"` secrets, and e-mail.
    """
    text = _PEM.sub(mark, text)
    # before e-mail: `user:pw@host` is not an address
    text = _URL_USERINFO.sub(lambda m: f"{m.group(1)}{mark}@", text)
    text = _SECRET_QUERY.sub(lambda m: m.group(1) + mark, _TOKENS.sub(mark, text))
    text = _BEARER.sub(lambda m: m.group(1) + mark, text)
    text = _FLAG.sub(lambda m: m.group(1) + mark, text)
    text = _ASSIGNED.sub(lambda m: _mask_assigned(m, mark), text)
    if email_mark:
        text = _EMAIL.sub(email_mark, text)
    if pii:
        text = _TW_MOBILE.sub("[PHONE]", text)
        text = _TW_ID.sub(lambda m: "[ID]" if _valid_tw_id(m.group(0)) else m.group(0), text)
    return text
