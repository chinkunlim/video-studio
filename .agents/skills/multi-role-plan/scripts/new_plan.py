#!/usr/bin/env python3
"""Create a multi-role plan `docs/plans/NNN-<slug>.md` for a module- or system-scope task (SPEC-003 R4.7).

Purpose:
    Every role writes requirements, acceptance criteria and what not to do before work starts,
    and conflicts between roles are left to the user. The number of roles follows the work scope:
    `module` → PM, QA, security; `system` → 11 roles. `feature` work needs no plan.
    The project's `docs/plans/_PLAN_TEMPLATE.md` is used when present, else the skill's own.

Usage:
    python3 scripts/agentctl.py plan "Login flow" --scope module --task TASK-004 --spec SPEC-002
"""
from __future__ import annotations

import argparse
from datetime import date
import logging
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[4]  # .agents/skills/multi-role-plan/scripts/<script> -> project root
ASSET = Path(__file__).resolve().parent.parent / "assets" / "_PLAN_TEMPLATE.md"
logger = logging.getLogger(__name__)

ROLES = {
    "module": ["PM", "QA", "資安"],
    "system": ["PM", "架構", "後端", "前端", "UX", "QA", "資安", "DevOps", "資料", "文件", "維運"],
}


def next_number(folder: Path) -> str:
    """Next free plan number.

    Args:
        folder: `docs/plans`.

    Returns:
        Three-digit number such as `003`.
    """
    used = [int(p.name[:3]) for p in folder.glob("[0-9][0-9][0-9]-*.md")]
    return f"{max(used, default=0) + 1:03d}"


def slugify(title: str) -> str:
    """File-name part of a title.

    Args:
        title: Plan title.

    Returns:
        Lower-case ASCII slug ("plan" when nothing is left).
    """
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40] or "plan"


def render(template: str, title: str, scope: str, refs: tuple[str, str]) -> str:
    """Fill the plan template.

    Args:
        template: Template text with `{{...}}` fields.
        title: Plan title.
        scope: `module` or `system`.
        refs: `(task, spec)` ids ("-" when none).

    Returns:
        Plan text.
    """
    roles = ROLES[scope]
    sections = "\n\n".join(f"### {r}\n\n- **要求**：\n- **驗收條件**：\n- **不做什麼**：" for r in roles)
    values = {"TITLE": title, "SCOPE": scope, "TASK": refs[0], "SPEC": refs[1], "DATE": date.today().isoformat(),
              "ROLES": sections, "MINDMAP": "\n".join(f"    {r}" for r in roles)}
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", value)
    return template


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser(description="建立多角色計畫 docs/plans/NNN-<slug>.md")
    parser.add_argument("title", help="計畫標題")
    parser.add_argument("--scope", choices=["feature", "module", "system"], required=True, help="工作規模")
    parser.add_argument("--task", default="-", help="任務編號 TASK-NNN")
    parser.add_argument("--spec", default="-", help="規格編號 SPEC-NNN")
    args = parser.parse_args(argv)
    if args.scope == "feature":
        print("ℹ️ feature 級工作不需要多角色計畫：直接走 TDD（tdd-bugfix）。")
        return 0
    folder = ROOT / "docs" / "plans"
    folder.mkdir(parents=True, exist_ok=True)
    custom = folder / "_PLAN_TEMPLATE.md"
    template = (custom if custom.is_file() else ASSET).read_text(encoding="utf-8")
    num = next_number(folder)
    target = folder / f"{num}-{slugify(args.title)}.md"
    target.write_text(render(template.replace("{{NUM}}", num), args.title, args.scope, (args.task, args.spec)), encoding="utf-8")
    logger.info("plan created: %s", target)
    print(f"✅ 已建立 {target.relative_to(ROOT)}（{len(ROLES[args.scope])} 個角色）；填好後請使用者確認，角色衝突交給使用者決定")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
