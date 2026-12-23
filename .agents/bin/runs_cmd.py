#!/usr/bin/env python3
"""`agentctl runs`: progress and stuck jobs from `DATA_DIR/runs/runs.db` (SPEC-005 R2.2).

Purpose:
    Long jobs record their step, progress and heartbeat with the project's `run_status` module.
    This command lists recent runs, marks those with no heartbeat for too long as "possibly stuck",
    and shows one run's progress with the last log lines that carry its run id. It reads only the
    agreed columns; a database with a schema version it does not know gives a hint, not an error.

Usage:
    python3 scripts/agentctl.py runs                  # recent runs
    python3 scripts/agentctl.py runs <run_id> --tail 50
    python3 scripts/agentctl.py runs --json
"""
from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
import sqlite3
import sys
import time
from typing import Any
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))  # framework library (messages)
from messages import t  # noqa: E402

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(Path(__file__).resolve().parent))

logger = logging.getLogger(__name__)
KNOWN_SCHEMAS = {"1"}
COLUMNS = ("run_id", "name", "status", "phase", "progress", "total", "message", "started_at", "heartbeat_at",
           "ended_at", "expected_seconds", "interval_seconds")


def data_dir() -> Path | None:
    """The project's DATA_DIR, read the way the project reads it.

    Returns:
        The folder, or None when not configured.
    """
    import doctor  # noqa: E402  (same folder; env_value reads environment, .env, then .env.example)

    value = doctor.env_value("DATA_DIR")
    if not value:
        return None
    path = Path(value).expanduser()
    return path if path.is_absolute() else (ROOT / path).resolve()  # relative to the project, not the shell's folder


def load(db: Path) -> tuple[int, str]:
    """Check that the database exists and has a schema this command understands.

    Args:
        db: `DATA_DIR/runs/runs.db`.

    Returns:
        `(exit code, message)`; message is "" when the database can be read.
    """
    if not db.is_file():
        return 0, f"還沒有任何執行紀錄（{db} 不存在）。長工作用專案的 adapters/storage/run_status.py 記錄進度。"
    with sqlite3.connect(db) as conn:
        row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    version = row[0] if row else "?"
    if version not in KNOWN_SCHEMAS:
        return 0, (f"這個資料庫是 schema_version {version}，agentctl runs 只認得 {', '.join(sorted(KNOWN_SCHEMAS))}："
                   "改用專案自己的查詢指令，或執行 agentctl update 取得新版框架。")
    return 0, ""


def fetch(db: Path, run_id: str = "", limit: int = 20, now: float | None = None) -> list[dict[str, Any]]:
    """Read runs with the agreed columns and work out the stuck flag.

    Args:
        db: `DATA_DIR/runs/runs.db`.
        run_id: One run, or "" for the most recent ones.
        limit: How many recent runs.
        now: Current time (default: the real clock).

    Returns:
        Run dicts with `stuck`.
    """
    current = time.time() if now is None else now
    query = f"SELECT {', '.join(COLUMNS)} FROM runs " + ("WHERE run_id = ?" if run_id else "ORDER BY started_at DESC LIMIT ?")
    with sqlite3.connect(db) as conn:
        rows = conn.execute(query, (run_id or limit,)).fetchall()
    result = []
    for values in rows:
        row = dict(zip(COLUMNS, values, strict=True))
        limit_s = max(3 * float(row["interval_seconds"]), 2 * float(row["expected_seconds"] or 0))
        row["stuck"] = row["status"] == "running" and current - float(row["heartbeat_at"]) > limit_s
        result.append(row)
    return result


def log_tail(logs: Path, run_id: str, count: int) -> list[str]:
    """The last log lines that carry a run id.

    Args:
        logs: `DATA_DIR/logs`.
        run_id: The run's id.
        count: How many lines.

    Returns:
        Lines, oldest first.
    """
    found: list[str] = []
    for path in sorted(logs.glob("*.log")) if logs.is_dir() else []:
        found += [ln for ln in path.read_text(encoding="utf-8", errors="replace").splitlines() if run_id in ln]
    return found[-count:] if count else []


def _line(row: dict[str, Any]) -> str:
    """One run as a line for people.

    Args:
        row: Run dict.

    Returns:
        Text.
    """
    state = "⚠️ 可能卡住" if row["stuck"] else {"running": "⏳ 執行中", "done": "✅ 完成", "failed": "❌ 失敗"}.get(row["status"], row["status"])
    progress = f"{row['progress']}/{row['total']}" if row["total"] else str(row["progress"] or "")
    return f"{state} {row['run_id']} {row['name']} {row['phase']} {progress} {row['message']}".rstrip()


def render(rows: list[dict[str, Any]], logs: Path, tail: int = 5) -> str:
    """Recent runs for people; stuck runs also show their last log lines.

    Args:
        rows: Run dicts.
        logs: `DATA_DIR/logs`.
        tail: Log lines per stuck run.

    Returns:
        Text.
    """
    out = []
    for row in rows:
        out.append(_line(row))
        if row["stuck"]:
            out += [f"    {ln}" for ln in log_tail(logs, row["run_id"], tail)]
    return "\n".join(out) or "沒有執行紀錄"


def render_json(row: dict[str, Any] | None, logs: Path, tail: int = 5) -> str:
    """One run as JSON with its last log lines.

    Args:
        row: Run dict, or None.
        logs: `DATA_DIR/logs`.
        tail: Log lines to include.

    Returns:
        JSON text.
    """
    if row is None:
        return json.dumps({"error": "找不到這個 run_id"}, ensure_ascii=False)
    return json.dumps({**row, "log": log_tail(logs, row["run_id"], tail)}, ensure_ascii=False)


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        0 (1 when DATA_DIR is not configured or the run id is unknown).
    """
    parser = argparse.ArgumentParser(description="查看長工作的進度與卡住的執行")
    parser.add_argument("run_id", nargs="?", default="", help="只看這一次執行")
    parser.add_argument("--tail", type=int, default=20, help="顯示幾行 log（預設 20）")
    parser.add_argument("--json", action="store_true", help="輸出 JSON")
    args = parser.parse_args(argv)
    base = data_dir()
    if base is None:
        print(t('runs.no_data_dir', ROOT))
        return 1
    db, logs = base / "runs" / "runs.db", base / "logs"
    code, message = load(db)
    if message:
        print(message)
        return code
    rows = fetch(db, args.run_id)
    if args.run_id:
        print(render_json(rows[0] if rows else None, logs, args.tail) if args.json or not rows else
              _line(rows[0]) + "\n" + "\n".join(log_tail(logs, args.run_id, args.tail)))
        return 0 if rows else 1
    print(json.dumps(rows, ensure_ascii=False) if args.json else render(rows, logs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
