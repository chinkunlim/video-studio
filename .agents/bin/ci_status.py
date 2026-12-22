#!/usr/bin/env python3
"""`agentctl ci` — show (or wait for) the GitHub Actions result of the current commit (SPEC-003 R3.4, F3).

Purpose:
    After a push the job is not done until CI is green. This reads the workflow runs for HEAD
    with the GitHub CLI (`gh run list --commit <sha>`), prints each run, and with `--wait` keeps
    checking every `--interval` seconds until all runs finish or `--timeout` passes. Read-only:
    it never re-runs, cancels or changes anything on GitHub.

Usage:
    python3 scripts/agentctl.py ci                 # current state
    python3 scripts/agentctl.py ci --wait          # wait for the result (default 15 minutes)
    python3 scripts/agentctl.py ci --json
"""
from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))
import netcheck  # noqa: E402  (SPEC-010 R15)

logger = logging.getLogger(__name__)
FIELDS = "databaseId,name,status,conclusion,url,headSha"


UNKNOWN = 4  # the status could not be read: not a failure (ISSUE-025)


def head_sha(root: Path) -> str:
    """Commit id of HEAD.

    Args:
        root: Project root.

    Returns:
        Full SHA ("" outside a git repo).
    """
    res = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=False)
    return res.stdout.strip()


def fetch_runs(root: Path, sha: str) -> list[dict] | None:
    """Workflow runs for one commit.

    Args:
        root: Project root.
        sha: Commit id.

    Returns:
        Run dicts, or None when `gh` failed (not logged in, no remote, ...).
    """
    res = subprocess.run(["gh", "run", "list", "--commit", sha, "--json", FIELDS], cwd=root,
                         capture_output=True, text=True, check=False)
    if res.returncode != 0:  # network trouble is retried by wait_for (ISSUE-025); other errors too, until the deadline
        kind = "network" if netcheck.is_network_error(res.stderr) else "gh"
        logger.warning("gh run list failed (%s): %s", kind, res.stderr.strip()[-200:])
        return None
    return json.loads(res.stdout or "[]")


def verdict(runs: list[dict]) -> str:
    """Overall state of a commit's runs.

    Args:
        runs: Output of `fetch_runs()`.

    Returns:
        `none`, `pending`, `success` or `failure`.
    """
    if not runs:
        return "none"
    if any(r.get("status") != "completed" for r in runs):
        return "pending"
    return "success" if all(r.get("conclusion") in ("success", "skipped", "neutral") for r in runs) else "failure"


def print_runs(runs: list[dict], state: str) -> None:
    """Print one line per run and the overall state.

    Args:
        runs: Workflow runs.
        state: Output of `verdict()`.
    """
    icons = {"success": "✅", "failure": "❌", "skipped": "⏭️"}
    for r in runs:
        mark = icons.get(r.get("conclusion") or "", "⏳")
        print(f"  {mark} {r.get('name')}：{r.get('conclusion') or r.get('status')}  {r.get('url')}")
    print({"success": "✅ CI 通過", "failure": "❌ CI 失敗：打開上面的網址看失敗的 job", "pending": "⏳ CI 還在跑",
           "none": "ℹ️ 這個 commit 還沒有 CI 紀錄（推送了嗎？）"}[state])


def wait_for(root: Path, sha: str, timeout: int, interval: int) -> tuple[list[dict] | None, str]:
    """Poll until every run of `sha` completes or the time is up.

    Args:
        root: Project root.
        sha: Commit id.
        timeout: Seconds to wait at most.
        interval: Seconds between checks.

    Returns:
        `(runs, state)` from the last successful check; `(None, "error")` when no check succeeded.
    """
    deadline = time.monotonic() + timeout
    last: list[dict] | None = None
    while True:
        runs = fetch_runs(root, sha)
        if runs is not None:
            last = runs
        state = verdict(runs) if runs is not None else "error"
        if state in ("success", "failure"):
            return runs, state
        if time.monotonic() >= deadline:  # a failed read (network, TLS) is retried until the deadline (ISSUE-025)
            return last, verdict(last) if last is not None else "error"
        time.sleep(interval)


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        0 when CI passed, 1 when it failed, 3 while still pending, 4 when the status could not be read.
    """
    parser = argparse.ArgumentParser(description="查看或等待目前 commit 的 GitHub Actions 結果（只讀）")
    parser.add_argument("--wait", action="store_true", help="等到所有 run 結束")
    parser.add_argument("--timeout", type=int, default=900, help="最多等幾秒（預設 900）")
    parser.add_argument("--interval", type=int, default=20, help="每隔幾秒查一次（預設 20）")
    parser.add_argument("--json", action="store_true", help="輸出 JSON")
    args = parser.parse_args(argv)
    if not shutil.which("gh"):
        print("❌ 需要 GitHub CLI：brew install gh，再 gh auth login")
        return 1
    sha = head_sha(ROOT)
    runs, state = wait_for(ROOT, sha, args.timeout, args.interval) if args.wait else (fetch_runs(ROOT, sha), "")
    if runs is None:
        print("⚠️ 讀不到 CI 狀態（網路逾時、gh 沒有登入或沒有 GitHub remote）：這不代表 CI 失敗，稍後再執行 `agentctl ci --wait`")
        return UNKNOWN
    state = state or verdict(runs)
    if args.json:
        print(json.dumps({"sha": sha, "state": state, "runs": runs}, ensure_ascii=False, indent=2))
    else:
        print(f"🔁 CI（{sha[:8]}）")
        print_runs(runs, state)
    return {"success": 0, "failure": 1, "pending": 3}.get(state, UNKNOWN)  # no runs at all is not a failure either


if __name__ == "__main__":
    sys.exit(main())
