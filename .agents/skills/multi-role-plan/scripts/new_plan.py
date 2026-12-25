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

import os
import sys
import argparse
import json
from datetime import date
import logging
from pathlib import Path
import re
_OWN_LIB = Path(__file__).resolve().parents[3] / "lib"  # skill_support ships with the framework (SPEC-009: or the shared copy)
sys.path.append(str(_OWN_LIB if _OWN_LIB.is_dir() else Path(os.environ.get("AGENTCTL_FRAMEWORK_DIR", ".")) / "lib"))
from skill_support import framework_lib, tr  # noqa: E402

ROOT = Path(__file__).resolve().parents[4]  # .agents/skills/multi-role-plan/scripts/<script> -> project root
ASSET = Path(__file__).resolve().parent.parent / "assets" / "_PLAN_TEMPLATE.md"
logger = logging.getLogger(__name__)



def catalog():  # noqa: ANN201 - the framework module, imported from the project's language root
    """The review-role catalog (`.agents/lib/review_roles.py`).

    Returns:
        The `review_roles` module.
    """
    lib = str(framework_lib(ROOT))
    if lib not in sys.path:
        sys.path.insert(0, lib)
    import review_roles  # type: ignore

    return review_roles


def task_info(task_id: str) -> tuple[list[str], str]:
    """Paths and title of a task card (data, RULE-CORE-017).

    Args:
        task_id: `TASK-NNN`, or "-".

    Returns:
        `(paths, title)`; empty when there is no readable card.
    """
    for path in sorted((ROOT / ".agents" / "tasks").glob(f"{task_id}-*.json")):
        try:
            card = json.loads(path.read_text(encoding="utf-8"))
            return [str(p) for p in card.get("paths", [])], str(card.get("title", ""))
        except (OSError, ValueError):
            logger.warning("task card unreadable: %s", path.name)
    return [], ""


def pick_roles(args: argparse.Namespace) -> list:
    """Roles for a module/system plan: baseline + suggested + `--roles`.

    Args:
        args: Parsed options (`title`, `scope`, `task`, `roles`).

    Returns:
        `review_roles.Role` objects in catalog order.
    """
    rr = catalog()
    paths, task_title = task_info(args.task)
    chosen = {s.role.id for s in rr.suggest(paths, f"{args.title} {task_title}", args.scope)}
    chosen |= {rid.strip() for rid in (args.roles or "").split(",") if rid.strip() in rr.BY_ID}
    return [role for role in rr.ROLES if role.id in chosen]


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


def render(template: str, title: str, scope: str, refs: tuple[str, str], roles: list) -> str:
    """Fill the plan template.

    Args:
        template: Template text with `{{...}}` fields.
        title: Plan title.
        scope: `module` or `system`.
        refs: `(task, spec)` ids ("-" when none).
        roles: `review_roles.Role` objects to write sections for.

    Returns:
        Plan text.
    """
    sections = catalog().role_sections(roles, kickoff=False)
    values = {"TITLE": title, "SCOPE": scope, "TASK": refs[0], "SPEC": refs[1], "DATE": date.today().isoformat(),
              "ROLES": sections, "MINDMAP": "\n".join(f"    {r.name}" for r in roles)}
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
    parser.add_argument("--scope", choices=["feature", "module", "system"], help="工作規模（--kickoff 時不用）")
    parser.add_argument("--kickoff", action="store_true", help="啟動計畫：全部角色（專案開工時一定要寫，SPEC-023）")
    parser.add_argument("--roles", default="", help="再加的角色 id，逗號分隔（agentctl roles 看全部）")
    parser.add_argument("--task", default="-", help="任務編號 TASK-NNN")
    parser.add_argument("--spec", default="-", help="規格編號 SPEC-NNN")
    args = parser.parse_args(argv)
    if not args.kickoff and not args.scope:
        parser.error("需要 --scope 或 --kickoff")
    folder = ROOT / "docs" / "plans"
    if args.kickoff:
        folder.mkdir(parents=True, exist_ok=True)
        num = next_number(folder)
        target = folder / f"{num}-{slugify(args.title)}.md"
        target.write_text(catalog().kickoff_plan(args.title, num), encoding="utf-8")
        logger.info("kickoff plan created: %s", target)
        print(tr('plan.kickoff_created', path=target.relative_to(ROOT), roles_count=len(catalog().ROLES)))
        return 0
    roles = pick_roles(args)
    if args.scope == "feature":
        print(tr('plan.feature_needs_none'))
        print(tr('plan.feature_roles', roles="、".join(r.name for r in roles) or "-"))
        return 0
    folder.mkdir(parents=True, exist_ok=True)
    custom = folder / "_PLAN_TEMPLATE.md"
    template = (custom if custom.is_file() else ASSET).read_text(encoding="utf-8")
    num = next_number(folder)
    target = folder / f"{num}-{slugify(args.title)}.md"
    target.write_text(render(template.replace("{{NUM}}", num), args.title, args.scope, (args.task, args.spec), roles), encoding="utf-8")
    logger.info("plan created: %s roles=%d", target, len(roles))
    print(tr('plan.created', path=target.relative_to(ROOT), roles_count=len(roles)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
