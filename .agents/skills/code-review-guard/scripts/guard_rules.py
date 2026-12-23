"""Code rules for code-review-guard that used to be checked by hand (ROADMAP R-22).

Purpose:
    - RULE-CODE-071: an HTTP call (`requests`, `httpx`, `urllib.request.urlopen`) passes `timeout=`.
    - RULE-TEST-001: unit tests (`tests/`, not `tests/e2e/`) do not call the network; they read fixtures
      (a test file that talks to its own 127.0.0.1 / localhost server is allowed).
    - RULE-CODE-003: a function that raises an exception says so in a `Raises:` section.
    Each check returns `(severity, line, message)`; review_guard adds the file and the rule info.
    Kept apart from `review_guard.py`, `guard_security.py` and `guard_web.py` so each file stays small.
"""

from __future__ import annotations

import ast
import logging
from collections.abc import Iterator

logger = logging.getLogger(__name__)
Finding = tuple[str, int, str]
HTTP_MODULES = {"requests", "httpx"}
HTTP_VERBS = {"get", "post", "put", "patch", "delete", "head", "options", "request", "stream"}
LOCAL_HOSTS = ("127.0.0.1", "localhost")
NOT_DOCUMENTED = {"NotImplementedError", "SystemExit"}  # abstract placeholders and exit codes, not errors callers handle


def dotted_name(node: ast.AST) -> str:
    """Render a call target such as `requests.get` or `urllib.request.urlopen` as text.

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


def http_call_name(node: ast.Call) -> str:
    """The name of a module-level HTTP call (`requests.get`, `httpx.post`, `urlopen`), or "".

    Args:
        node: A call.

    Returns:
        The dotted name when the call reaches the network, otherwise "".
    """
    name = dotted_name(node.func)
    parts = name.split(".")
    if len(parts) == 2 and parts[0] in HTTP_MODULES and parts[1] in HTTP_VERBS:
        return name
    return name if parts[-1] == "urlopen" else ""


def timeout_issues(tree: ast.Module) -> list[Finding]:
    """Find HTTP calls without a timeout (RULE-CODE-071).

    Args:
        tree: Parsed module.

    Returns:
        Findings.
    """
    found: list[Finding] = []
    for node in ast.walk(tree):
        name = http_call_name(node) if isinstance(node, ast.Call) else ""
        if name and not any(k.arg == "timeout" for k in node.keywords):
            found.append(("IMPORTANT", node.lineno, f"[Timeout] {name}() 沒有 timeout；每個外部呼叫都要有逾時（例如 timeout=30），重試要有上限。"))
    return found


def network_in_test_issues(tree: ast.Module, rel: str) -> list[Finding]:
    """Find network calls in unit tests (RULE-TEST-001); tests under `tests/e2e/` may use the network.

    Args:
        tree: Parsed module.
        rel: Repo-relative path.

    Returns:
        Findings (empty for files outside `tests/` and for `tests/e2e/`).
    """
    parts = rel.split("/")
    if "tests" not in parts[:-1] or "e2e" in parts[:-1]:
        return []
    texts = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    if any(host in text for text in texts for host in LOCAL_HOSTS):  # talks to a server the test itself started
        return []
    found: list[Finding] = []
    for node in ast.walk(tree):
        name = http_call_name(node) if isinstance(node, ast.Call) else ""
        if name:
            found.append(("IMPORTANT", node.lineno, f"[OfflineTest] 單元測試呼叫了 {name}()；改讀 tests/fixtures/ 的樣本，連網的測試放 tests/e2e/。"))
    return found


def _own_nodes(func: ast.FunctionDef | ast.AsyncFunctionDef) -> Iterator[ast.AST]:
    """Walk a function's body without entering nested functions or classes.

    Args:
        func: Function definition.

    Yields:
        Every node that belongs to this function itself.
    """
    stack: list[ast.AST] = list(func.body)
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            stack.extend(ast.iter_child_nodes(node))


def _raised_name(node: ast.Raise) -> str:
    """The exception class a `raise` statement names ("" for a bare re-raise).

    Args:
        node: The raise statement.

    Returns:
        The class name, e.g. `ValueError`.
    """
    exc = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
    return dotted_name(exc).split(".")[-1] if exc is not None else ""


def raises_doc_issues(tree: ast.Module) -> list[Finding]:
    """Find functions that raise an exception without a `Raises:` section (RULE-CODE-003).

    Args:
        tree: Parsed module.

    Returns:
        Findings, one per function.
    """
    found: list[Finding] = []
    for func in ast.walk(tree):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        raised = sorted({_raised_name(n) for n in _own_nodes(func) if isinstance(n, ast.Raise)} - {""} - NOT_DOCUMENTED)
        doc = ast.get_docstring(func) or ""
        if raised and "Raises:" not in doc:
            found.append(("IMPORTANT", func.lineno, f"[Raises] 函式 `{func.name}` 會拋出 {', '.join(raised)}，docstring 要加 Raises: 寫明型別與觸發條件。"))
    return found
