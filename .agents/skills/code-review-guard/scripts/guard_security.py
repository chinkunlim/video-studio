#!/usr/bin/env python3
"""Security checks for code-review-guard (SPEC-003 R2.2, R2.5, R2.6).

Purpose:
    Kept apart from `review_guard.py` so that file stays small. Every function returns plain
    `(severity, line, message)` tuples; `review_guard.py` turns them into findings that carry the
    rule ID and fix from `.agents/lib/rule_registry.py`.

Checks:
    - [Credential] hard-coded accounts, passwords, PINs, URLs with `user:pass@` or `?api_key=`
      in any source file, tests and front-end included (CRITICAL). Patterns: `.agents/lib/secret_rules.py`.
    - [Config] `.env` loaders (`load_dotenv`, `dotenv_values`, ...) outside the env layers, and
      `load_config()` below the entrypoints (CRITICAL); `<config>.data_dir / "x"` outside the env
      layers (IMPORTANT: add a property to `AppConfig` instead).
    - [Except] `except` whose body only passes (CRITICAL); `except` that neither logs nor
      re-raises (IMPORTANT). Test files are skipped.
    - [LogSecret] a log call that passes an API key, token, password or secret variable
      (IMPORTANT, RULE-CODE-006, ROADMAP R-16). Test files are skipped.
"""
from __future__ import annotations

import ast
import logging
import os
import re
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

DOTENV_LOADERS = {"load_dotenv", "dotenv_values", "find_dotenv", "load_dotenv_file"}
CONFIG_CALLERS = {"entrypoints"}
LOG_METHODS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log", "fatal"}
CREDENTIAL_EXTS = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".html", ".htm", ".vue", ".svelte", ".gs"}
Finding = tuple[str, int, str]


def framework_lib(root: Path) -> Path:
    """Folder of the framework library: the project's own `.agents/lib`, else the shared copy (SPEC-009 R1.4).

    Args:
        root: Project root directory.

    Returns:
        `root/.agents/lib`, or `$AGENTCTL_FRAMEWORK_DIR/lib` when the project keeps no copy.
    """
    own = root / ".agents" / "lib"
    shared = os.environ.get("AGENTCTL_FRAMEWORK_DIR", "")
    return own if own.is_dir() or not shared else Path(shared) / "lib"


def load_secret_rules(root: Path) -> object | None:
    """Import `.agents/lib/secret_rules.py` from the project.

    Args:
        root: Project root directory.

    Returns:
        The module, or None for projects whose framework predates it.
    """
    lib = framework_lib(root)
    if not (lib / "secret_rules.py").exists():
        return None
    sys.path.insert(0, str(lib))
    try:
        import secret_rules
    except ImportError as exc:
        logger.warning("secret_rules import failed: %s", exc)
        return None
    return secret_rules


def credential_issues(text: str, suffix: str, rules: object | None) -> list[Finding]:
    """Find hard-coded credentials in one source file.

    Args:
        text: File content.
        suffix: File extension such as `.py`.
        rules: The `secret_rules` module (None skips the check).

    Returns:
        CRITICAL findings, one per credential.
    """
    if rules is None or suffix.lower() not in CREDENTIAL_EXTS:
        return []
    issues = []
    for idx, line in enumerate(text.splitlines(), start=1):
        for label, masked in rules.credential_findings(line):  # type: ignore[attr-defined]
            issues.append(("CRITICAL", idx, f"[Credential] {label}（{masked}）：改從 config 讀 .env，設定缺少時直接報錯，不要寫死預設值。"))
    return issues


def _call_name(node: ast.Call) -> str:
    """Return the called function's simple name.

    Args:
        node: Call node.

    Returns:
        `foo` for `foo()` and `x.foo()`, else "".
    """
    func = node.func
    return func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""


def config_issues(tree: ast.Module, layer: str | None, env_layers: set[str]) -> list[Finding]:
    """Check that configuration is loaded only in the config layer and injected elsewhere.

    Args:
        tree: Parsed module.
        layer: Layer of the file (None outside layers: skipped).
        env_layers: Layers allowed to read the environment.

    Returns:
        Findings.
    """
    if not layer or layer in env_layers:
        return []
    issues: list[Finding] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _call_name(node)
            if name in DOTENV_LOADERS:
                issues.append(("CRITICAL", node.lineno, f"[Config] `{layer}` 層不可讀 .env（`{name}` 只能在 {sorted(env_layers)}）。"))
            elif name == "load_config" and layer not in CONFIG_CALLERS:
                issues.append(("CRITICAL", node.lineno, f"[Config] `{layer}` 層不可自己呼叫 load_config()：由 entrypoints 載入後以參數傳入 AppConfig。"))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) and isinstance(node.left, ast.Attribute) \
                and node.left.attr == "data_dir":
            issues.append(("IMPORTANT", node.lineno, "[Config] DATA_DIR 子路徑請寫成 AppConfig 的屬性（例：config.reports_dir），不要在各層自己組。"))
    return issues


