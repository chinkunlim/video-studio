#!/usr/bin/env python3
"""Shared detection rules for secrets, personal data and hard-coded credentials (SPEC-003 phase 2).

Purpose:
    One place for the patterns used by the pre-push scan (`.agents/bin/push_scan.py`,
    fallback when gitleaks is missing) and by `code-review-guard` (hard-coded credentials).
    Every helper returns masked text only: the original secret is never printed or logged.

Rules:
    - Secrets: `project_config.SECRET_PATTERNS` (API keys, tokens, private keys).
    - Personal data: email, Taiwan mobile numbers, Taiwan national ID numbers (checksum verified).
    - Credentials in code: `password = "..."`, PIN, account names, URLs with `user:pass@` or
      `?api_key=` style query values.
    - A line containing `gitleaks:allow` is skipped (same inline marker gitleaks uses).
"""
from __future__ import annotations

import logging
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from project_config import SECRET_PATTERNS  # noqa: E402

logger = logging.getLogger(__name__)

ALLOW_MARKER = "gitleaks:allow"

EMAIL_RE = re.compile(r"(?<![\w.+\\-])([A-Za-z0-9._%+-]+)@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
# `@AGENTS.md`, `pkg@1.2/index.js`: file names, not mail domains
FILE_SUFFIXES = ("md", "py", "js", "ts", "tsx", "json", "toml", "txt", "html", "css", "yml", "yaml", "sh", "png", "jpg", "svg", "lock")
SAFE_EMAIL_DOMAINS = ("example.com", "example.org", "example.net", "example.edu", "test", "localhost", "invalid",
                      "users.noreply.github.com", "anthropic.com")
SAFE_EMAIL_USERS = ("noreply", "no-reply", "user", "name", "you", "your-name", "someone", "test")
# Not inside a longer letters-and-digits run: a SHA-256 in framework.lock can contain "09" + 8 digits (ISSUE-029)
TW_PHONE_RE = re.compile(r"(?<![0-9A-Za-z])09\d{2}[- ]?\d{3}[- ]?\d{3}(?![0-9A-Za-z])")
TW_ID_RE = re.compile(r"(?<![A-Za-z0-9])([A-Z])([12]\d{8})(?![A-Za-z0-9])")
TW_ID_LETTERS = "ABCDEFGHJKLMNPQRSTUVXYWZIO"

# Password-like keys match in any case; account keys only as written (so `userName="Alice"` test data passes)
CREDENTIAL_KEYS = r"(?i:password|passwd|pwd|passcode|pin|pin_code|secret|client_secret|api_key|apikey)|username|USERNAME|account_name|login_name"
CREDENTIAL_ASSIGN_RE = re.compile(
    rf"""(?<![\w.])["']?({CREDENTIAL_KEYS})["']?\s*(?::\s*[\w\[\]|., ]+?)?\s*(?:=|:|=>)\s*["']([^"'\s]{{3,}})["']"""
)
URL_USERINFO_RE = re.compile(r"[a-z][a-z0-9+.-]*://[^/\s:@'\"]+:([^/\s@'\"]+)@", re.I)
URL_KEY_QUERY_RE = re.compile(r"[?&](?:api_?key|key|token|access_token|secret|password|sig)=([^&\s'\"#]{6,})", re.I)
PLACEHOLDER_RE = re.compile(r"^(?:[<{$%].*|.*[>}]$|(?i:x{3,})|\*+|\.\.\.|(?i:your[_-].*)|[A-Z][A-Z0-9_]*|(?i:.*example.*))$")


def mask(value: str) -> str:
    """Hide a secret, keeping only a short prefix so the finding can still be recognised.

    Args:
        value: Matched secret text.

    Returns:
        At most the first 4 characters followed by `***`.
    """
    return value[: min(4, max(len(value) // 4, 1))] + "***"


def tw_id_valid(text: str) -> bool:
    """Verify the checksum of a Taiwan national ID number (to avoid false positives).

    Args:
        text: Ten characters: one capital letter followed by nine digits.

    Returns:
        True when the letter and digits form a valid ID.
    """
    if len(text) != 10 or text[0] not in TW_ID_LETTERS or not text[1:].isdigit():
        return False
    code = TW_ID_LETTERS.index(text[0]) + 10
    digits = [code // 10, code % 10, *map(int, text[1:])]
    weights = [1, 9, 8, 7, 6, 5, 4, 3, 2, 1, 1]
    return sum(d * w for d, w in zip(digits, weights, strict=False)) % 10 == 0


def _email_is_safe(user: str, domain: str) -> bool:
    """Tell whether an email address is a documented placeholder rather than real personal data.

    Args:
        user: Part before `@`.
        domain: Part after `@`.

    Returns:
        True for example / test / noreply addresses.
    """
    domain = domain.lower()
    if domain.rsplit(".", 1)[-1] in FILE_SUFFIXES:
        return True
    if any(domain == d or domain.endswith("." + d) for d in SAFE_EMAIL_DOMAINS):
        return True
    return user.lower() in SAFE_EMAIL_USERS


def secret_findings(line: str) -> list[tuple[str, str]]:
    """Find API keys, tokens and private keys in one line.

    Args:
        line: Text to scan.

    Returns:
        `(label, masked value)` pairs; empty when the line carries `gitleaks:allow`.
    """
    if ALLOW_MARKER in line:
        return []
    found = []
    for pattern, label in SECRET_PATTERNS:
        match = re.search(pattern, line)
        if match:
            found.append((label, mask(match.group(0))))
    return found


def pii_findings(line: str) -> list[tuple[str, str]]:
    """Find personal data (email, Taiwan mobile number, Taiwan national ID) in one line.

    Args:
        line: Text to scan.

    Returns:
        `(label, masked value)` pairs. Labels: `email`, `phone`, `national-id`.
    """
    if ALLOW_MARKER in line:
        return []
    found = [("email", mask(m.group(0))) for m in EMAIL_RE.finditer(line) if not _email_is_safe(m.group(1), m.group(2))]
    found += [("phone", mask(m.group(0))) for m in TW_PHONE_RE.finditer(line)]
    found += [("national-id", mask(m.group(0))) for m in TW_ID_RE.finditer(line) if tw_id_valid(m.group(0))]
    return found


def credential_findings(line: str) -> list[tuple[str, str]]:
    """Find hard-coded accounts, passwords, PINs and URLs carrying keys in one line of code.

    Args:
        line: Source line.

    Returns:
        `(label, masked value)` pairs; placeholders such as `<password>`, `${PASSWORD}`,
        `your_password` or ALL_CAPS environment variable names are ignored.
    """
    if ALLOW_MARKER in line:
        return []
    found = []
    for match in CREDENTIAL_ASSIGN_RE.finditer(line):
        value = match.group(2)
        if not PLACEHOLDER_RE.match(value):
            found.append((f"寫死的 {match.group(1)}", mask(value)))
    for regex, label in ((URL_USERINFO_RE, "網址內含帳密"), (URL_KEY_QUERY_RE, "網址內含金鑰")):
        for match in regex.finditer(line):
            if not PLACEHOLDER_RE.match(match.group(1)):
                found.append((label, mask(match.group(1))))
    return found


def redact_text(text: str) -> str:
    """Mask secrets and key-bearing URL parameters inside free text (log lines, reports).

    Args:
        text: Any text.

    Returns:
        The text with every secret replaced by its masked form.
    """
    for pattern, _label in SECRET_PATTERNS:
        text = re.sub(pattern, lambda m: mask(m.group(0)), text)
    return URL_KEY_QUERY_RE.sub(lambda m: m.group(0).replace(m.group(1), "***"), text)
