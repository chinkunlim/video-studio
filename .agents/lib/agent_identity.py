"""Which AI agent is running (split out of project_config.py, SPEC-022 R4).

Purpose:
    Commits and task cards record the agent and model. The name comes from `--agent`, the tool's own
    environment variables, or the task card. `project_config` re-exports every name.
    Standard library only (framework file).
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)


# (agent label, environment variable that the tool sets while it runs)
AGENT_ENV_MARKERS = (
    ("claude-code", "CLAUDECODE"),
    ("gemini-cli", "GEMINI_CLI"),
    ("antigravity", "ANTIGRAVITY_AGENT"),
    ("cursor", "CURSOR_TRACE_ID"),
    ("windsurf", "WINDSURF_SESSION"),
    ("github-copilot", "COPILOT_AGENT"),
)


def detect_agent_from_env() -> str:
    """Detect the running AI agent from environment variables.

    `AI_AGENT_NAME` (explicit) wins; otherwise known tool markers such as
    `CLAUDECODE=1` (set by Claude Code) are checked.

    Returns:
        The agent label, or an empty string when nothing is detected.
    """
    explicit = os.environ.get("AI_AGENT_NAME", "").strip()
    if explicit:
        return explicit
    for label, env_name in AGENT_ENV_MARKERS:
        if os.environ.get(env_name, "").strip():
            return label
    return ""


def resolve_agent_identity(
    cli_agent: str = "",
    cli_model: str = "",
    root: Path | None = None,
    task_id: str = "",
) -> tuple[str, str]:
    """Resolve `(agent_name, model_name)` for attribution.

    Priority: CLI argument > environment variables > the agent of `task_id` >
    the single agent that currently has an `in_progress` task.

    Args:
        cli_agent: Agent name passed on the command line (may be empty).
        cli_model: Model name passed on the command line (may be empty).
        root: Project root used to look up task cards. Auto-detected when omitted.
        task_id: Task card ID such as `TASK-001` used as a fallback source.

    Returns:
        Tuple of agent name (`unattributed-agent` when unknown) and model name.
    """
    agent = cli_agent.strip() or detect_agent_from_env()
    model = cli_model.strip() or os.environ.get("AI_MODEL_NAME", "").strip()
    if not agent:
        from project_config import find_project_root  # noqa: PLC0415  (project_config re-exports this module)

        agent = _agent_from_tasks(root or find_project_root(), task_id)
    return (agent or "unattributed-agent", model)


def _agent_from_tasks(project_root: Path, task_id: str) -> str:
    """Infer the agent from task cards when no CLI/env identity is available.

    Args:
        project_root: Project root directory.
        task_id: Preferred task ID; its owner wins when it has one.

    Returns:
        The inferred agent name, or an empty string.
    """
    tasks_dir = project_root / ".agents" / "tasks"
    if not tasks_dir.exists():
        return ""
    in_progress_agents: list[str] = []
    for f in sorted(tasks_dir.glob("TASK-*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if task_id and data.get("id", "").upper() == task_id.upper() and data.get("agent"):
            return str(data["agent"]).strip()
        if data.get("status") == "in_progress" and data.get("agent"):
            in_progress_agents.append(str(data["agent"]).strip())
    return in_progress_agents[0] if len(set(in_progress_agents)) == 1 else ""
