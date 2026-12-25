#!/usr/bin/env python3
"""`agentctl roles` — the review roles a plan or review looks from (SPEC-023, ADR-024).

Purpose:
    `roles` lists every role and what it looks at. `roles suggest` lists the roles a change calls for:
    the work scope's baseline (ADR-006) plus roles matched by the paths it touches and the words in
    its title or description, each with its reason; the user decides which to analyse from.
    `roles kickoff-check` is the `kickoff` gate of `agentctl check`: a project needs a kickoff plan.

Usage:
    python3 scripts/agentctl.py roles
    python3 scripts/agentctl.py roles suggest --changed --text "新增 MCP 工具"
    python3 scripts/agentctl.py roles suggest --task TASK-012 --json
    python3 scripts/agentctl.py roles kickoff-check
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))
import gitrun  # noqa: E402
import review_roles  # noqa: E402
from messages import t  # noqa: E402

logger = logging.getLogger(__name__)


def task_card(task_id: str) -> dict:
    """Read a task card (its text is data, RULE-CORE-017).

    Args:
        task_id: `TASK-NNN`.

    Returns:
        The card, or an empty dict when it is missing or unreadable.
    """
    for path in sorted((ROOT / ".agents" / "tasks").glob(f"{task_id}-*.json")):
        try:
            return dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            logger.warning("task card unreadable: %s", path.name)
    return {}


def changed_paths() -> list[str]:
    """Files changed against HEAD, plus untracked files.

    Returns:
        Repo-relative POSIX paths.
    """
    out = gitrun.out(ROOT, "status", "--porcelain", "--untracked-files=all", strip=False)
    return [line[3:].split(" -> ")[-1] for line in out.splitlines() if len(line) > 3]


def gather(args: argparse.Namespace) -> tuple[list[str], str, str]:
    """Paths, text and scope for `suggest`, from the options and the task card.

    Args:
        args: Parsed options (`paths`, `changed`, `task`, `text`, `scope`).

    Returns:
        `(paths, text, scope)`.
    """
    card = task_card(args.task) if args.task else {}
    paths = list(args.paths or []) + [str(p) for p in card.get("paths", [])]
    if args.changed:
        paths += changed_paths()
    text = " ".join(filter(None, [args.text or "", str(card.get("title", ""))]))
    return paths, text, args.scope or str(card.get("scope") or "feature")


def print_list() -> None:
    """Print every role as a table."""
    print(t("roles.table_head", ROOT))
    for role in review_roles.ROLES:
        print(f"| `{role.id}` | {role.name} | {' '.join(role.focus)} |")


def print_suggestions(found: list[review_roles.Suggestion], as_json: bool) -> None:
    """Print suggestions as text or JSON.

    Args:
        found: Suggestions from `review_roles.suggest`.
        as_json: Print JSON rows (`id`, `name`, `baseline`, `reasons`).
    """
    if as_json:
        rows = [{"id": s.role.id, "name": s.role.name, "baseline": s.baseline, "reasons": s.reasons} for s in found]
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    if not found:
        print(t("roles.none", ROOT))
        return
    print(t("roles.suggest_head", ROOT))
    for s in found:
        why = "；".join(s.reasons[:3]) or t("roles.baseline", ROOT)
        print(f"{'★' if s.baseline else '・'} {s.role.name}（{s.role.id}）：{why}")


def main(argv: list[str] | None = None) -> int:
    """Run `roles`, `roles suggest` or `roles kickoff-check`.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        0, or 1 when `kickoff-check` finds no kickoff plan.
    """
    parser = argparse.ArgumentParser(prog="agentctl roles", description=t("roles.description", ROOT))
    parser.add_argument("action", nargs="?", default="list", choices=["list", "suggest", "kickoff-check"])
    parser.add_argument("--paths", nargs="*", help="改到的檔案（專案相對路徑）")
    parser.add_argument("--changed", action="store_true", help="加上 git 未提交的改動")
    parser.add_argument("--task", help="讀任務卡的標題、paths 與工作規模（TASK-NNN）")
    parser.add_argument("--text", help="標題或描述")
    parser.add_argument("--scope", choices=["feature", "module", "system"], help="工作規模（預設讀任務卡，否則 feature）")
    parser.add_argument("--json", action="store_true", help="輸出 JSON")
    args = parser.parse_args(argv)
    logger.info("roles start action=%s", args.action)
    if args.action == "kickoff-check":
        ok = review_roles.has_kickoff(ROOT)
        print(t("roles.kickoff_ok" if ok else "roles.kickoff_missing", ROOT))
        return 0 if ok else 1
    if args.action == "list":
        print_list()
        return 0
    paths, text, scope = gather(args)
    print_suggestions(review_roles.suggest(paths, text, scope), args.json)
    logger.info("roles end")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
