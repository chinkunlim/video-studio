#!/usr/bin/env python3
"""Automatic conversation records, work-in-progress snapshots and the end-of-project handover (SPEC-011).

Purpose:
    Records written only at "收工" were missing for months (v3.7–v3.12 had no Claude Code record).
    This module is what hooks and commands call, so nothing depends on an agent remembering:

    - `autosave` (Claude Code PreCompact / SessionEnd hook): the transcript, secrets masked, into
      `.agents/conversations/` (one file per session, overwritten), a WIP snapshot in the
      worktree's git folder, and a short summary in `docs/history/` (local only, ignored by git: ADR-022).
    - `wip` / `history`: read by `status --brief` and by `closeout`.
    - `bundle`: everything a successor needs, in `DATA_DIR/handover/<project>-<date>/`.

    No model is called; a failure never blocks the agent (autosave always exits 0).
"""

from __future__ import annotations

import json
import logging
import os
import re
import select
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))
sys.path.insert(0, str(FW / "bin"))

import collab  # noqa: E402
import records_io  # noqa: E402

logger = logging.getLogger(__name__)
HISTORY_HEADER = "# 對話歷史 (History)\n\n每場對話一份摘要（目標、做了什麼、未完成的檔案、下一步），由 hook 或收尾自動寫入；逐字稿只在本機 `.agents/conversations/`（SPEC-011）。\n\n| 時間 | Agent | 摘要 | 來源 |\n|---|---|---|---|\n"


def _git(root: Path, *args: str) -> str:
    """Run git and return its stripped output ("" on failure).

    Args:
        root: Project root.
        *args: Git arguments.

    Returns:
        Standard output.
    """
    import gitrun  # noqa: E402  (framework library: the one git runner)

    return gitrun.out(root, *args)


def wip_path(root: Path) -> Path:
    """Where this worktree's work-in-progress snapshot lives (git folder: never tracked).

    Args:
        root: Project root.

    Returns:
        The snapshot path.
    """
    return records_io.git_dir(root) / "agentctl" / "wip.json"


def snapshot(root: Path, agent: str, session: str, event: str) -> dict:
    """Describe the unfinished work: uncommitted files by task card, diff size, last task notes.

    Args:
        root: Project root.
        agent: Agent whose session ends or compacts.
        session: Short session id.
        event: `PreCompact`, `SessionEnd` or `manual`.

    Returns:
        The snapshot dict.
    """
    status = subprocess.run(["git", "status", "--porcelain", "-uall"], cwd=root, capture_output=True, text=True, check=False).stdout
    # not stripped: the first line's leading space is part of the two status columns
    changed = [line[3:].split(" -> ")[-1].strip('"') for line in status.splitlines() if line.strip()]
    notes, goals, todos = {}, [], []
    for card in in_progress_cards(root):  # every card, not only those with paths (R-20)
        task = str(card.get("id"))
        goals.append(f"{task}：{card.get('title', '')}")
        items = card.get("done_items")
        if isinstance(items, list) and items:
            notes[task] = str(items[-1])
        todo = card.get("todo_items") or ""
        todo = "；".join(map(str, todo)) if isinstance(todo, list) else str(todo)
        if todo.strip():
            todos.append(f"{task}：{todo.strip()}")
    import roadmap  # noqa: E402  (.agents/lib)

    goals += [f"{item['id']}：{item['title']}" for item in roadmap.items(root / "docs" / "ROADMAP.md") if item["status"] == "進行中"]
    today = datetime.now().strftime("%Y-%m-%d 00:00")
    commits = [ln for ln in _git(root, "log", f"--since={today}", "--format=%h %s").splitlines() if ln][:10]
    stat = _git(root, "diff", "--shortstat", "HEAD")
    return {"agent": agent, "session": session, "event": event, "saved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "head": _git(root, "log", "-1", "--format=%h %s")[:100], "files": collab.group_by_task(root, changed),
            "diffstat": stat, "notes": notes, "goals": goals, "todos": todos, "commits": commits}


