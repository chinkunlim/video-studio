"""Structure rules for code-review-guard that used to be checked by hand (ROADMAP R-25).

Purpose:
    - RULE-WEB-003: `services` and `domain` never touch the web framework (no fastapi / starlette imports).
    - RULE-WEB-009: static files are served with `NoCacheStaticFiles`, not a plain `StaticFiles`.
    - RULE-CODE-026: data in the `domain` layer is immutable (`@dataclass(frozen=True)`).
    - RULE-CODE-021: no long `if/elif` chain dispatching on one variable; use a registry instead.
    Each check returns `(severity, line, message)`; review_guard adds the file and the rule info.
    Kept apart from the other guard modules so each file stays small. Standard library only.
"""

from __future__ import annotations

import ast
import logging

from guard_rules import dotted_name

logger = logging.getLogger(__name__)
Finding = tuple[str, int, str]
WEB_FRAMEWORKS = ("fastapi", "starlette")
NO_WEB_LAYERS = ("services", "domain")
MAX_BRANCHES = 5


def web_in_services_issues(tree: ast.Module, layer: str | None) -> list[Finding]:
    """Find web framework imports in `services` or `domain` (RULE-WEB-003).

    Args:
        tree: Parsed module.
        layer: The file's layer.

    Returns:
        One finding per import of fastapi or starlette.
    """
    if layer not in NO_WEB_LAYERS:
        return []
    found: list[Finding] = []
    for node in ast.walk(tree):
        modules = [node.module or ""] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names] if isinstance(node, ast.Import) else []
        for module in modules:
            if module.split(".")[0] in WEB_FRAMEWORKS:
                found.append(("IMPORTANT", node.lineno, f"[WebInServices] `{layer}` 層 import {module}；request／response 留在 entrypoints，轉成 domain 物件再交給 services。"))
    return found


def static_cache_issues(tree: ast.Module) -> list[Finding]:
    """Find plain `StaticFiles(...)` mounts (RULE-WEB-009).

    Args:
        tree: Parsed module.

    Returns:
        One finding per `StaticFiles(...)` call (subclassing it, as NoCacheStaticFiles does, is fine).
    """
    found: list[Finding] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and dotted_name(node.func).rsplit(".", 1)[-1] == "StaticFiles":
            found.append(("IMPORTANT", node.lineno, "[StaticCache] 用 StaticFiles 提供靜態檔，瀏覽器可能用到舊的 JS／CSS；改用 NoCacheStaticFiles。"))
    return found


def _dataclass_frozen(decorator: ast.expr) -> bool | None:
    """Whether a decorator is `@dataclass` and, if so, whether it says `frozen=True`.

    Args:
        decorator: One decorator expression.

    Returns:
        None when it is not a dataclass decorator; otherwise True or False.
    """
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    if dotted_name(target).rsplit(".", 1)[-1] != "dataclass":
        return None
    keywords = decorator.keywords if isinstance(decorator, ast.Call) else []
    return any(k.arg == "frozen" and isinstance(k.value, ast.Constant) and k.value.value is True for k in keywords)


def mutable_dto_issues(tree: ast.Module, layer: str | None) -> list[Finding]:
    """Find dataclasses in the `domain` layer that are not frozen (RULE-CODE-026).

    Args:
        tree: Parsed module.
        layer: The file's layer.

    Returns:
        One finding per mutable dataclass.
    """
    if layer != "domain":
        return []
    found: list[Finding] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and any(_dataclass_frozen(d) is False for d in node.decorator_list):
            found.append(("IMPORTANT", node.lineno, f"[Frozen] domain 的 dataclass `{node.name}` 沒有 frozen=True；跨層傳遞的資料要不可變。"))
    return found


def _compared_name(test: ast.expr) -> str:
    """The variable an `if` test compares with `==` or `in` (`kind == "a"`, `kind in ("a", "b")`).

    Args:
        test: The condition.

    Returns:
        The dotted name on the left, or "" when the test is something else.
    """
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], (ast.Eq, ast.In)):
        return dotted_name(test.left)
    return ""


def elif_chain_issues(tree: ast.Module) -> list[Finding]:
    """Find `if/elif` chains of more than five branches that all compare the same variable (RULE-CODE-021).

    Args:
        tree: Parsed module.

    Returns:
        One finding per chain, at its first `if`.
    """
    found: list[Finding] = []
    inner: set[int] = set()  # the `elif` nodes of a chain already counted
    for node in ast.walk(tree):
        if not isinstance(node, ast.If) or id(node) in inner:
            continue
        names, current = [], node
        while isinstance(current, ast.If):
            names.append(_compared_name(current.test))
            inner.add(id(current))
            current = current.orelse[0] if len(current.orelse) == 1 and isinstance(current.orelse[0], ast.If) else None
        if len(names) > MAX_BRANCHES and names[0] and all(n == names[0] for n in names):
            found.append(("IMPORTANT", node.lineno, f"[ElifChain] 依 `{names[0]}` 分派的 if/elif 有 {len(names)} 段；改用註冊表（dict）或介面擴充。"))
    return found
