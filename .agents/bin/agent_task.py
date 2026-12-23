#!/usr/bin/env python3
"""Task cards and the handoff board for agents that take turns on one project.

Purpose:
    Only one AI agent edits the project at a time. Task cards record what is being
    worked on, what is finished, what is left, and who should continue, so the next
    agent (or the next session) can pick up exactly where the last one stopped.

Commands:
    create     Register a task card `.agents/tasks/TASK-NNN-<slug>.json` (`--checklist` also creates `TASK-NNN-checklist.md`).
    claim      Take over an `open` or `handed_off` task (refuses tasks another agent
               is still working on unless `--force`).
    handoff    Pause a task and record done items, remaining TODOs and blockers.
    done       Mark a task finished with a summary.
    scope      Set or change a card's work scope (feature / module / system), with `--reason`.
    list       Print every task card.
    checklist  Create `.agents/tasks/TASK-NNN-checklist.md` for cross-session live verification.

Every command refreshes `.agents/handoff/LATEST.md`: a live board at the top plus a
timeline of the last 20 events (older events move to `.agents/handoff/ARCHIVE.md`).

Usage:
    python3 scripts/agentctl.py task create "Add login API" --paths src/app/services --agent claude-code --scope module
    python3 scripts/agentctl.py task scope TASK-001 feature --reason "only the date formatter changes"
    python3 scripts/agentctl.py task handoff TASK-001 --done-items "..." --todo-items "..." --to cursor
    python3 scripts/agentctl.py task claim TASK-001 --agent cursor
    python3 scripts/agentctl.py task done TASK-001 --summary "..."
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
logger = logging.getLogger(__name__)
sys.path.insert(0, str(FW / "lib"))

import records_io  # noqa: E402  (atomic writes + records lock, SPEC-011)
import work_scope  # noqa: E402
from messages import t  # noqa: E402
from project_config import load_config, md_cell, resolve_agent_identity  # noqa: E402

LIVE_START = "<!-- LIVE_STATE_START -->"
LIVE_END = "<!-- LIVE_STATE_END -->"
TIMELINE_HEADER = "## 📜 交接與活動時間軸 (Handoff & Activity Timeline)"
MAX_TIMELINE_ENTRIES = 3  # older entries go to ARCHIVE.md so the board stays short (SPEC-003 R8.11)
ACTIVE_STATUSES = ("in_progress", "handed_off", "open", "waiting_user", "deferred")
STATUS_BADGES = {
    "in_progress": "🟢 `in_progress`",
    "handed_off": "🟠 `handed_off` (待接手)",
    "open": "⚪ `open`",
    "waiting_user": "🔵 `waiting_user` (等使用者驗收)",
    "deferred": "⏸ `deferred` (使用者決定暫停)",
}
PARK_STATUSES = {"defer": "deferred", "wait-user": "waiting_user"}
BOARD_INTRO = (
    "> **AI Agent 開工必讀**：進入對話時請先閱讀下方「即時狀態看板」，確認上一位 Agent 的完成進度、"
    "待接手任務 (`handed_off`) 與注意事項；詳細過程請看本機的 `.agents/conversations/`。"
)


def _now_iso() -> str:
    """Return the current UTC time formatted for logs.

    Returns:
        Timestamp such as `2026-10-19 08:30 UTC`.
    """
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _slugify(title: str) -> str:
    """Turn a task title into a short ASCII slug for the file name.

    Args:
        title: Free-text task title (any language).

    Returns:
        Lower-case slug of at most 32 characters (`task` when nothing ASCII remains).
    """
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", title.lower()).strip("-")
    return slug[:32] or "task"


def tasks_dir(root: Path = ROOT) -> Path:
    """Return the directory that stores task cards.

    Args:
        root: Project root directory.

    Returns:
        Path to `.agents/tasks`.
    """
    return root / ".agents" / "tasks"


def load_all_tasks(root: Path = ROOT) -> list[dict]:
    """Load every readable task card, sorted by file name.

    Args:
        root: Project root directory.

    Returns:
        List of task dictionaries (corrupt files are skipped).
    """
    folder = tasks_dir(root)
    if not folder.exists():
        return []
    tasks: list[dict] = []
    for f in sorted(folder.glob("TASK-*.json")):
        try:
            tasks.append(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return tasks


def find_task_file(task_id: str, root: Path = ROOT) -> Path | None:
    """Locate the JSON file of a task card.

    Args:
        task_id: Task ID such as `TASK-001` (case-insensitive).
        root: Project root directory.

    Returns:
        The task card path, or None when it does not exist.
    """
    folder = tasks_dir(root)
    if not folder.exists():
        return None
    wanted = task_id.upper()
    for f in sorted(folder.glob("TASK-*.json")):
        if f.name.upper() == f"{wanted}.JSON" or f.name.upper().startswith(f"{wanted}-"):
            return f
    return None


def next_task_id(root: Path = ROOT) -> str:
    """Compute the next free task ID (highest existing number + 1).

    Args:
        root: Project root directory.

    Returns:
        A new ID such as `TASK-004`.
    """
    numbers = [0]
    for f in tasks_dir(root).glob("TASK-*.json"):
        match = re.match(r"TASK-(\d+)", f.name)
        if match:
            numbers.append(int(match.group(1)))
    return f"TASK-{max(numbers) + 1:03d}"


def save_task(path: Path, task: dict) -> None:
    """Write a task card to disk as pretty-printed UTF-8 JSON.

    Args:
        path: Destination file.
        task: Task data.
    """
    records_io.atomic_write(path, json.dumps(task, ensure_ascii=False, indent=2) + "\n")  # never half a card (SPEC-011 R7)


CHECKLIST_TEMPLATE = """# {task_id} 實機驗收清單 — {title}