def in_progress_cards(root: Path) -> list[dict]:
    """Every in-progress task card, with or without paths (ROADMAP R-20).

    Args:
        root: Project root.

    Returns:
        Card dicts; unreadable cards are skipped with a warning.
    """
    cards = []
    for path in sorted((root / ".agents" / "tasks").glob("TASK-*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("task card unreadable path=%s: %s", path.name, exc)
            continue
        if data.get("status") == "in_progress":
            cards.append(data)
    return cards


def read_wip(root: Path) -> dict | None:
    """Load the last snapshot.

    Args:
        root: Project root.

    Returns:
        The snapshot, or None when there is none (or it is unreadable).
    """
    path = wip_path(root)
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, ValueError) as exc:
        logger.warning("wip snapshot unreadable: %s", exc)
        return None


def clear_wip(root: Path) -> None:
    """Forget the snapshot once the work was closed out properly.

    Args:
        root: Project root.
    """
    wip_path(root).unlink(missing_ok=True)


def summary_markdown(snap: dict, title: str) -> str:
    """Render a snapshot as a short summary for `docs/history/` and the local record.

    Args:
        snap: Output of `snapshot()`.
        title: First line, e.g. `自動保存（SessionEnd）`.

    Returns:
        Markdown text.
    """
    lines = [f"# {title} — `{snap['agent']}` {snap['saved_at']}", "", f"- **最新 commit**：`{snap['head'] or '-'}`",
             f"- **未提交**：{snap['diffstat'] or '沒有'}", ""]
    if snap.get("goals"):
        lines += ["## 目標\n", *[f"- {goal}" for goal in snap["goals"]], ""]
    if snap.get("commits"):
        lines += ["## 今天的 commit\n", *[f"- `{c[:100]}`" for c in snap["commits"]], ""]
    if snap["files"]:
        lines.append("## 未完成的檔案（依任務卡）\n")
        for key, files in snap["files"].items():
            lines.append(f"- **{key if key != '-' else '沒有任務卡'}**：" + "、".join(f"`{f}`" for f in files[:15]) + (" …" if len(files) > 15 else ""))
        lines.append("")
    if snap["notes"]:
        lines.append("## 最後的任務筆記\n")
        lines += [f"- **{task}**：{note}" for task, note in snap["notes"].items()]
        lines.append("")
    nexts = snap.get("todos") or [f"{task}（接著最後的筆記）：{note}" for task, note in snap["notes"].items()]
    lines.append("## 下一步\n")
    lines += [f"- {item}" for item in nexts]
    lines.append(("\n" if nexts else "") + "接手前先看上面的未完成檔案；確認後用 `agentctl commit --paths …` 提交，或 `agentctl task claim TASK-NNN` 接手。")
    return "\n".join(lines) + "\n"


def write_history(root: Path, name: str, agent: str, summary: str, source: str) -> Path | None:
    """Write a summary to `docs/history/` (local only, ADR-022) and keep `INDEX.md` one row per summary (R13).

    Args:
        root: Project root.
        name: File stem, e.g. `2026-12-22-1405-claude-code-ab12cd34`.
        agent: Agent name.
        summary: Summary Markdown (secrets are masked here).
        source: Where it came from (`SessionEnd`, `closeout`…).

    Returns:
        The summary path, or None for a project without `docs/`.
    """
    if not (root / "docs").is_dir():
        return None
    import transcripts as conversations  # noqa: E402  (framework library: transcript reading and masking)

    folder = root / "docs" / "history"
    path = folder / f"{name}.md"
    first = next((ln.lstrip("# ").strip() for ln in summary.splitlines() if ln.strip()), name)
    with records_io.records_lock(root):
        records_io.atomic_write(path, conversations.redact(summary))
        index = folder / "INDEX.md"
        text = index.read_text(encoding="utf-8") if index.is_file() else HISTORY_HEADER
        row = f"| {datetime.now().strftime('%Y-%m-%d %H:%M')} | `{agent}` | [{first[:60]}]({path.name}) | {source} |"
        rows = [ln for ln in text.splitlines() if f"]({path.name})" not in ln]
        records_io.atomic_write(index, "\n".join(rows).rstrip() + "\n" + row + "\n")
    return path


def hook_input() -> dict:
    """Read the Claude Code hook JSON from standard input (empty when run by hand).

    Returns:
        The parsed object, or {}.
    """
    if sys.stdin is None or sys.stdin.isatty():
        return {}
    try:
        # a hook writes its JSON and closes stdin; a script or test may leave stdin open and empty, so
        # never wait more than a moment (reading blindly hung forever: ISSUE-036)
        ready, _, _ = select.select([sys.stdin], [], [], 1.0)
        if not ready:
            return {}
        raw = sys.stdin.read()
        return json.loads(raw) if raw.strip() else {}
    except (OSError, ValueError) as exc:
        logger.warning("hook input unreadable: %s", exc)
        return {}


def autosave(root: Path, event: str, data: dict) -> list[str]:
    """Save the transcript, the WIP snapshot and the history summary of one session (R11).

    Args:
        root: Project root.
        event: Hook event name.
        data: Hook JSON (`transcript_path`, `session_id`); {} when run by hand.

    Returns:
        Lines describing what was written.
    """
    import transcripts as conversations  # noqa: E402
    import project_config  # noqa: E402

    agent = "claude-code" if data.get("transcript_path") else project_config.resolve_agent_identity("", "", root=root)[0]
    session = re.sub(r"[^A-Za-z0-9]", "", str(data.get("session_id", "")))[:8] or "manual"
    stamp = datetime.now().strftime("%Y-%m-%d")
    name = f"{stamp}-{re.sub(r'[^A-Za-z0-9_.-]', '-', agent)}-{session}"
    snap = snapshot(root, agent, session, event)
    path = wip_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    records_io.atomic_write(path, json.dumps(snap, ensure_ascii=False, indent=2) + "\n")
    source = Path(str(data["transcript_path"])).expanduser() if data.get("transcript_path") else None
    text, origin = conversations.read_transcript(source, agent)
    folder = root / ".agents" / "conversations"
    folder.mkdir(parents=True, exist_ok=True)
    summary = summary_markdown(snap, f"自動保存（{event}）")
    records_io.atomic_write(folder / f"{name}-transcript.md",
                            f"# Transcript — `{agent}`\n\n- **來源**：{origin}\n- **事件**：{event}\n\n---\n\n" + conversations.redact(text or "（沒有取得對話內容）") + "\n")
    records_io.atomic_write(folder / f"{name}-summary.md", conversations.redact(summary))
    conversations.secure_folder(folder)  # folder 700, files 600
    history = write_history(root, name, agent, summary, event)
    logger.info("autosave event=%s session=%s", event, session)
    return [f"💾 已保存 {name}（逐字稿、WIP 快照" + ("、docs/history 摘要" if history else "") + "）"]


def data_dir(root: Path) -> Path:
    """Resolve DATA_DIR the way framework scripts do, with the documented default as fallback.

    Args:
        root: Project root.

    Returns:
        The absolute data folder.
    """
    import fw_log  # noqa: E402  (the framework's one DATA_DIR reader)

    found = fw_log.data_dir(root)
    return found if found else (root.parent.parent / "projects-data" / root.name).resolve()


def bundle(root: Path, passphrase: str | None) -> Path:
    """Copy everything a successor needs into `DATA_DIR/handover/<project>-<date>/` (R14).

    Args:
        root: Project root.
        passphrase: Encrypt the transcripts with openssl when given (read from stdin by the caller).

    Returns:
        The handover folder.

    Raises:
        RuntimeError: When encryption was asked for and openssl failed.
    """
    target = data_dir(root) / "handover" / f"{root.name}-{datetime.now().strftime('%Y-%m-%d')}"
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    copies = {"history": root / "docs" / "history", "handoff": root / ".agents" / "handoff"}
    for name, src in copies.items():
        if src.is_dir():
            shutil.copytree(src, target / name, ignore=shutil.ignore_patterns("wip.json"))
    for rel in ("docs/adr/DECISIONS.md", "docs/known-issues/KNOWN_ISSUES.md", "docs/specs/SPECS.md", "CHANGELOG.md", "docs/ROADMAP.md"):
        if (root / rel).is_file():
            (target / "indexes").mkdir(exist_ok=True)
            shutil.copy2(root / rel, target / "indexes" / Path(rel).name)
    conv = root / ".agents" / "conversations"
    transcripts = sorted(conv.glob("*.md")) if conv.is_dir() else []
    if transcripts and passphrase:
        archive = shutil.make_archive(str(target / "transcripts"), "gztar", conv)
        res = subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-salt", "-in", archive, "-out", archive + ".enc", "-pass", "stdin"],
                             input=passphrase + "\n", capture_output=True, text=True, check=False)
        Path(archive).unlink(missing_ok=True)
        if res.returncode != 0:
            raise RuntimeError(f"openssl 加密失敗：{res.stderr.strip()[:200]}")
    elif transcripts:
        shutil.copytree(conv, target / "transcripts")
    (target / "README.md").write_text(
        f"# {root.name} 交接包（{datetime.now().strftime('%Y-%m-%d')}）\n\n"
        "1. 先讀 `history/INDEX.md`：每場對話的目標、做了什麼、下一步。\n"
        "2. `handoff/LATEST.md`（＋`ARCHIVE.md`）：任務與交接時間軸。\n"
        "3. `indexes/`：決策（ADR）、已知問題、規格、ROADMAP、版本紀錄。\n"
        "4. `transcripts/`（或加密的 `transcripts.tar.gz.enc`）：完整逐字稿（已遮蔽秘密），需要細節時再查。\n"
        "   解密：`openssl enc -d -aes-256-cbc -pbkdf2 -in transcripts.tar.gz.enc -out transcripts.tar.gz`\n",
        encoding="utf-8")
    logger.info("handover bundle written to %s", target)
    return target
