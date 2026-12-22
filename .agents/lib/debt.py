"""Technical-debt ceilings that only go down (SPEC-003 R6.3, RULE-CODE-037).

Purpose:
    Counts three kinds of debt in the project's Python source (tests excluded):
      mixins            classes named `*Mixin` or inheriting from one
      broad_excepts     bare `except:` and `except Exception` / `BaseException`
      untyped_functions functions missing a return or parameter annotation
    `[quality.ceilings]` in `.agents/project.toml` holds the allowed maximum of each. A count above
    its ceiling, or a ceiling raised compared with the last commit, is an error; a count below its
    ceiling asks to lower the ceiling, so the numbers can only go down.
"""
from __future__ import annotations

import ast
import logging
from pathlib import Path
import subprocess
from typing import Any

logger = logging.getLogger(__name__)
KINDS = ("mixins", "broad_excepts", "untyped_functions")
BROAD = {"Exception", "BaseException"}


def _is_untyped(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether a function lacks a return or parameter annotation (self / cls excepted).

    Args:
        node: Function definition.

    Returns:
        True when an annotation is missing.
    """
    params = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
    params = [p for p in params if p.arg not in ("self", "cls")]
    params += [p for p in (node.args.vararg, node.args.kwarg) if p is not None]
    return node.returns is None or any(p.annotation is None for p in params)


def count_file(text: str) -> dict[str, int]:
    """Debt counts of one Python source.

    Args:
        text: Python source.

    Returns:
        Kind -> count (all zero when the file does not parse).
    """
    counts = dict.fromkeys(KINDS, 0)
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return counts
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            bases = [b.id if isinstance(b, ast.Name) else getattr(b, "attr", "") for b in node.bases]
            if node.name.endswith("Mixin") or any(b.endswith("Mixin") for b in bases):
                counts["mixins"] += 1
        elif isinstance(node, ast.ExceptHandler):
            caught = node.type
            if caught is None or (isinstance(caught, ast.Name) and caught.id in BROAD):
                counts["broad_excepts"] += 1
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_untyped(node):
            counts["untyped_functions"] += 1
    return counts


def count_project(root: Path, source_dirs: list[Path]) -> dict[str, int]:
    """Debt counts over every Python file in the source folders.

    Args:
        root: Project root.
        source_dirs: Folders to scan (tests are skipped).

    Returns:
        Kind -> total count.
    """
    totals = dict.fromkeys(KINDS, 0)
    for folder in source_dirs:
        for path in sorted(folder.rglob("*.py")) if folder.is_dir() else []:
            rel = path.relative_to(root).as_posix()
            if "/tests/" in f"/{rel}" or "__pycache__" in rel:
                continue
            for kind, n in count_file(path.read_text(encoding="utf-8", errors="replace")).items():
                totals[kind] += n
    return totals


def committed_ceilings(root: Path) -> dict[str, int]:
    """Ceilings in the last commit's `.agents/project.toml`.

    Args:
        root: Project root.

    Returns:
        Kind -> ceiling ({} when there is no commit or no ceilings).
    """
    res = subprocess.run(["git", "show", "HEAD:.agents/project.toml"], cwd=root, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        return {}
    from project_config import parse_toml

    try:
        data: dict[str, Any] = parse_toml(res.stdout)
    except ValueError:
        return {}
    return {k: int(v) for k, v in data.get("quality", {}).get("ceilings", {}).items() if k in KINDS}


def findings(root: Path, ceilings: dict[str, Any], counts: dict[str, int]) -> list[tuple[str, str]]:
    """Compare counts with the ceilings and with the last commit.

    Args:
        root: Project root.
        ceilings: `[quality.ceilings]` of the working copy.
        counts: Output of `count_project()`.

    Returns:
        `(severity, message)` pairs: CRITICAL for over-ceiling or raised ceilings, IMPORTANT to lower one.
    """
    out: list[tuple[str, str]] = []
    before = committed_ceilings(root)
    for kind in KINDS:
        if kind not in ceilings:
            continue
        cap, now = int(ceilings[kind]), counts.get(kind, 0)
        if kind in before and cap > before[kind]:
            out.append(("CRITICAL", f"[Debt] `{kind}` 上限從 {before[kind]} 調高到 {cap}：上限只能往下調。"))
        if now > cap:
            out.append(("CRITICAL", f"[Debt] `{kind}` 有 {now} 個，超過上限 {cap}：改用組合／具體的例外類型／補型別。"))
        elif now < cap:
            out.append(("IMPORTANT", f"[Debt] `{kind}` 已降到 {now} 個：把 [quality.ceilings] {kind} 從 {cap} 調低到 {now}。"))
    logger.debug("debt counts=%s ceilings=%s", counts, ceilings)
    return out
