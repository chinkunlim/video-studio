"""Design rules for code-review-guard that used to be checked by hand (ROADMAP R-24).

Purpose:
    - RULE-CODE-027: class inheritance inside one module is at most 2 levels deep.
    - RULE-WEB-024: MCP tools, resources and prompts never write to stdout (the stdio JSON-RPC channel).
    - RULE-CODE-030: no network call while a lock is held.
    - RULE-WEB-030: only `adapters/db/` (and the composition root) import the ORM models.
    Each check returns `(severity, line, message)`; review_guard adds the file and the rule info.
    Kept apart from the other guard modules so each file stays small. Standard library only.
"""

from __future__ import annotations

import ast
import logging

from guard_rules import dotted_name, http_call_name

logger = logging.getLogger(__name__)
Finding = tuple[str, int, str]
MAX_INHERITANCE = 2
ORM_OWNERS = ("/adapters/db/", "/entrypoints/composition.py")
MCP_HANDLERS = {"tool", "resource", "prompt"}


def inheritance_issues(tree: ast.Module) -> list[Finding]:
    """Find classes more than two levels below a base, counting the module's own classes (RULE-CODE-027).

    Args:
        tree: Parsed module.

    Returns:
        Findings, one per class that is too deep.
    """
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    depth: dict[str, int] = {}
    found: list[Finding] = []
    for node in classes:  # a class can only use classes defined above it
        parents = [dotted_name(b).split(".")[-1] for b in node.bases]
        depth[node.name] = 1 + max([depth.get(p, 0) for p in parents if p], default=0) if parents else 0
        if depth[node.name] > MAX_INHERITANCE:
            found.append(("IMPORTANT", node.lineno, f"[Inherit] 類別 `{node.name}` 繼承了 {depth[node.name]} 層（上限 {MAX_INHERITANCE}）；改用組合。"))
    return found


def _is_mcp_handler(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether a function is an MCP tool, resource or prompt (`@server.tool()`, `@mcp.resource(...)`).

    Args:
        func: A function definition.

    Returns:
        True when one of its decorators ends in `.tool`, `.resource` or `.prompt`.
    """
    targets = [dotted_name(d.func if isinstance(d, ast.Call) else d) for d in func.decorator_list]
    return any(t.rsplit(".", 1)[-1] in MCP_HANDLERS for t in targets if "." in t)


def mcp_stdout_issues(tree: ast.Module, rel: str) -> list[Finding]:
    """Find writes to stdout inside MCP tools, resources and prompts (RULE-WEB-024).

    Args:
        tree: Parsed module.
        rel: Repo-relative path; only `*mcp*.py` files under `entrypoints/` are checked.

    Returns:
        Findings for `print(...)` without `file=` and for `sys.stdout.write(...)` while serving requests
        (a separate command-line branch such as `--measure` that exits before serving is not reported).
    """
    name = rel.rsplit("/", 1)[-1]
    if "/entrypoints/" not in f"/{rel}" or "mcp" not in name:
        return []
    found: list[Finding] = []
    handlers = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_mcp_handler(n)]
    for node in (n for h in handlers for n in ast.walk(h)):
        target = dotted_name(node.func) if isinstance(node, ast.Call) else ""
        to_stdout = (target == "print" and not any(k.arg == "file" for k in node.keywords)) or target == "sys.stdout.write"
        if to_stdout:
            found.append(("IMPORTANT", node.lineno, f"[McpStdout] {target}() 寫到 stdout；stdio MCP 的 stdout 是 JSON-RPC 通道，改用 logger。"))
    return found


def _holds_lock(item: ast.withitem) -> bool:
    """Whether a `with` item looks like a lock (`self._lock`, `file_lock(path)`, `records_lock()`).

    Args:
        item: One item of a `with` statement.

    Returns:
        True when the context expression's name contains "lock".
    """
    expr = item.context_expr.func if isinstance(item.context_expr, ast.Call) else item.context_expr
    return "lock" in dotted_name(expr).lower()


def lock_network_issues(tree: ast.Module) -> list[Finding]:
    """Find HTTP calls made while a lock is held (RULE-CODE-030).

    Args:
        tree: Parsed module.

    Returns:
        Findings, one per HTTP call inside a `with <lock>:` block.
    """
    found: list[Finding] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.With, ast.AsyncWith)) or not any(_holds_lock(i) for i in node.items):
            continue
        for inner in (n for stmt in node.body for n in ast.walk(stmt)):
            name = http_call_name(inner) if isinstance(inner, ast.Call) else ""
            if name:
                found.append(("IMPORTANT", inner.lineno, f"[LockNetwork] 持有鎖時呼叫 {name}()；網路呼叫移到鎖外，鎖只包住本地的讀改寫。"))
    return found


def orm_import_issues(tree: ast.Module, rel: str) -> list[Finding]:
    """Find imports of the ORM models outside `adapters/db/` and the composition root (RULE-WEB-030).

    Args:
        tree: Parsed module.
        rel: Repo-relative path; only files under `src/` are checked.

    Returns:
        Findings, one per import of `adapters.db.models`.
    """
    if not rel.startswith("src/") or any(owner in rel for owner in ORM_OWNERS):
        return []
    found: list[Finding] = []
    for node in ast.walk(tree):
        modules = [node.module or ""] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names] if isinstance(node, ast.Import) else []
        if any(m == "adapters.db.models" or m.endswith(".adapters.db.models") for m in modules):
            found.append(("IMPORTANT", node.lineno, "[OrmImport] 在 adapters/db 以外 import ORM 模型；改經 repository 取得 domain 物件。"))
    return found
