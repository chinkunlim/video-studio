#!/usr/bin/env python3
"""Multi-step record flows behind `agentctl spec done` and `agentctl issue status … resolved` (SPEC-010 R10, R12).

Purpose:
    Finishing a spec took four commands (trace, spec status, plan done, task done) and a missed
    one left the records out of step; an ISSUE was created as a TODO skeleton and filled by hand.
    These helpers make each flow one command and refuse the steps a rule forbids (a spec with
    untested scenarios, a "resolved" ISSUE whose regression test does not exist). Filling an ISSUE
    in one command is `tracker_cli.py`'s own --summary/--cause/--fix/--prevention.

    `state_cmd.py` owns the parser and the single-record operations; this module is called from it.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))
sys.path.insert(0, str(FW / "bin"))

logger = logging.getLogger(__name__)
TASK_RE = re.compile(r"\bTASK-\d{3}\b")


class FlowError(RuntimeError):
    """A flow step that a rule forbids; nothing was changed."""


def spec_file(ident: str) -> Path:
    """Find `docs/specs/NNN-*.md` for `SPEC-NNN` or `NNN`.

    Args:
        ident: Spec id.

    Returns:
        The spec path.

    Raises:
        FlowError: When it does not exist.
    """
    number = ident.upper().removeprefix("SPEC-").zfill(3)
    found = sorted((ROOT / "docs" / "specs").glob(f"{number}-*.md"))
    if not found:
        raise FlowError(f"找不到 SPEC-{number}")
    return found[0]


def missing_scenarios(spec_id: str) -> list[str]:
    """Scenarios of a spec that no test names with `@spec`.

    Args:
        spec_id: `SPEC-NNN`.

    Returns:
        Missing scenario ids (empty when every scenario has a test).
    """
    import spec_trace  # noqa: E402  (same folder)

    result = next((r for r in spec_trace.evaluate(ROOT, {spec_id}) if r["id"] == spec_id), None)
    return list(result["missing"]) if result else []


def linked_plans(spec_id: str) -> list[str]:
    """Unfinished plans whose `**任務 / 規格**` line names the spec (a mention elsewhere does not count, ISSUE-072).

    Args:
        spec_id: `SPEC-NNN`.

    Returns:
        Plan numbers such as `006`.
    """
    plans = []
    for path in sorted((ROOT / "docs" / "plans").glob("[0-9][0-9][0-9]-*.md")):
        head = "\n".join(path.read_text(encoding="utf-8").splitlines()[:8])
        linked = re.search(rf"\*\*任務 / 規格\*\*：.*\b{re.escape(spec_id)}\b", head)  # ISSUE-072: not a mere mention
        if linked and "完成" not in re.sub(r"<!--.*?-->", "", head.split("**狀態**", 1)[-1].splitlines()[0]):
            plans.append(path.name[:3])
    return plans


def active_tasks(spec_text: str) -> list[str]:
    """Tasks named in the spec header that are still open.

    Args:
        spec_text: Spec content.

    Returns:
        Task ids.
    """
    head = "\n".join(spec_text.splitlines()[:8])
    open_ids = []
    for task_id in dict.fromkeys(TASK_RE.findall(head)):
        card = next((ROOT / ".agents" / "tasks").glob(f"{task_id}-*.json"), None)
        if card and json.loads(card.read_text(encoding="utf-8")).get("status") not in ("done", "deferred"):
            open_ids.append(task_id)
    return open_ids


def spec_done(ident: str, set_status: Callable[[str, str, str], str], plan_done: Callable[[str, list[str], bool], str]) -> list[str]:
    """Finish a spec in one step: require tests for every scenario, then update spec, plans and tasks.

    Args:
        ident: `SPEC-NNN` or `NNN`.
        set_status: `state_cmd.set_status`.
        plan_done: `state_cmd.plan_done`.

    Returns:
        One result line per record changed.

    Raises:
        FlowError: When a scenario has no test (nothing is changed).
    """
    path = spec_file(ident)
    spec_id = f"SPEC-{path.name[:3]}"
    missing = missing_scenarios(spec_id)
    if missing:
        raise FlowError(f"{spec_id} 還有場景沒有測試：{', '.join(missing)}（在測試 docstring 加 `@spec {spec_id} Sx`）；沒有改任何狀態")
    lines = [set_status("spec", path.name[:3], "Implemented")]
    lines += [plan_done(number, [], True) for number in linked_plans(spec_id)]
    import project_config  # noqa: E402

    agent = project_config.resolve_agent_identity("", "", root=ROOT)[0]
    for task_id in active_tasks(path.read_text(encoding="utf-8")):
        res = subprocess.run([sys.executable, str(FW / "bin" / "agent_task.py"), "done", task_id, "--agent", agent,
                              "--summary", f"{spec_id} implemented; every scenario has a test"],
                             cwd=ROOT, capture_output=True, text=True, check=False)
        lines.append(res.stdout.strip().splitlines()[0] if res.returncode == 0 and res.stdout.strip() else f"⚠️ {task_id} 沒有改成完成：{res.stderr.strip()[:120]}")
    logger.info("spec done %s", spec_id)
    return lines + unrecorded_lines(ROOT)


def unrecorded_lines(root: Path) -> list[str]:
    """List fixes made during the work that still have no ISSUE, asking for one each (ROADMAP R-15).

    Args:
        root: Project root.

    Returns:
        Lines to print; empty when every fix since the latest tag has a record.
    """
    import record_gate  # noqa: E402

    missing = record_gate.unrecorded_since_tag(root)
    if not missing:
        return []
    return ["⚠️ 這段工作中有修正還沒有 ISSUE（實作中修掉的 bug 也各寫一份）："] + [f"   - {m}" for m in missing] + [
        '   補紀錄：python3 scripts/agentctl.py issue new <slug> --symptom "…" --test "…"，在 ISSUE 裡寫上該 commit 的 SHA']


def regression_problem(path: Path) -> str:
    """Why an ISSUE cannot be marked resolved yet: its regression test must exist (R12).

    Args:
        path: ISSUE file.

    Returns:
        A reason, or "" when every test named in the 防回歸 section exists.
    """
    import records_audit  # noqa: E402  (shared with `docs check`)

    return records_audit.regression_problem(ROOT, path.read_text(encoding="utf-8"))
