"""Web / MCP / migration checks for code-review-guard (SPEC-011 R17).

Purpose:
    Three framework rules an agent forgot easily and a tool can see:
      - RULE-WEB-002: no `app = FastAPI(...)` at module level; build it inside `create_app(...)`.
      - RULE-WEB-023: an MCP tool whose name says it writes (create/delete/update/set/remove/write/
        apply/push) must take a `confirm` parameter.
      - RULE-WEB-034: a migration file that is already committed is never edited; add a revision.
      - RULE-WEB-032: `session.commit()` / `rollback()` only inside `session_scope()`; no outside calls inside it.
      - RULE-WEB-010: a route that returns or opens a file resolves the path with `safe_resolve_under`.
    Each check returns `(severity, line, message)`; review_guard adds the file and the rule info.
"""

from __future__ import annotations

import ast
import logging
import re
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)
WRITE_VERBS = ("create", "delete", "update", "set", "remove", "write", "apply", "push")
MIGRATION_DIRS = ("alembic/versions/", "migrations/versions/")
SESSION_NAMES = {"session", "db", "db_session", "dbsession"}
TRANSACTION_BOUNDARIES = {"session_scope", "commit", "rollback"}
OUTSIDE_CALLS = {"requests", "httpx", "aiohttp", "urllib", "subprocess"}  # module names that reach outside the process
ROUTE_VERBS = {"get", "post", "put", "patch", "delete", "api_route", "route"}
FILE_CALLS = {"FileResponse", "send_file", "open"}  # StreamingResponse also streams non-file data (SSE)


def module_app_issues(tree: ast.Module) -> list[tuple[str, int, str]]:
    """Find `FastAPI(...)` created at module level instead of inside a factory.

    Args:
        tree: Parsed module.

    Returns:
        Findings.
    """
    found = []
    for node in tree.body:
        value = node.value if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
        if isinstance(value, ast.Call) and getattr(value.func, "id", getattr(value.func, "attr", "")) == "FastAPI":
            found.append(("IMPORTANT", node.lineno, "[WebApp] 模組頂層建立了 FastAPI()；改在 `create_app(config, ...)` 裡建立（測試才能注入設定）。"))
    return found


