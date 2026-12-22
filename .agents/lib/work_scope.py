"""Work scope (`scope` on task cards and specs): judge what a change really touches (SPEC-003 R0.7).

Purpose:
    A task card says how heavy its process is: `feature` (TDD), `module` (SDD → BDD → TDD with 3
    role plans) or `system` (plus 11 role plans and the completion definition). Agents could
    under-report to skip process, so `agentctl check` compares the files a card actually changed
    with its `scope` (R0.7 step 3, S26): API, data model, MCP tool or entry-point changes, or two
    or more modules, mean at least `module`; layering, install/update and deployment files mean
    `system`. A card may keep a lower scope only with a written `scope_reason`.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
import re
import subprocess
from typing import Any

from project_config import detect_layer
import scale as sc

logger = logging.getLogger(__name__)

API_RE = re.compile(r"(route|api|http|openapi|endpoint|views?)", re.I)
DATA_RE = re.compile(r"(^|/)(models?|schemas?|migrations|alembic|entities)(/|\.py$|_|\.)|\.sql$", re.I)
SYSTEM_FILES = re.compile(r"^(update\.sh|install\.sh|Dockerfile|docker-compose\.ya?ml|\.github/workflows/.+|\.agents/project\.toml)$")
MODULE_LAYERS_SKIP = {"config", "shared", "entrypoints"}
CHECKED_STATUSES = ("in_progress", "handed_off")


def classify(paths: list[str], config: dict[str, Any]) -> dict[str, list[str]]:
    """Group changed files by the reason they raise the work scope.

    Args:
        paths: Repo-relative changed files.
        config: Loaded project configuration.

    Returns:
        Reason -> files (`API`, `資料結構`, `MCP 工具`, `對外入口`, `模組`, `系統`); only non-empty reasons.
    """
    found: dict[str, list[str]] = {}
    modules: dict[str, list[str]] = {}
    for path in paths:
        if path.startswith("tests/") or "/tests/" in path:
            continue
        if SYSTEM_FILES.match(path):
            found.setdefault("系統", []).append(path)
            continue
        layer = detect_layer(path, config)
        if not layer:
            continue
        name = Path(path).name
        if "mcp" in name.lower():
            found.setdefault("MCP 工具", []).append(path)
        if DATA_RE.search(path):
            found.setdefault("資料結構", []).append(path)
        if layer == "entrypoints":
            found.setdefault("API" if API_RE.search(name) else "對外入口", []).append(path)
        elif layer not in MODULE_LAYERS_SKIP:
            parts = path.split("/")
            module = parts[parts.index(layer) + 1].removesuffix(".py") if layer in parts[:-1] else name
            modules.setdefault(f"{layer}/{module}", []).append(path)
    if len(modules) >= 2:
        found["模組"] = sorted(modules)
    return found


def required_scope(reasons: dict[str, list[str]]) -> str:
    """Lowest scope a change with these reasons may carry.

    Args:
        reasons: Output of `classify()`.

    Returns:
        `feature`, `module` or `system`.
    """
    if "系統" in reasons:
        return "system"
    return "module" if reasons else "feature"


def _git_lines(root: Path, *args: str) -> list[str]:
    """Run git and split its output into lines.

    Args:
        root: Project root.
        *args: Arguments after `git`.

    Returns:
        Non-empty output lines ([] on failure).
    """
    res = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)
    return [ln for ln in res.stdout.splitlines() if ln.strip()] if res.returncode == 0 else []


def changed_since(root: Path, base: str) -> list[str]:
    """Files changed since `base` (committed, staged, unstaged and untracked).

    Args:
        root: Project root.
        base: Commit the task started from ("" means the working tree only).

    Returns:
        Sorted repo-relative paths.
    """
    diff = _git_lines(root, "diff", "--name-only", base) if base else _git_lines(root, "diff", "--name-only", "HEAD")
    untracked = _git_lines(root, "ls-files", "--others", "--exclude-standard")
    return sorted(set(diff) | set(untracked))


def card_findings(root: Path, config: dict[str, Any], card: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Compare one task card's scope with what it changed.

    Args:
        root: Project root.
        config: Loaded project configuration.
        card: Task card dict.

    Returns:
        `(errors, notes)` message lists.
    """
    tid, scope = card.get("id", "?"), card.get("scope", "")
    if scope not in sc.SCALES:
        return [], [f"ℹ️ {tid} 沒有標工作規模：agentctl task scope {tid} <feature|module|system>"]
    paths = changed_since(root, card.get("base_commit", ""))
    prefixes = [p.rstrip("/") for p in card.get("paths", []) if p]
    if prefixes:
        paths = [p for p in paths if any(p == x or p.startswith(x + "/") for x in prefixes)]
    reasons = classify(paths, config)
    need = required_scope(reasons)
    if sc.rank(need) <= sc.rank(scope):
        return [], []
    why = "；".join(f"{k}：{', '.join(v[:3])}" for k, v in reasons.items())
    if card.get("scope_reason"):
        return [], [f"ℹ️ {tid} 標 {scope}，改動看起來是 {need}（已寫理由：{card['scope_reason']}）"]
    fix = f'agentctl task scope {tid} {need}，或 agentctl task scope {tid} {scope} --reason "<理由>"'
    return [f"❌ [RULE-CORE-016] {tid} 標 scope={scope}，但改動需要 {need}（{why}）。修正：{fix}"], []


