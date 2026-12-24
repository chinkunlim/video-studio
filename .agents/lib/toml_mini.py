"""A small TOML reader for framework scripts (split out of project_config.py, SPEC-022 R4).

Purpose:
    Framework scripts run before any dependency is installed and on Python versions without `tomllib`,
    so `.agents/project.toml` is read with this minimal parser. `project_config` re-exports `parse_toml`.
    Standard library only (framework file).
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def parse_toml(text: str) -> dict[str, Any]:
    """Parse TOML text with the best parser available on this Python version.

    Args:
        text: Raw TOML document.

    Returns:
        Parsed TOML as nested dictionaries.
    """
    try:
        import tomllib

        return tomllib.loads(text)
    except ModuleNotFoundError:
        pass
    try:
        import tomli  # type: ignore[import-not-found,unused-ignore]

        parsed: dict[str, Any] = tomli.loads(text)
        return parsed
    except ModuleNotFoundError:
        return _MiniToml(text).parse()


class _MiniToml:
    """Line-based parser for the TOML subset used by `.agents/project.toml`."""

    def __init__(self, text: str) -> None:
        """Store the document lines.

        Args:
            text: Raw TOML document.
        """
        self.lines = text.splitlines()

    def parse(self) -> dict[str, Any]:
        """Parse tables, arrays of tables, dotted keys and (multi-line) arrays.

        Returns:
            Parsed document as nested dictionaries.
        """
        data: dict[str, Any] = {}
        table = data
        pending = ""
        for raw in self.lines:
            line = _strip_comment(raw).strip()
            if pending:
                pending += " " + line
                if _brackets_balanced(pending):
                    self._assign(table, pending)
                    pending = ""
                continue
            if not line:
                continue
            if line.startswith("[["):
                parts = _split_key(line[2:-2])
                parent = data
                for part in parts[:-1]:
                    parent = parent.setdefault(part, {})
                table = {}
                parent.setdefault(parts[-1], []).append(table)
                continue
            if line.startswith("["):
                table = data
                for part in _split_key(line[1:-1]):
                    table = table.setdefault(part, {})
                continue
            if _brackets_balanced(line):
                self._assign(table, line)
            else:
                pending = line
        return data

    @staticmethod
    def _assign(table: dict[str, Any], line: str) -> None:
        """Assign one `key = value` line into `table`.

        Args:
            table: Current TOML table (mutated in place).
            line: A complete assignment line (arrays already joined).
        """
        key_part, value_part = _split_assignment(line)
        keys = _split_key(key_part)
        for part in keys[:-1]:
            table = table.setdefault(part, {})
        table[keys[-1]] = _ValueParser(value_part.strip()).parse()


def _strip_comment(line: str) -> str:
    """Remove a trailing `#` comment that is not inside a quoted string.

    Args:
        line: One raw TOML line.

    Returns:
        The line without its comment.
    """
    quote = ""
    for idx, ch in enumerate(line):
        if quote:
            if ch == quote and line[idx - 1] != "\\":
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "#":
            return line[:idx]
    return line


def _brackets_balanced(text: str) -> bool:
    """Check whether every `[` outside strings has a matching `]`.

    Args:
        text: Partial or complete TOML value text.

    Returns:
        True when the brackets are balanced (the value is complete).
    """
    depth, quote = 0, ""
    for idx, ch in enumerate(text):
        if quote:
            if ch == quote and text[idx - 1] != "\\":
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
    return depth <= 0


def _split_assignment(line: str) -> tuple[str, str]:
    """Split `key = value` at the first `=` outside quotes.

    Args:
        line: A TOML assignment line.

    Returns:
        Tuple of key text and value text.

    Raises:
        ValueError: When the line has no assignment.
    """
    quote = ""
    for idx, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "=":
            return line[:idx], line[idx + 1 :]
    raise ValueError(f"Invalid TOML line: {line}")


def _split_key(key: str) -> list[str]:
    """Split a dotted key (`a."b.c".d`) into its parts.

    Args:
        key: Raw key text, possibly quoted.

    Returns:
        Key parts with quotes removed.
    """
    parts, buf, quote = [], "", ""
    for ch in key.strip():
        if quote:
            if ch == quote:
                quote = ""
            else:
                buf += ch
        elif ch in ("'", '"'):
            quote = ch
        elif ch == ".":
            parts.append(buf.strip())
            buf = ""
        else:
            buf += ch
    parts.append(buf.strip())
    return parts


class _ValueParser:
    """Recursive-descent parser for TOML values (strings, arrays, scalars)."""

    _ESCAPES = {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}

    def __init__(self, text: str) -> None:
        """Prepare to parse one value.

        Args:
            text: The value text to the right of `=`.
        """
        self.s, self.i = text, 0

    def parse(self) -> Any:
        """Parse the value.

        Returns:
            The Python value (str, list, bool, int, float).
        """
        return self._value()

    def _skip_ws(self) -> None:
        """Advance past whitespace and newlines."""
        while self.i < len(self.s) and self.s[self.i] in " \t\r\n":
            self.i += 1

    def _value(self) -> Any:
        """Parse the value at the current position.

        Returns:
            The parsed value.
        """
        self._skip_ws()
        ch = self.s[self.i]
        if ch in ('"', "'"):
            return self._string(ch)
        if ch == "[":
            return self._array()
        start = self.i
        while self.i < len(self.s) and self.s[self.i] not in ",]":
            self.i += 1
        return _scalar(self.s[start : self.i].strip())

    def _string(self, quote: str) -> str:
        """Parse a basic (`"`) or literal (`'`) string.

        Args:
            quote: The opening quote character.

        Returns:
            The unescaped string.
        """
        self.i += 1
        out = []
        while self.s[self.i] != quote:
            ch = self.s[self.i]
            if quote == '"' and ch == "\\":
                self.i += 1
                ch = self._ESCAPES.get(self.s[self.i], self.s[self.i])
            out.append(ch)
            self.i += 1
        self.i += 1
        return "".join(out)

    def _array(self) -> list[Any]:
        """Parse an array (possibly nested).

        Returns:
            The parsed list.
        """
        self.i += 1
        items: list[Any] = []
        while True:
            self._skip_ws()
            if self.s[self.i] == "]":
                self.i += 1
                return items
            items.append(self._value())
            self._skip_ws()
            if self.s[self.i] == ",":
                self.i += 1


def _scalar(token: str) -> Any:
    """Convert a bare TOML token into bool, int, float or string.

    Args:
        token: Unquoted token text.

    Returns:
        The converted value.
    """
    if token in ("true", "false"):
        return token == "true"
    cleaned = token.replace("_", "")
    for cast in (int, float):
        try:
            return cast(cleaned)
        except ValueError:
            continue
    return token