def _is_tool(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether a function is registered as an MCP tool by a decorator (`@server.tool()`, `@mcp.tool`).

    Args:
        node: Function definition.

    Returns:
        True for tool functions.
    """
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if getattr(target, "attr", getattr(target, "id", "")) == "tool":
            return True
    return False


def mcp_confirm_issues(tree: ast.Module, rel: str) -> list[tuple[str, int, str]]:
    """Find write-style MCP tools without a `confirm` parameter.

    Args:
        tree: Parsed module.
        rel: Repo-relative path (only MCP entrypoints are checked).

    Returns:
        Findings.
    """
    if "mcp" not in Path(rel).name:
        return []
    found = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_tool(node):
            verb = node.name.split("_", 1)[0]
            params = {a.arg for a in node.args.args + node.args.kwonlyargs}
            if verb in WRITE_VERBS and "confirm" not in params:
                found.append(("IMPORTANT", node.lineno, f"[McpConfirm] MCP 工具 `{node.name}` 會改資料，要有 `confirm: bool = False`，沒有確認就只回預覽。"))
    return found


def _dotted(node: ast.AST) -> str:
    """Render a call target such as `self.session.commit` or `requests.get` as text.

    Args:
        node: The expression (usually `ast.Call.func`).

    Returns:
        The dotted name, or "" when it is not a plain name chain.
    """
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def transaction_issues(tree: ast.Module) -> list[tuple[str, int, str]]:
    """Find commits outside `session_scope()` and outside calls inside it (RULE-WEB-032, ROADMAP R-16).

    A session taken from the framework's `request_session()` registry may commit at the end of a route:
    the request middleware closes it, which rolls back anything left uncommitted after an error.

    Args:
        tree: Parsed module.

    Returns:
        Findings, one per line (named after the innermost function).
    """
    found: dict[tuple[int, str], tuple[str, int, str]] = {}
    for func in ast.walk(tree):  # outer functions come first, so an inner function overwrites the same line
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)) or func.name in TRANSACTION_BOUNDARIES:
            continue  # the boundary itself: session_scope(), or a unit of work's own commit()/rollback() (ISSUE-046)
        scoped = {t.id for n in ast.walk(func) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
                  and _dotted(n.value.func).endswith("request_session") for t in n.targets if isinstance(t, ast.Name)}
        for node in ast.walk(func):
            name = _dotted(node.func) if isinstance(node, ast.Call) else ""
            parts = name.split(".")
            if len(parts) >= 2 and parts[-1] in ("commit", "rollback") and parts[-2].lower() in SESSION_NAMES and parts[-2] not in scoped:
                found[(node.lineno, "commit")] = ("IMPORTANT", node.lineno, f"[Transaction] `{func.name}` 直接呼叫 {name}()；改用 `with session_scope() as session:`，成功時 commit、錯誤時 rollback。")
            if isinstance(node, (ast.With, ast.AsyncWith)) and any(_dotted(item.context_expr.func).endswith("session_scope")
                                                                    for item in node.items if isinstance(item.context_expr, ast.Call)):
                for inner in ast.walk(node):
                    target = _dotted(inner.func) if isinstance(inner, ast.Call) else ""
                    if target.split(".")[0] in OUTSIDE_CALLS or target == "time.sleep":
                        found[(inner.lineno, "outside")] = ("IMPORTANT", inner.lineno, f"[Transaction] 交易中呼叫 {target}()；先在交易外取得資料或做完運算，交易只做資料庫讀寫。")
    return sorted(found.values(), key=lambda f: f[1])


def _is_route(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether a function is an HTTP route (`@router.get(...)`, `@app.post(...)`).

    Args:
        node: Function definition.

    Returns:
        True for route handlers.
    """
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Attribute) and target.attr in ROUTE_VERBS:
            return True
    return False


def path_traversal_issues(tree: ast.Module) -> list[tuple[str, int, str]]:
    """Find routes that return or open a file without `safe_resolve_under` (RULE-WEB-010, ROADMAP R-16).

    Args:
        tree: Parsed module.

    Returns:
        Findings.
    """
    found = []
    for func in ast.walk(tree):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)) or not _is_route(func):
            continue
        if not (func.args.args or func.args.kwonlyargs):  # no request input: a fixed file cannot be steered elsewhere
            continue
        calls = [_dotted(n.func).split(".")[-1] for n in ast.walk(func) if isinstance(n, ast.Call)]
        if any(c in FILE_CALLS for c in calls) and "safe_resolve_under" not in calls:
            found.append(("IMPORTANT", func.lineno, f"[PathTraversal] 路由 `{func.name}` 回傳或開啟檔案，路徑要先經過 `safe_resolve_under(root, rel)`，擋下 `../`。"))
    return found


def edited_migration_issues(root: Path) -> list[tuple[str, int, str]]:
    """Find committed migration files that are modified in the working tree.

    Args:
        root: Project root.

    Returns:
        Findings with the file path in the message (line 1).
    """
    res = subprocess.run(["git", "diff", "--name-only", "--diff-filter=M", "HEAD"], cwd=root, capture_output=True, text=True, check=False)
    files = [f for f in res.stdout.splitlines() if f.startswith(MIGRATION_DIRS) and f.endswith(".py")] if res.returncode == 0 else []
    return [("IMPORTANT", 1, f"[Migration] 修改了已 commit 的遷移檔 `{f}`；不要改舊的遷移，新增一個 revision。") for f in files]


def is_write_verb(name: str) -> bool:
    """Whether a tool name starts with a write verb (exposed for tests and docs).

    Args:
        name: Tool function name.

    Returns:
        True for write-style names.
    """
    return bool(re.match(rf"^({'|'.join(WRITE_VERBS)})(_|$)", name))