def task_findings(root: Path, config: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Check every active task card's work scope.

    Args:
        root: Project root.
        config: Loaded project configuration.

    Returns:
        `(errors, notes)` message lists.
    """
    folder = root / ".agents" / "tasks"
    errors: list[str] = []
    notes: list[str] = []
    for f in sorted(folder.glob("TASK-*.json")) if folder.is_dir() else []:
        card = json.loads(f.read_text(encoding="utf-8"))
        if card.get("status") in CHECKED_STATUSES:
            e, n = card_findings(root, config, card)
            errors += e
            notes += n
    return errors, notes


GUIDE = (
    "feature：只動一個模組內部、修 bug、內部重構 → TDD\n"
    "module：新增功能；改 API、資料結構或 MCP 工具；動到兩個以上模組 → SDD → BDD → TDD，3 個角色計畫\n"
    "system：新增或拆分模組；改分層、部署、安裝更新、存取模式；要發版 → 再加 11 個角色計畫與完成定義"
)


def card_fields(root: Path, config: dict[str, Any], scope: str, reason: str) -> dict[str, Any]:
    """Fields a new task card records about scale and scope (R0.6 step 6, R0.7).

    Args:
        root: Project root.
        config: Loaded project configuration.
        scope: `feature`, `module`, `system` or "" (not decided yet).
        reason: Why this scope (required by convention when the agent chose it).

    Returns:
        `{scope, scope_reason, scale_at_create, base_commit}`.
    """
    if scope:
        sc.validate(scope)
    head = _git_lines(root, "rev-parse", "HEAD")
    return {"scope": scope, "scope_reason": reason, "scale_at_create": sc.project_scale(config),
            "base_commit": head[0] if head else ""}


def scope_advice(scope: str, project: str) -> list[str]:
    """Hints printed after a card is created or re-scoped (R0.7 steps 1–2, S27).

    Args:
        scope: The card's scope ("" when not given).
        project: The project's scale.

    Returns:
        Message lines (empty when nothing to say).
    """
    if not scope:
        return ["ℹ️ 沒有標工作規模；請依下表判斷後執行 agentctl task scope <TASK> <規模> --reason \"<理由>\"", GUIDE]
    if sc.rank(scope) > sc.rank(project):
        return [f"💡 這張卡是 {scope} 級工作，專案只有 {project} 級：這個專案可能該升級（不擋下）。"]
    return []
