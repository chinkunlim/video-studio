"""Read agent transcripts and mask secrets in them (shared by `conversations.py` and `handover.py`).

Purpose:
    Claude Code and Antigravity keep conversation transcripts outside the project. These helpers find
    the latest one for the project, turn it into Markdown and mask credentials before anything is
    written. They used to live in `conversations.py`, which `handover.py` imported while
    `conversations.py` imported `handover.py`: moving them here makes the dependency one-way.
    Standard library only (framework file).
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path

from project_config import SECRET_PATTERNS

logger = logging.getLogger(__name__)
FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()

EXTRA_REDACTIONS = [
    (r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[EMAIL]"),
    (r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key)\b(\s*[:=]\s*)\S+", r"\1\2[REDACTED]"),
    (r"(?i)\bBearer\s+[A-Za-z0-9._-]{16,}", "Bearer [REDACTED]"),
]
TOOL_TEXT_LIMIT = 400
ANTIGRAVITY_BRAIN = Path.home() / ".gemini" / "antigravity" / "brain"
PROJECT_SCAN_BYTES = 300_000


def redact(text: str) -> str:
    """Mask secrets, tokens, passwords and e-mail addresses.

    Args:
        text: Raw text.

    Returns:
        Text with sensitive values replaced by `[REDACTED]` / `[EMAIL]`.
    """
    for pattern, _label in SECRET_PATTERNS:
        text = re.sub(pattern, "[REDACTED]", text)
    for pattern, replacement in EXTRA_REDACTIONS:
        text = re.sub(pattern, replacement, text)
    return text


def claude_project_dir(root: Path = ROOT) -> Path:
    """Return where Claude Code stores this project's conversations.

    Args:
        root: Project root.

    Returns:
        `~/.claude/projects/<path with every non-alphanumeric character replaced by '-'>`.
    """
    return Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(root.resolve()))


def latest_claude_transcript(root: Path = ROOT) -> Path | None:
    """Find the most recently updated Claude Code conversation of this project.

    Args:
        root: Project root.

    Returns:
        Path of the `.jsonl` file, or None when there is none.
    """
    folder = claude_project_dir(root)
    files = sorted(folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime) if folder.is_dir() else []
    return files[-1] if files else None


def latest_antigravity_transcript(root: Path = ROOT) -> Path | None:
    """Find the newest Antigravity conversation that belongs to this project.

    Args:
        root: Project root (a conversation belongs to it when its log mentions the path).

    Returns:
        Path of `transcript.jsonl`, or None when there is none.
    """
    if not ANTIGRAVITY_BRAIN.is_dir():
        return None
    marker = str(root.resolve())
    logs = sorted(ANTIGRAVITY_BRAIN.glob("*/.system_generated/logs/transcript.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in logs:
        with path.open(encoding="utf-8", errors="replace") as handle:
            if marker in handle.read(PROJECT_SCAN_BYTES):
                return path
    return None


def antigravity_to_markdown(path: Path) -> str:
    """Convert an Antigravity `transcript.jsonl` into readable Markdown.

    Truncated steps are taken from the sibling `transcript_full.jsonl` when it exists.

    Args:
        path: The `transcript.jsonl` file.

    Returns:
        Markdown with user turns, agent replies, tool calls and shortened tool output.
    """
    def load(file: Path) -> list[dict]:
        """Parse a JSON-lines file, skipping broken lines.

        Args:
            file: File to read.

        Returns:
            Parsed records.
        """
        if not file.exists():
            return []
        rows = []
        for line in file.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
        return rows

    steps, full = load(path), load(path.with_name("transcript_full.jsonl"))
    parts = []
    for idx, step in enumerate(steps):
        step = full[idx] if step.get("truncated_fields") and idx < len(full) else step
        kind, content = step.get("type"), str(step.get("content") or "").strip()
        when = str(step.get("created_at", ""))[:19]
        if kind == "USER_INPUT":
            parts.append(f"### 👤 User — {when}\n\n{content}")
        elif kind == "PLANNER_RESPONSE":
            calls = [f"> 🔧 `{c.get('name', 'tool')}` {str(c.get('args', ''))[:TOOL_TEXT_LIMIT]}" for c in step.get("tool_calls") or []]
            body = "\n\n".join([*calls, content] if content else calls)
            if body:
                parts.append(f"### 🤖 Assistant — {when}\n\n{body}")
        elif kind == "GENERIC" and content:
            parts.append(f"> 📎 結果：{content[:TOOL_TEXT_LIMIT]}")
    return "\n\n".join(parts)


def _block_text(block: object) -> str:
    """Render one message content block as Markdown.

    Args:
        block: A string or a content block dict (`text`, `tool_use`, `tool_result`, `thinking`).

    Returns:
        Markdown text (thinking blocks and empty blocks give an empty string).
    """
    if isinstance(block, str):
        return block
    if not isinstance(block, dict):
        return ""
    kind = block.get("type")
    if kind == "text":
        return str(block.get("text", ""))
    if kind == "tool_use":
        args = json.dumps(block.get("input", {}), ensure_ascii=False)
        return f"> 🔧 `{block.get('name', 'tool')}` {args[:TOOL_TEXT_LIMIT]}"
    if kind == "tool_result":
        content = block.get("content", "")
        body = content if isinstance(content, str) else " ".join(_block_text(c) for c in content or [])
        return f"> 📎 結果：{body.strip()[:TOOL_TEXT_LIMIT]}" if body.strip() else ""
    return ""


def jsonl_to_markdown(path: Path) -> str:
    """Convert a Claude-format `.jsonl` conversation into readable Markdown.

    Args:
        path: The `.jsonl` file.

    Returns:
        Markdown with one section per user / assistant message (sub-agent traffic skipped).
    """
    parts = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if record.get("type") not in ("user", "assistant") or record.get("isSidechain"):
            continue
        content = (record.get("message") or {}).get("content", "")
        blocks = content if isinstance(content, list) else [content]
        body = "\n\n".join(t for t in (_block_text(b).strip() for b in blocks) if t)
        if body:
            only_tools = bool(blocks) and all(isinstance(b, dict) and b.get("type") == "tool_result" for b in blocks)
            who = "📎 Tool result" if only_tools else ("👤 User" if record["type"] == "user" else "🤖 Assistant")
            parts.append(f"### {who} — {str(record.get('timestamp', ''))[:19]}\n\n{body}")
    return "\n\n".join(parts)


def is_antigravity_file(path: Path) -> bool:
    """Tell whether a `.jsonl` file uses the Antigravity step format.

    Args:
        path: File to inspect.

    Returns:
        True when the first record has an Antigravity step type.
    """
    with path.open(encoding="utf-8", errors="replace") as handle:
        first = handle.readline()
    try:
        return json.loads(first).get("type") in ("USER_INPUT", "PLANNER_RESPONSE", "GENERIC")
    except (ValueError, AttributeError):
        return False


def detect_transcript(agent: str = "") -> Path | None:
    """Find this conversation's transcript automatically.

    Args:
        agent: Agent name; Antigravity / Gemini agents look in Antigravity's storage first.

    Returns:
        The newest matching transcript file, or None.
    """
    finders = [latest_claude_transcript, latest_antigravity_transcript]
    if any(word in agent.lower() for word in ("antigravity", "gemini", "agy")):
        finders.reverse()
    return next((p for p in (f() for f in finders) if p), None)


def started_at(path: Path | None) -> str:
    """Read when a conversation started: the first timestamp in its `.jsonl` transcript (ROADMAP R-21).

    Args:
        path: Transcript file, or None.

    Returns:
        ISO time such as `2026-12-22T09:00:00Z`, or "" when there is no transcript or no timestamp.
    """
    if not path or not path.is_file() or path.suffix != ".jsonl":
        return ""
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                stamp = str(json.loads(line).get("timestamp") or "")
            except (ValueError, AttributeError):
                continue
            if stamp:
                return stamp[:19] + "Z" if stamp.endswith("Z") or "." in stamp else stamp
    return ""


def read_transcript(source: Path | None, agent: str = "") -> tuple[str, str]:
    """Load a transcript from a file (any tool) or detect it automatically.

    Args:
        source: Explicit file, or None to auto-detect (Claude Code, Antigravity).
        agent: Agent name, used to decide which tool's storage to check first.

    Returns:
        Tuple of (Markdown text, description of the source); empty text when nothing was found.
    """
    path = source or detect_transcript(agent)
    if path is None or not path.is_file():
        return "", "未取得（請用 --transcript 指定匯出的對話檔）"
    if path.suffix != ".jsonl":
        return path.read_text(encoding="utf-8", errors="replace"), f"`{path.name}`"
    text = antigravity_to_markdown(path) if is_antigravity_file(path) else jsonl_to_markdown(path)
    return text, f"`{path.parent.parent.parent.name if is_antigravity_file(path) else path.name}`"


def secure_folder(folder: Path) -> int:
    """Make the local conversation records private: folder 700, every file in it 600 (third review, privacy).

    Transcripts hold whole conversations; other accounts on the computer must not read them.

    Args:
        folder: `.agents/conversations/` (missing folders are ignored).

    Returns:
        How many files had their permission tightened.
    """
    if not folder.is_dir():
        return 0
    folder.chmod(0o700)
    tightened = 0
    for path in folder.iterdir():
        if path.is_file() and path.stat().st_mode & 0o077:
            path.chmod(0o600)
            tightened += 1
    if tightened:
        logger.info("conversation records made private: %d files", tightened)
    return tightened
