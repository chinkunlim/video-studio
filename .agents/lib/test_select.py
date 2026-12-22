"""Pick the tests related to the changed files, for `agentctl test --changed` (SPEC-004 R3.1).

Order of evidence:
1. graphify (installed and the project has `graphify-out/graph.json`): `graphify update .` re-parses
   the syntax tree only (no LLM, no tokens), then `graphify affected <file>` lists what depends on it;
2. otherwise Python import analysis over the repository (direct and indirect imports);
3. always added: tests that mention a changed file by name (tests that run a script by path).

It errs on the side of running more: a framework-core change, or a changed code file that no test
can be traced to, selects the whole suite. Releases (`finish`) never use this (R3.3).

Standard library only (framework file copied into every project).
"""

from __future__ import annotations

import ast
import logging
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

logger = logging.getLogger(__name__)

Runner = Callable[[list[str], Path], tuple[int, str]]
CORE_PREFIXES = (".agents/lib/",)
CORE_FILES = {"pyproject.toml", "uv.lock", ".agents/project.toml", "package.json", "pnpm-lock.yaml",
              "tests/__init__.py", "tests/conftest.py", "conftest.py"}
CODE_SUFFIXES = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".gs"}
SKIP_DIRS = {".git", ".venv", "node_modules", "graphify-out", "__pycache__", ".mypy_cache", ".ruff_cache", "legacy"}
_AFFECTED_RE = re.compile(r"^- .*?\s(\S+?):L\d+\s*$", re.M)


@dataclass
class Selection:
    """Which tests to run and why.

    Attributes:
        modules: Dotted test modules to run; None means the whole suite; [] means none needed.
        mode: Evidence used: `graphify`, `import` or `full`.
        reason: One sentence for the user.
        total: Number of test modules in the project.
    """

    modules: list[str] | None
    mode: str
    reason: str
    total: int = 0
    details: list[str] = field(default_factory=list)


def _run(cmd: list[str], cwd: Path) -> tuple[int, str]:
    """Run a command quietly.

    Args:
        cmd: Command and arguments.
        cwd: Working directory.

    Returns:
        `(exit code, stdout + stderr)`; 127 when the tool is missing, 124 on timeout.
    """
    try:
        res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=120)
    except FileNotFoundError:
        return 127, ""
    except subprocess.TimeoutExpired:
        return 124, ""
    return res.returncode, res.stdout + res.stderr


def _python_files(root: Path) -> list[Path]:
    """Every Python file of the project, skipping tool and dependency folders.

    Args:
        root: Project root directory.

    Returns:
        Paths.
    """
    return [p for p in root.rglob("*.py") if not SKIP_DIRS & set(p.relative_to(root).parts)]


def test_modules(root: Path) -> list[str]:
    """All test modules as dotted names.

    Args:
        root: Project root directory.

    Returns:
        Sorted names such as `tests.test_api`.
    """
    tests = root / "tests"
    found = tests.rglob("test_*.py") if tests.is_dir() else []
    return sorted(".".join(p.relative_to(root).with_suffix("").parts) for p in found
                  if not SKIP_DIRS & set(p.relative_to(root).parts))


