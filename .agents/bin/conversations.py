#!/usr/bin/env python3
"""Local conversation records: one transcript + one summary per conversation (never in git).

Purpose:
    Every conversation leaves two Markdown files in `.agents/conversations/` (git-ignored):
      - `YYYY-MM-DD-HHMM-<agent>-transcript.md` : the full conversation, with secrets,
        tokens, passwords and e-mail addresses masked;
      - `YYYY-MM-DD-HHMM-<agent>-summary.md`    : goal, work & decisions, errors & root
        causes, next steps, changed files (written by `closeout`).
    They help the next agent and debugging on this computer and can be deleted when the
    project ends (`prune`). Anything that must survive across computers goes to git instead:
    the handoff board, ADRs and known issues.

Transcript sources (automatic, newest first; the agent's own tool is tried first):
    - Claude Code: `~/.claude/projects/<encoded project path>/*.jsonl`.
    - Antigravity: `~/.gemini/antigravity/brain/<id>/.system_generated/logs/transcript.jsonl`
      (only conversations that mention this project's path).
    - Any other tool (Codex, Cursor…): pass an exported file with `--transcript`
      (Claude / Antigravity `.jsonl`, or plain text / Markdown).

Usage:
    python3 scripts/agentctl.py conversations list
    python3 scripts/agentctl.py conversations prune --before 2026-12-31
"""
from __future__ import annotations

import argparse
from datetime import datetime
import os
from pathlib import Path
import re
import sys

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))

from messages import t  # noqa: E402

from transcripts import (  # noqa: E402  (shared with handover.py; keeps the import one-way)
    detect_transcript,
    secure_folder,
    read_transcript,
    redact,
    started_at,
)

__all__ = ["detect_transcript", "list_summaries", "main", "prune", "read_transcript", "record_paths", "redact",
           "started_at", "write_record"]
FOLDER = ROOT / ".agents" / "conversations"


def record_paths(agent: str, when: datetime | None = None) -> tuple[Path, Path]:
    """Choose new transcript / summary file names for one conversation.

    Args:
        agent: Agent name (sanitised for the file name).
        when: Timestamp of the conversation end (default: now).

    Returns:
        Tuple of (transcript path, summary path); a numeric suffix avoids overwriting.
    """
    stamp = (when or datetime.now()).strftime("%Y-%m-%d-%H%M")
    base = f"{stamp}-{re.sub(r'[^A-Za-z0-9_.-]', '-', agent)}"
    counter, candidate = 2, base
    while (FOLDER / f"{candidate}-summary.md").exists():
        candidate, counter = f"{base}-{counter}", counter + 1
    return FOLDER / f"{candidate}-transcript.md", FOLDER / f"{candidate}-summary.md"


def write_record(agent: str, summary_md: str, transcript_source: Path | None = None) -> tuple[Path, Path]:
    """Write the transcript + summary pair for one conversation.

    Args:
        agent: Agent name.
        summary_md: Summary Markdown (secrets are masked before writing).
        transcript_source: Exported transcript file; None auto-detects Claude Code.

    Returns:
        Tuple of (transcript path, summary path).
    """
    FOLDER.mkdir(parents=True, exist_ok=True)
    transcript_path, summary_path = record_paths(agent)
    text, source = read_transcript(transcript_source, agent)
    header = f"# Transcript — `{agent}`\n\n- **來源**：{source}\n- **配對摘要**：[`{summary_path.name}`]({summary_path.name})\n\n---\n\n"
    transcript_path.write_text(header + redact(text or "（沒有取得對話內容）") + "\n", encoding="utf-8")
    summary_path.write_text(redact(summary_md).rstrip() + f"\n\n- **完整逐字稿**：[`{transcript_path.name}`]({transcript_path.name})\n", encoding="utf-8")
    secure_folder(transcript_path.parent)  # transcripts are private to this account
    return transcript_path, summary_path


def list_summaries(limit: int | None = None) -> list[Path]:
    """List summary files, newest first.

    Args:
        limit: Maximum number of results (None = all).

    Returns:
        Summary paths.
    """
    files = sorted(FOLDER.glob("*-summary.md"), reverse=True) if FOLDER.exists() else []
    return files[:limit] if limit else files


def prune(before: str) -> int:
    """Delete conversation records dated before `before` (e.g. when the project is finished).

    Args:
        before: Date `YYYY-MM-DD`; files whose name starts with an earlier date are removed.

    Returns:
        Number of deleted files.
    """
    removed = 0
    for path in sorted(FOLDER.glob("*.md")) if FOLDER.exists() else []:
        if path.name[:10] < before:
            path.unlink()
            removed += 1
    return removed


def handover_command(args: argparse.Namespace) -> int:
    """Run `autosave` (never fails the hook) or `bundle` from `handover.py` (SPEC-011 R11, R14).

    Args:
        args: Parsed arguments.

    Returns:
        0 for autosave whatever happens; bundle's own result otherwise.
    """
    sys.path.insert(0, str(FW / "bin"))
    import handover  # noqa: E402  (same folder)

    if args.cmd == "autosave":
        try:
            print("\n".join(handover.autosave(ROOT, args.event, handover.hook_input())))
        except (OSError, ValueError, RuntimeError) as exc:  # a hook must never block the agent
            print(t('conversations.autosave_failed', ROOT, exc=exc), file=sys.stderr)
        return 0
    passphrase = None
    if args.encrypt:
        import getpass

        passphrase = getpass.getpass("交接包加密密碼：") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
        if not passphrase:
            print(t('conversations.no_password', ROOT), file=sys.stderr)
            return 1
    try:
        target = handover.bundle(ROOT, passphrase)
    except (OSError, RuntimeError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1
    print(t('conversations.bundle', ROOT, target=target))
    return 0


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments to parse; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser(description="本機對話紀錄（逐字稿 + 摘要，不進 git）")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="列出摘要（新的在前）")
    p_prune = sub.add_parser("prune", help="刪除某日期之前的對話紀錄")
    p_prune.add_argument("--before", required=True, help="YYYY-MM-DD")
    p_auto = sub.add_parser("autosave", help="hook 用：保存逐字稿、WIP 快照與 docs/history 摘要（SPEC-011）")
    p_auto.add_argument("--event", default="manual", help="PreCompact、SessionEnd 或 manual")
    p_bundle = sub.add_parser("bundle", help="專案交接包：DATA_DIR/handover/<專案>-<日期>/（SPEC-011）")
    p_bundle.add_argument("--encrypt", action="store_true", help="逐字稿用 openssl 加密（密碼從標準輸入讀）")
    args = parser.parse_args(argv)
    if args.cmd in ("autosave", "bundle"):
        return handover_command(args)
    if args.cmd == "prune":
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.before):
            print(t('conversations.bad_date', ROOT), file=sys.stderr)
            return 1
        print(t('conversations.pruned', ROOT, count=prune(args.before)))
        return 0
    for path in list_summaries():
        print(path.relative_to(ROOT).as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