def _is_noop(stmt: ast.stmt) -> bool:
    """Tell whether one statement does nothing.

    Args:
        stmt: Statement.

    Returns:
        True for `pass`, `continue` and a bare `...`.
    """
    if isinstance(stmt, (ast.Pass, ast.Continue)):
        return True
    return isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis


def _only_passes(body: list[ast.stmt]) -> bool:
    """Tell whether an `except` body does nothing.

    Args:
        body: Statements of the handler.

    Returns:
        True when every statement is `pass`, `...` or `continue`.
    """
    return all(_is_noop(stmt) for stmt in body)


def _logs_or_raises(handler: ast.ExceptHandler) -> bool:
    """Tell whether an `except` block records the error or passes it on.

    Args:
        handler: Except handler.

    Returns:
        True when the body raises or calls a logging method.
    """
    for node in ast.walk(ast.Module(body=handler.body, type_ignores=[])):
        if isinstance(node, ast.Raise):
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in LOG_METHODS:
            return True
    return False


_WRITE_MODES = {"w", "wb", "w+", "wb+", "x", "xb"}


def _write_mode(call: ast.Call) -> str:
    """The mode of an `open(...)` / `path.open(...)` call when it is a literal.

    Args:
        call: The call node.

    Returns:
        The mode string, or "" when not given or not a literal.
    """
    is_builtin = isinstance(call.func, ast.Name) and call.func.id == "open"
    position = 1 if is_builtin else 0
    mode = next((kw.value for kw in call.keywords if kw.arg == "mode"), None)
    if mode is None and len(call.args) > position:
        mode = call.args[position]
    return mode.value if isinstance(mode, ast.Constant) and isinstance(mode.value, str) else ""


def direct_write_issues(tree: ast.Module, layer: str | None, layers: set[str]) -> list[Finding]:
    """Direct file writes in layers that should use the shared atomic write (SPEC-005 R1.5).

    A warning only: it never blocks a commit. Appending (`"a"`) is not reported.

    Args:
        tree: Parsed module.
        layer: The file's layer.
        layers: Layers that get the warning (`[quality] atomic_write_layers`, default `services`).

    Returns:
        Findings.
    """
    if layer not in layers:
        return []
    issues: list[Finding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        attr = node.func.attr if isinstance(node.func, ast.Attribute) else ""
        is_open = attr == "open" or (isinstance(node.func, ast.Name) and node.func.id == "open")
        if attr in ("write_text", "write_bytes") or (is_open and _write_mode(node) in _WRITE_MODES):
            issues.append(("IMPORTANT", node.lineno, f"[AtomicWrite] `{layer}` 層直接寫檔：改用 adapters/storage/fileio 的 "
                                                     "atomic_write，寫到一半當掉才不會留下壞檔。"))
    return issues


def except_issues(tree: ast.Module) -> list[Finding]:
    """Check that every `except` logs or re-raises, and that none silently passes.

    Args:
        tree: Parsed module.

    Returns:
        Findings.
    """
    issues: list[Finding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler):
            continue
        if _only_passes(node.body):
            issues.append(("CRITICAL", node.lineno, "[Except] 空的 except（只有 pass）：至少用 logger.warning 記錄原因。"))
        elif not _logs_or_raises(node):
            issues.append(("IMPORTANT", node.lineno, "[Except] except 沒有記 log 也沒有 raise：用 logger.warning / logger.exception 記錄後再處理。"))
    return issues


LOG_METHODS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}
SECRET_NAME = re.compile(r"(?:^|_)(api_?key|access_?key|secret|token|password|passwd|credentials?)$", re.IGNORECASE)


def _secret_names(node: ast.AST) -> list[str]:
    """Variable and attribute names inside a log argument that look like secrets.

    Args:
        node: One argument of the log call (f-strings are searched too).

    Returns:
        The names, such as `api_key` or `password`.
    """
    names = []
    for inner in ast.walk(node):
        name = inner.id if isinstance(inner, ast.Name) else inner.attr if isinstance(inner, ast.Attribute) else ""
        if name and SECRET_NAME.search(name):
            names.append(name)
    return names


def log_secret_issues(tree: ast.Module) -> list[Finding]:
    """Find log calls that pass a secret-looking variable (RULE-CODE-006, ROADMAP R-16).

    Args:
        tree: Parsed module.

    Returns:
        Findings.
    """
    found: list[Finding] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in LOG_METHODS):
            continue
        owner = node.func.value
        owner_name = owner.id if isinstance(owner, ast.Name) else owner.attr if isinstance(owner, ast.Attribute) else ""
        if "log" not in owner_name.lower():
            continue
        names = sorted({n for arg in [*node.args, *(k.value for k in node.keywords)] for n in _secret_names(arg)})
        if names:
            found.append(("IMPORTANT", node.lineno, f"[LogSecret] log 記錄了 {', '.join(names)}；不要記錄金鑰、token、密碼，只記是否存在或末四碼。"))
    return found