def _module_names(root: Path, path: Path) -> set[str]:
    """Names a file can be imported by (`pkg.services.a` under `src/`, and its bare stem).

    Args:
        root: Project root directory.
        path: Python file.

    Returns:
        Dotted names.
    """
    rel = path.relative_to(root).with_suffix("")
    parts = list(rel.parts[1:] if rel.parts[0] == "src" else rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return {".".join(parts), parts[-1]} if parts else set()


def _imports(path: Path) -> set[str]:
    """Dotted names a file imports (for `from a.b import c` both `a.b` and `a.b.c`).

    Args:
        path: Python file.

    Returns:
        Imported names; empty when the file does not parse.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return set()
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def _import_users(root: Path, changed: list[str]) -> set[str]:
    """Files that import a changed file, directly or through other files.

    Args:
        root: Project root directory.
        changed: Changed repo-relative `.py` paths.

    Returns:
        Repo-relative paths of every (indirect) importer.
    """
    files = _python_files(root)
    by_name: dict[str, set[str]] = {}
    for path in files:
        for name in _module_names(root, path):
            by_name.setdefault(name, set()).add(path.relative_to(root).as_posix())
    users: dict[str, set[str]] = {}
    for path in files:
        rel = path.relative_to(root).as_posix()
        for name in _imports(path):
            for target in by_name.get(name, set()):  # `pkg.services.a`, or a script's bare name (`import finish`)
                users.setdefault(target, set()).add(rel)
    seen: set[str] = set()
    queue = [c for c in changed if c.endswith(".py")]
    while queue:
        current = queue.pop()
        for user in users.get(current, set()) - seen:
            seen.add(user)
            queue.append(user)
    return seen


def _graphify_users(root: Path, changed: list[str], graphify: str, runner: Runner) -> set[str] | None:
    """Files graphify says depend on the changed files.

    Args:
        root: Project root directory.
        changed: Changed code files.
        graphify: Path of the graphify program.
        runner: Runs one command.

    Returns:
        Repo-relative paths, or None when graphify could not be used.
    """
    code, _ = runner([graphify, "update", "."], root)
    if code != 0:
        logger.info("graphify update failed code=%d; falling back to imports", code)
        return None
    found: set[str] = set()
    for rel in changed:
        code, output = runner([graphify, "affected", rel, "--depth", "3"], root)
        if code == 0:
            found.update(m.group(1) for m in _AFFECTED_RE.finditer(output))
    return found


def _named_in_tests(root: Path, changed: list[str]) -> set[str]:
    """Test files that mention a changed file by name or module name (e.g. tests that run `finish.py`).

    Args:
        root: Project root directory.
        changed: Changed repo-relative paths.

    Returns:
        Repo-relative test paths.
    """
    # The file name (`finish.py`) or its stem as a whole word (`import finish` inside a string,
    # `agentctl.py finish`): tests reach framework scripts that way, not through imports.
    names = {n for c in changed if not c.startswith("tests/") for n in (Path(c).name, Path(c).stem) if len(n) > 2}
    found = set()
    tests = root / "tests"
    for test in tests.rglob("test_*.py") if tests.is_dir() and names else []:
        text = test.read_text(encoding="utf-8", errors="replace")
        if any(re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", text) for name in names):
            found.add(test.relative_to(root).as_posix())
    return found


def _as_module(rel: str) -> str | None:
    """`tests/test_a.py` → `tests.test_a` (None for anything that is not a test file).

    Args:
        rel: Repo-relative path.

    Returns:
        Dotted module name or None.
    """
    path = Path(rel)
    if path.parts[:1] != ("tests",) or not path.name.startswith("test_") or path.suffix != ".py":
        return None
    return ".".join(path.with_suffix("").parts)


def select_tests(root: Path, files: list[str], graphify: str | None = None, runner: Runner = _run) -> Selection:  # Refs: ISSUE-013
    """Choose the tests to run for the changed files.

    Args:
        root: Project root directory.
        files: Changed repo-relative paths.
        graphify: Path of graphify, or None when not installed.
        runner: Runs one command (replaced in tests).

    Returns:
        The selection; `modules=None` means run everything.
    """
    total = len(test_modules(root))
    core = sorted(f for f in files if f in CORE_FILES or f.startswith(CORE_PREFIXES))
    if core:
        return Selection(None, "full", f"改到框架核心或依賴設定（{', '.join(core[:3])}），跑全部測試", total)
    code = [f for f in files if Path(f).suffix in CODE_SUFFIXES and not f.startswith("tests/")]
    mode, users = "import", _import_users(root, code)
    if graphify and code and (root / "graphify-out" / "graph.json").is_file():
        via_graph = _graphify_users(root, code, graphify, runner)
        if via_graph is not None:
            mode, users = "graphify", users | via_graph
    named = _named_in_tests(root, files)
    selected = {m for m in map(_as_module, users | named | set(files)) if m}
    for rel in code:
        own = {m for m in map(_as_module, _import_users(root, [rel]) | _named_in_tests(root, [rel])) if m}
        if mode == "graphify":  # only set when graphify answered
            own |= {m for m in map(_as_module, users) if m}
        if not own:
            return Selection(None, "full", f"{rel} 找不到相關的測試，跑全部測試", total)
    modules = sorted(m for m in selected if (root / Path(*m.split("."))).with_suffix(".py").exists())
    label = {"graphify": "依 graphify", "import": "依 import"}[mode]
    logger.info("tests selected mode=%s count=%d total=%d", mode, len(modules), total)
    return Selection(modules, mode, f"{label}：{len(modules)}／{total} 個測試模組", total)