- **狀態**：`{status}`
- **負責 Agent**：`{agent}`
- **建立日期**：`{created_at}`

## 1. 真機／實機驗證步驟

1. [ ] TODO: 步驟一（環境／服務啟動指令與操作路徑）
2. [ ] TODO: 步驟二（實際輸入資料與使用者操作動作）
3. [ ] TODO: 步驟三（預期畫面、檔案輸出或狀態變化）

## 2. 預期 Log 關鍵字與檢核指標

- `DATA_DIR/logs/app.log` 預期出現：`TODO`
- `DATA_DIR/logs/errors.log` 預期無 `ERROR` / `CRITICAL` 紀錄

## 3. 實證回報格式

交接或回報時須將發現分為三欄並附上客觀證據（Snapshot Diff / 執行 Log / 截圖）：
- **已證實 (Verified)**：有實機 log 或比對輸出作證
- **推測 (Inferred)**：尚未實測的推論（嚴禁寫成已修復）
- **錯誤 (Failed)**：失敗現象與完整錯誤訊息

## 4. 不可修改之使用者決定 (Non-Negotiable Decisions)

- TODO: 記錄使用者在本任務拍板定案、下一位 Agent 禁止推翻的條件

## 5. 跨會話逐項核對表

| 項目 | 驗證方式 | 實證證據 | 狀態 |
|---|---|---|---|
| 核心功能實測 | TODO | 待附 log / 截圖 | ⬜ 待驗證 |
"""


def write_task_checklist(task: dict, root: Path = ROOT, force: bool = False) -> Path:
    """Create `.agents/tasks/TASK-NNN-checklist.md` for cross-session live verification.

    Args:
        task: Task metadata dictionary (`id`, `title`, `status`, `agent`, `created_at`).
        root: Project root directory.
        force: Overwrite an existing checklist file when True.

    Returns:
        Path to the checklist Markdown file.
    """
    task_id = str(task.get("id", "TASK-000"))
    dest = tasks_dir(root) / f"{task_id}-checklist.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not force:
        return dest
    content = CHECKLIST_TEMPLATE.format(
        task_id=task_id,
        title=task.get("title", ""),
        status=task.get("status", "open"),
        agent=task.get("agent") or "-",
        created_at=task.get("created_at") or _now_iso(),
    )
    dest.write_text(content, encoding="utf-8")
    return dest


def _task_row(task: dict) -> str:
    """Render one task card as a Markdown table row for the live board.

    Args:
        task: Task data.

    Returns:
        A single `| ... |` row with every cell escaped.
    """
    status = task.get("status", "open")
    next_agent = (task.get("handed_off_to") or "any") if status == "handed_off" else "-"
    todo_parts = []
    if task.get("todo_items"):
        todo_parts.append(f"**TODO**: {md_cell(task['todo_items'])}")
    if task.get("blockers"):
        todo_parts.append(f"⚠️ **卡點**: {md_cell(task['blockers'])}")
    cells = [
        f"**{task['id']}**<br/>{md_cell(task.get('title', ''))}",
        STATUS_BADGES.get(status, md_cell(status)),
        f"`{md_cell(task.get('agent') or '-')}`",
        f"`{md_cell(next_agent)}`",
        ", ".join(f"`{md_cell(p)}`" for p in task.get("paths", [])) or "-",
        md_cell(task.get("done_items") or task.get("summary") or "-"),
        "<br/>".join(todo_parts) or "-",
    ]
    return "| " + " | ".join(cells) + " |"


def render_live_dashboard(root: Path = ROOT, last_actor: str = "") -> str:
    """Build the live board section at the top of `LATEST.md`.

    Args:
        root: Project root directory.
        last_actor: Agent that triggered this update (kept for callers; no longer written, SPEC-008 R6).

    Returns:
        Markdown wrapped in the LIVE_STATE markers: only the task table, which changes on task
        commands, not on every commit.
    """
    active = [t for t in load_all_tasks(root) if t.get("status") in ACTIVE_STATUSES]
    lines = [
        LIVE_START,
        "## 📊 即時狀態看板 (Live Snapshot)",
        "",
        "> 分支與最新 commit 不寫在這裡（每次 commit 都會變，平行工作會衝突；SPEC-008 R6），請執行 `agentctl status`。",
        "",
        "### 🎯 進行中 / 待接手任務 (Active & Handed-Off Tasks)",
        "",
    ]
    if not active:
        lines.append('> 目前無進行中或待接手任務。可執行 `python3 scripts/agentctl.py task create "任務名稱" --agent <name>` 建立任務。')
    else:
        lines.append("| 任務 | 狀態 | 目前/上一位 Agent | 建議接手 | 相關範圍 | 已完成 | 待辦與卡點 |")
        lines.append("|---|---|---|---|---|---|---|")
        lines.extend(_task_row(t) for t in active)
    lines.extend(["", LIVE_END])
    return "\n".join(lines)


def _read_timeline(handoff_file: Path) -> list[str]:
    """Read the existing timeline entries from `LATEST.md`.

    Args:
        handoff_file: Path to `LATEST.md`.

    Returns:
        Timeline entries, newest first.
    """
    if not handoff_file.exists():
        return []
    raw = handoff_file.read_text(encoding="utf-8")
    if TIMELINE_HEADER not in raw:
        return []
    after = raw.split(TIMELINE_HEADER, 1)[1].strip()
    return [e.strip() for e in re.split(r"(?=^### \[)", after, flags=re.M) if e.strip()]


def _archive_overflow(entries: list[str], archive_file: Path) -> list[str]:
    """Move timeline entries beyond the limit into `ARCHIVE.md`.

    Args:
        entries: All timeline entries, newest first.
        archive_file: Path to `ARCHIVE.md`.

    Returns:
        The entries that stay in `LATEST.md`.
    """
    if len(entries) <= MAX_TIMELINE_ENTRIES:
        return entries
    overflow = entries[MAX_TIMELINE_ENTRIES:]
    previous = archive_file.read_text(encoding="utf-8") if archive_file.exists() else "# 歷史交接歸檔 (Handoff Archive)\n\n"
    records_io.atomic_write(archive_file, previous.rstrip() + "\n\n" + "\n\n".join(overflow) + "\n")
    return entries[:MAX_TIMELINE_ENTRIES]


def update_handoff_file(event_title: str, agent: str, bullets: list[str], root: Path = ROOT) -> None:
    """Refresh the live board and prepend one timeline entry to `LATEST.md`.

    Args:
        event_title: Short title of the event, e.g. `完成任務 TASK-001`.
        agent: Agent that performed the event.
        bullets: Markdown bullet lines (without the leading `- `).
        root: Project root directory.
    """
    with records_io.records_lock(root):  # read-modify-write of the shared board (SPEC-011 R7)
        handoff_file = root / ".agents" / "handoff" / "LATEST.md"
        handoff_file.parent.mkdir(parents=True, exist_ok=True)
        new_entry = "\n".join([f"### [{_now_iso()}] {event_title} (by `{agent}`)", *[f"- {b}" for b in bullets]])
        entries = _archive_overflow([new_entry, *_read_timeline(handoff_file)], handoff_file.with_name("ARCHIVE.md"))
        doc = (
            "# 🤝 Agent 狀態看板與交接紀錄 (`LATEST.md`)\n\n"
            f"{BOARD_INTRO}\n\n"
            f"{render_live_dashboard(root, last_actor=agent)}\n\n"
            f"{TIMELINE_HEADER}\n\n" + "\n\n".join(entries) + "\n"
        )
        records_io.atomic_write(handoff_file, doc)


def refresh_board(agent: str, root: Path = ROOT) -> bool:
    """Re-render only the live board at the top of `LATEST.md`; the timeline is kept as it is.

    `agentctl commit` calls this so every commit carries a current board (SPEC-003 R1.9), without
    adding a timeline entry per commit.

    Args:
        agent: Agent making the commit.
        root: Project root directory.

    Returns:
        True when the file changed.
    """
    with records_io.records_lock(root):  # read-modify-write of the shared board (SPEC-011 R7)
        handoff_file = root / ".agents" / "handoff" / "LATEST.md"
        if not handoff_file.exists():
            return False
        old = handoff_file.read_text(encoding="utf-8")
        doc = (
            "# 🤝 Agent 狀態看板與交接紀錄 (`LATEST.md`)\n\n"
            f"{BOARD_INTRO}\n\n"
            f"{render_live_dashboard(root, last_actor=agent)}\n\n"
            f"{TIMELINE_HEADER}\n\n" + "\n\n".join(_read_timeline(handoff_file)) + "\n"
        )
        if doc == old:
            return False
        records_io.atomic_write(handoff_file, doc)
        logger.info("handoff board refreshed agent=%s", agent)
        return True


def _load_task_or_fail(task_id: str) -> tuple[Path, dict] | None:
    """Load a task card, printing an error when it is missing.

    Args:
        task_id: Task ID such as `TASK-001`.

    Returns:
        Tuple of file path and task data, or None when not found.
    """
    path = find_task_file(task_id)
    if not path:
        print(t("task.not_found", ROOT, task=task_id), file=sys.stderr)
        return None
    return path, json.loads(path.read_text(encoding="utf-8"))


def _record(task: dict, action: str, **details: str) -> None:
    """Append one history event to a task card and bump `updated_at`.

    Args:
        task: Task data (mutated in place).
        action: Event name such as `claimed` or `handed_off`.
        **details: Extra string fields stored with the event.
    """
    now = _now_iso()
    task["updated_at"] = now
    task.setdefault("history", []).append({"timestamp": now, "action": action, **details})


def cmd_create(title: str, paths: list[str], agent: str, checklist: bool = False, scope: tuple[str, str] = ("", "")) -> int:
    """Create a task card, optionally claiming it immediately or generating a verification checklist.

    Args:
        title: Task title.
        paths: Files or folders the task is about (informational, helps the next agent).
        agent: Agent to assign right away; empty leaves the task `open`.
        checklist: Also generate `.agents/tasks/TASK-NNN-checklist.md` when True.
        scope: `(work scope, reason)`; the scope may be "" until decided (SPEC-003 R0.7).

    Returns:
        Process exit code (0 on success).
    """
    resolved = resolve_agent_identity(agent, root=ROOT)[0] if agent else ""
    with records_io.records_lock(ROOT):  # number and card are taken together: no two agents get one id (R8)
        task_id = next_task_id()
        task = {
            "id": task_id,
            "title": title,
            "status": "in_progress" if resolved else "open",
            "agent": resolved,
            "handed_off_from": "",
            "handed_off_to": "",
            "paths": paths,
            "done_items": "",
            "todo_items": "",
            "blockers": "",
            "created_at": _now_iso(),
            **work_scope.card_fields(ROOT, load_config(ROOT), *scope),
        }
        _record(task, "created_and_claimed" if resolved else "created", agent=resolved or "system")
        path = tasks_dir() / f"{task_id}-{_slugify(title)}.json"
        save_task(path, task)
    if checklist:
        chk = write_task_checklist(task, root=ROOT)
        print(t("task.device_checklist", ROOT, path=chk.relative_to(ROOT)))
    update_handoff_file(
        f"建立任務 `{task_id}`: {md_cell(title)}",
        resolved or "system",
        [f"**狀態**: `{task['status']}`", f"**相關範圍**: `{md_cell(', '.join(paths) or '-')}`"],
    )
    print(t("task.created", ROOT, task=task_id, path=path.relative_to(ROOT), scope=t("task.scope_suffix", ROOT, scope=scope[0]) if scope[0] else ""))
    import path_rules  # noqa: E402  (same .agents/lib already on sys.path)

    print(path_rules.JUDGMENT_REMINDER)
    _scope_hints(scope[0], task["scale_at_create"])
    return 0


QUICK_STEPS = """
⚡ 最短流程（feature 級：不需 SPEC 與計畫；改到 API、資料結構、MCP 或兩個以上模組就改用 task scope 升級）
  1. RED：先寫一個會失敗的測試，執行並親眼看到它失敗
  2. GREEN：寫讓測試通過的最少程式
  3. 確認：python3 scripts/agentctl.py test --changed（有錯就修，警告當次處理）
  4. 收尾：python3 scripts/agentctl.py commit -m "<英文訊息>"（是 bug 先寫 issue new；完成後 task done <上面的任務編號>）
