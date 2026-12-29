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
    python3 scripts/agentctl.py conversations prune --before 2026-12-31          # preview
    python3 scripts/agentctl.py conversations prune --older-than 90 --yes      # delete (the user confirms)
    python3 scripts/agentctl.py conversations redact --yes                     # re-mask with today's rules
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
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

__all__ = ["detect_transcript", "keep_days", "list_summaries", "main", "old_records", "prune", "read_transcript",
           "record_paths", "redact", "redact_records", "started_at", "write_record"]
KEEP_DAYS = 90  # ISSUE-078: the user's choice; `[conversations] keep_days` in .agents/project.toml overrides it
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


def keep_days(config: dict) -> int:
    """How many days of conversation records to keep (ISSUE-078).

    Args:
        config: The project's settings.

    Returns:
        `[conversations] keep_days`, else 90.
    """
    try:
        return int(config.get("conversations", {}).get("keep_days", KEEP_DAYS))
    except (TypeError, ValueError):
        return KEEP_DAYS


def positive_days(text: str) -> int:
    """Parse `--older-than`: a positive number of days (ISSUE-079: 0 or less would list every record).

    Args:
        text: The argument.

    Returns:
        The number of days.

    Raises:
        argparse.ArgumentTypeError: When it is not a whole number above 0.
    """
    try:
        days = int(text)
    except ValueError:
        days = 0
    if days < 1:
        raise argparse.ArgumentTypeError(t('conversations.bad_age', ROOT))
    return days


def old_records(before: str) -> list[Path]:
    """Conversation records dated before a day.

    Args:
        before: Date `YYYY-MM-DD`; files whose name starts with an earlier date count.

    Returns:
        The files, oldest first.
    """
    return [path for path in sorted(FOLDER.glob("*.md")) if path.name[:10] < before] if FOLDER.exists() else []


def prune(before: str) -> int:
    """Delete conversation records dated before `before` (e.g. when the project is finished).

    Args:
        before: Date `YYYY-MM-DD`; files whose name starts with an earlier date are removed.

    Returns:
        Number of deleted files.
    """
    removed = 0
    for path in old_records(before):
        path.unlink()
        removed += 1
    return removed


def redact_records() -> int:
    """Mask saved records again with the current rules (records saved before ISSUE-076 missed some formats).

    Returns:
        Number of files that changed.
    """
    changed = 0
    for path in sorted(FOLDER.glob("*.md")) if FOLDER.exists() else []:
        text = path.read_text(encoding="utf-8", errors="replace")
        cleaned = redact(text)
        if cleaned != text:
            path.write_text(cleaned, encoding="utf-8")
            changed += 1
    return changed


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
    p_prune = sub.add_parser("prune", help="刪除舊的對話紀錄（預設只預覽；--yes 才刪，需使用者確認）")
    when = p_prune.add_mutually_exclusive_group(required=True)
    when.add_argument("--before", help="YYYY-MM-DD")
    when.add_argument("--older-than", type=positive_days, metavar="DAYS", help="超過幾天的紀錄（保留期預設 90 天）")
    p_prune.add_argument("--yes", action="store_true", help="真的刪除")
    p_redact = sub.add_parser("redact", help="用目前的遮蔽規則重新遮蔽既有紀錄（ISSUE-078）")
    p_redact.add_argument("--yes", action="store_true", help="真的改寫（預設只算有幾個檔案會變）")
    p_auto = sub.add_parser("autosave", help="hook 用：保存逐字稿、WIP 快照與 docs/history 摘要（SPEC-011）")
    p_auto.add_argument("--event", default="manual", help="PreCompact、SessionEnd 或 manual")
    p_bundle = sub.add_parser("bundle", help="專案交接包：DATA_DIR/handover/<專案>-<日期>/（SPEC-011）")
    p_bundle.add_argument("--encrypt", action="store_true", help="逐字稿用 openssl 加密（密碼從標準輸入讀）")
    args = parser.parse_args(argv)
    if args.cmd in ("autosave", "bundle"):
        return handover_command(args)
    if args.cmd == "prune":
        before = args.before or (datetime.now() - timedelta(days=args.older_than)).strftime("%Y-%m-%d")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", before):
            print(t('conversations.bad_date', ROOT), file=sys.stderr)
            return 1
        if not args.yes:  # ISSUE-078: deleting is permanent; show first, the user confirms `--yes`
            print(t('conversations.prune_preview', ROOT, count=len(old_records(before)), before=before))
            return 0
        print(t('conversations.pruned', ROOT, count=prune(before)))
        return 0
    if args.cmd == "redact":
        if not args.yes:
            changed = sum(1 for p in FOLDER.glob("*.md") if redact(p.read_text(encoding="utf-8", errors="replace"))
                          != p.read_text(encoding="utf-8", errors="replace")) if FOLDER.exists() else 0
            print(t('conversations.redact_preview', ROOT, count=changed))
            return 0
        print(t('conversations.redacted', ROOT, count=redact_records()))
        return 0
    for path in list_summaries():
        print(path.relative_to(ROOT).as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