"""


def cmd_quick(title: str, paths: list[str], agent: str) -> int:
    """Create and claim a feature-scope card and print the short TDD flow (ROADMAP R-11).

    Args:
        title: Task title.
        paths: Files or folders the task is about.
        agent: Agent to assign; empty leaves the card `open`.

    Returns:
        Process exit code (0 on success).
    """
    code = cmd_create(title, paths, agent, scope=("feature", "agentctl quick：小改動的最短流程"))
    if code == 0:
        print(QUICK_STEPS)
    return code


def _scope_hints(scope: str, project_scale: str) -> None:
    """Print work-scope advice, with the `scale set` dry-run when the scope exceeds the project (S27).

    Args:
        scope: The card's work scope ("" when not decided).
        project_scale: The project's scale.
    """
    advice = work_scope.scope_advice(scope, project_scale)
    for line in advice:
        print(line)
    if scope and advice:
        subprocess.run([sys.executable, str(FW / "bin" / "scale_cmd.py"), "set", scope], cwd=ROOT, check=False)


def cmd_scope(task_id: str, scope: str, reason: str) -> int:
    """Set or change a card's work scope (SPEC-003 R0.7).

    Args:
        task_id: Task id such as `TASK-001`.
        scope: `feature`, `module` or `system`.
        reason: Why (needed to keep a scope lower than the changes suggest).

    Returns:
        Process exit code.
    """
    loaded = _load_task_or_fail(task_id)
    if not loaded:
        return 1
    path, task = loaded
    old = task.get("scope", "")
    task.update(scope=scope, scope_reason=reason)
    _record(task, "scope_changed", scope=f"{old or '-'} -> {scope}", reason=reason or "-")
    save_task(path, task)
    print(t("task.scope_changed", ROOT, task=task_id, old=old or t("task.scope_unset", ROOT), scope=scope, reason=t("task.reason_suffix", ROOT, reason=reason) if reason else ""))
    _scope_hints(scope, task.get("scale_at_create") or work_scope.sc.project_scale(load_config(ROOT)))
    return 0


def cmd_checklist(task_id: str, force: bool = False) -> int:
    """Create a cross-session verification checklist for an existing task card.

    Args:
        task_id: Task ID such as `TASK-001`.
        force: Overwrite an existing checklist file when True.

    Returns:
        Process exit code (0 on success, 1 when task is missing).
    """
    loaded = _load_task_or_fail(task_id)
    if not loaded:
        return 1
    _, task = loaded
    dest = write_task_checklist(task, root=ROOT, force=force)
    print(t("task.checklist", ROOT, path=dest.relative_to(ROOT)))
    return 0


def cmd_claim(task_id: str, agent: str, force: bool) -> int:
    """Take over an `open` or `handed_off` task.

    Args:
        task_id: Task ID such as `TASK-001`.
        agent: Agent taking over the task.
        force: Allow claiming a task that is `done` or `in_progress` by another agent.

    Returns:
        Process exit code (1 when the task is missing or not claimable).
    """
    loaded = _load_task_or_fail(task_id)
    if not loaded:
        return 1
    path, task = loaded
    status, owner = task.get("status"), task.get("agent") or ""
    blocked = status == "done" or (status == "in_progress" and owner and owner != agent)
    if blocked and not force:
        print(t("task.claim_blocked", ROOT, task=task["id"], status=status, owner=owner or "-"), file=sys.stderr)
        return 1
    previous = owner or task.get("handed_off_from") or ""
    task.update({"agent": agent, "status": "in_progress"})
    _record(task, "claimed", agent=agent, previous_agent=previous)
    save_task(path, task)
    bullets = [f"**相關範圍**: `{md_cell(', '.join(task.get('paths', [])) or '-')}`"]
    if previous:
        bullets.append(f"**接棒自**: `{previous}`")
    if task.get("todo_items"):
        bullets.append(f"**延續待辦事項**: {md_cell(task['todo_items'])}")
    update_handoff_file(f"認領任務 `{task['id']}` ({md_cell(task.get('title', ''))})", agent, bullets)
    print(t("task.claimed", ROOT, task=task["id"], agent=agent))
    return 0


def cmd_handoff(task_id: str, agent: str, to_agent: str, notes: dict[str, str]) -> int:
    """Pause an in-progress task so the next agent can continue it.

    Args:
        task_id: Task ID such as `TASK-001`.
        agent: Agent handing the task off (resolved automatically when empty).
        to_agent: Suggested next agent (`any` when unknown).
        notes: Dict with `done_items`, `todo_items` and `blockers` text.

    Returns:
        Process exit code (0 on success).
    """
    loaded = _load_task_or_fail(task_id)
    if not loaded:
        return 1
    path, task = loaded
    from_agent = agent or task.get("agent") or resolve_agent_identity(root=ROOT, task_id=task_id)[0]
    target = to_agent or "any"
    task.update({"status": "handed_off", "handed_off_from": from_agent, "handed_off_to": target, **notes})
    _record(task, "handed_off", from_agent=from_agent, to_agent=target, **notes)
    save_task(path, task)
    bullets = [
        f"**交接狀態**: 🟠 `handed_off` (`{from_agent}` ➔ `{target}`)",
        f"**已完成進度 (Done)**: {md_cell(notes['done_items'] or '(未填寫)')}",
        f"**待接手事項 (TODO)**: {md_cell(notes['todo_items'] or '(未填寫)')}",
    ]
    if notes["blockers"]:
        bullets.append(f"**已知卡點 / 風險 (Blockers)**: {md_cell(notes['blockers'])}")
    update_handoff_file(f"任務交接 `{task['id']}` — {md_cell(task.get('title', ''))}", from_agent, bullets)
    print(t("task.handed_off", ROOT, task=task["id"], source=from_agent, target=target))
    return 0


def cmd_done(task_id: str, summary: str, agent: str = "") -> int:
    """Mark a task finished.

    Args:
        task_id: Task ID such as `TASK-001`.
        summary: What was delivered (shown on the board and in the audit report).
        agent: Agent finishing the task (resolved automatically when empty).

    Returns:
        Process exit code (0 on success).
    """
    loaded = _load_task_or_fail(task_id)
    if not loaded:
        return 1
    path, task = loaded
    actor = agent or task.get("agent") or resolve_agent_identity(root=ROOT, task_id=task_id)[0]
    task.update({"status": "done", "agent": actor, "summary": summary, "todo_items": ""})
    task["done_items"] = summary or task.get("done_items", "")
    _record(task, "done", agent=actor, summary=summary)
    save_task(path, task)
    bullets = ["**狀態**: ✅ 已完成 (`done`)", f"**完成摘要**: {md_cell(summary or '(無)')}"]
    update_handoff_file(f"完成任務 `{task['id']}` — {md_cell(task.get('title', ''))}", actor, bullets)
    print(t("task.done", ROOT, task=task["id"], agent=actor))
    return 0


def cmd_park(task_id: str, status: str, reason: str, agent: str = "") -> int:
    """Park a task: paused by the user (`deferred`) or waiting for the user's own test (`waiting_user`).

    Deferred tasks never block a release; waiting_user tasks block minor and major releases (SPEC-003 R1.1).

    Args:
        task_id: Task ID such as `TASK-001`.
        status: `deferred` or `waiting_user`.
        reason: Why (shown on the board).
        agent: Agent recording the change (resolved automatically when empty).

    Returns:
        Process exit code (0 on success).
    """
    loaded = _load_task_or_fail(task_id)
    if not loaded:
        return 1
    path, task = loaded
    if not reason.strip():
        print(t("task.need_reason", ROOT), file=sys.stderr)
        return 1
    actor = agent or task.get("agent") or resolve_agent_identity(root=ROOT, task_id=task_id)[0]
    task.update({"status": status, "park_reason": reason, "blockers": reason})
    _record(task, status, agent=actor, summary=reason)
    save_task(path, task)
    bullets = [f"**狀態**: {STATUS_BADGES[status]}", f"**原因**: {md_cell(reason)}"]
    update_handoff_file(f"任務 `{task['id']}` 改為 `{status}` — {md_cell(task.get('title', ''))}", actor, bullets)
    print(f"✅ `{task['id']}` → `{status}`")
    return 0


def cmd_list() -> int:
    """Print every task card as a plain-text table.

    Returns:
        Process exit code (always 0).
    """
    tasks = load_all_tasks()
    if not tasks:
        print(t("task.none", ROOT))
        return 0
    print(f"{'ID':<10} {'STATUS':<13} {'AGENT':<15} {'NEXT':<12} TITLE")
    print("-" * 80)
    for card in tasks:
        next_agent = card.get("handed_off_to", "-") if card.get("status") == "handed_off" else "-"
        print(f"{card['id']:<10} {card.get('status', ''):<13} {card.get('agent') or '-':<15} {next_agent:<12} {card.get('title', '')}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Create the command-line parser.

    Returns:
        Configured `ArgumentParser` with one sub-command per task action.
    """
    parser = argparse.ArgumentParser(description="Agent 任務卡、交接 (handoff) 與狀態看板工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_create = sub.add_parser("create", help="建立新任務卡")
    p_create.add_argument("title_pos", nargs="?", default="", help="任務標題 (位置參數)")
    p_create.add_argument("--title", default="", help="任務標題")
    p_create.add_argument("--paths", nargs="+", default=[], help="此任務主要涉及的目錄或檔案（供下一位 Agent 參考）")
    p_create.add_argument("--agent", default="", help="立即指派給特定 Agent")
    p_create.add_argument("--checklist", action="store_true", help="同步建立 TASK-NNN-checklist.md 跨會話實機驗收清單")
    p_create.add_argument("--scope", choices=["feature", "module", "system"], default="", help="工作規模（R0.7）")
    p_create.add_argument("--scope-reason", default="", help="為什麼是這個工作規模")

    p_quick = sub.add_parser("quick", help="小改動的最短流程：建立並接手 feature 級任務卡，列出 TDD 四步（不需 SPEC 與計畫）")
    p_quick.add_argument("title", help="任務標題")
    p_quick.add_argument("--paths", nargs="+", default=[], help="此任務主要涉及的目錄或檔案")
    p_quick.add_argument("--agent", default="", help="立即指派給特定 Agent")

    p_scope = sub.add_parser("scope", help="設定或修改任務的工作規模")
    p_scope.add_argument("task_id", help="任務編號，如 TASK-001")
    p_scope.add_argument("level", choices=["feature", "module", "system"], help="工作規模")
    p_scope.add_argument("--reason", default="", help="理由（標得比改動低時必填）")

    p_checklist = sub.add_parser("checklist", help="為既有任務建立跨會話實機驗收清單 (TASK-NNN-checklist.md)")
    p_checklist.add_argument("task_id", help="任務編號，如 TASK-001")
    p_checklist.add_argument("--force", action="store_true", help="若清單已存在則覆寫重建")

    p_claim = sub.add_parser("claim", help="接手 open 或 handed_off 任務")
    p_claim.add_argument("task_id", help="任務編號，如 TASK-001")
    p_claim.add_argument("--agent", required=True, help="Agent 名稱，如 claude-code / cursor")
    p_claim.add_argument("--force", action="store_true", help="強制接手 done 或他人進行中的任務")

    p_handoff = sub.add_parser("handoff", help="暫停任務並交接給下一位 Agent")
    p_handoff.add_argument("task_id", help="任務編號，如 TASK-001")
    p_handoff.add_argument("--agent", default="", help="交出任務的 Agent 名稱")
    p_handoff.add_argument("--to", default="any", help="建議接手的 Agent 名稱 (預設 any)")
    p_handoff.add_argument("--done-items", default="", help="目前已完成的部分")
    p_handoff.add_argument("--todo-items", default="", help="尚未完成、需下一位 Agent 接手的部分")
    p_handoff.add_argument("--blockers", default="", help="卡點、風險或待確認事項")

    p_done = sub.add_parser("done", help="標記任務完成")
    p_done.add_argument("task_id", help="任務編號，如 TASK-001")
    p_done.add_argument("--agent", default="", help="完成任務的 Agent 名稱")
    p_done.add_argument("--summary", default="", help="完成摘要")

    for name, help_text in (("defer", "使用者決定暫停（不擋發版）"), ("wait-user", "等使用者實機驗收（擋 minor／major 發版）")):
        p_park = sub.add_parser(name, help=help_text)
        p_park.add_argument("task_id", help="任務編號，如 TASK-001")
        p_park.add_argument("--reason", required=True, help="原因")
        p_park.add_argument("--agent", default="", help="Agent 名稱")

    p_note = sub.add_parser("note", help="記錄一行進度或驗收結果到任務卡（done_items，含日期；SPEC-007 R2.1）")
    p_note.add_argument("task_id", help="任務編號，如 TASK-001")
    p_note.add_argument("text", help="要記錄的內容，例如「S7 瀏覽器驗收：CSP 違規 0」")

    sub.add_parser("list", help="列出所有任務卡")
    return parser


def cmd_note(task_id: str, text: str) -> int:
    """Append one dated line to a task card's `done_items`, so results survive a compacted conversation.

    Args:
        task_id: Task id such as `TASK-016`.
        text: What happened (result, decision, evidence).

    Returns:
        0 when written, 1 when the task does not exist.
    """
    path = find_task_file(task_id)
    if path is None:
        print(t("task.card_not_found", ROOT, task=task_id), file=sys.stderr)
        return 1
    task = json.loads(path.read_text(encoding="utf-8"))
    task["done_items"] = [*(task.get("done_items") or []), f"{date.today().isoformat()} {text}"]
    save_task(path, task)
    print(t("task.recorded", ROOT, task=task_id.upper()))
    return 0


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and run the requested task command.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """
    args = build_parser().parse_args(argv)
    if args.cmd == "create":
        return cmd_create(args.title or args.title_pos or "Untitled Task", args.paths, args.agent,
                          checklist=args.checklist, scope=(args.scope, args.scope_reason))
    if args.cmd == "quick":
        return cmd_quick(args.title, args.paths, args.agent)
    if args.cmd == "scope":
        return cmd_scope(args.task_id, args.level, args.reason)
    if args.cmd == "checklist":
        return cmd_checklist(args.task_id, force=args.force)
    if args.cmd == "claim":
        return cmd_claim(args.task_id, args.agent, args.force)
    if args.cmd == "handoff":
        notes = {"done_items": args.done_items, "todo_items": args.todo_items, "blockers": args.blockers}
        return cmd_handoff(args.task_id, args.agent, args.to, notes)
    if args.cmd == "done":
        return cmd_done(args.task_id, args.summary, args.agent)
    if args.cmd == "note":
        return cmd_note(args.task_id, args.text)
    if args.cmd in PARK_STATUSES:
        return cmd_park(args.task_id, PARK_STATUSES[args.cmd], args.reason, args.agent)
    return cmd_list()


if __name__ == "__main__":
    raise SystemExit(main())
