#!/usr/bin/env python3
"""Feature inventory: list what the program offers and whether a test mentions it (SPEC-003 R3.5, B11).

Purpose:
    Before a release of a `system`-scale project, review every feature the user can reach.
    This scans the source for
      - HTTP routes  (`@app.get("/x")`, `@router.post(...)`, FastAPI / Flask style decorators),
      - MCP tools    (functions decorated with `@<server>.tool`),
      - CLI commands (`add_parser("name"`) and entry-point scripts with `def main(`),
    and writes `docs/architecture/FEATURES.md` with a "測試" column (✅ when the name appears
    in `tests/`). `--check` fails when the file is out of date, so `agentctl finish` can require
    an up-to-date inventory (the pre-release feature review).

Usage:
    python3 scripts/agentctl.py inventory           # write docs/architecture/FEATURES.md
    python3 scripts/agentctl.py inventory --check   # exit 1 when it is out of date
"""
from __future__ import annotations

import argparse
import ast
import logging
import os
import re
import sys
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))
from messages import t  # noqa: E402

from project_config import load_config, source_dirs  # noqa: E402

logger = logging.getLogger(__name__)
OUTPUT = Path("docs") / "architecture" / "FEATURES.md"
ROUTE_RE = re.compile(r"""@\w+\.(get|post|put|patch|delete|head)\(\s*["']([^"']+)["']""")
TOOL_RE = re.compile(r"@\w+\.tool\b[^\n]*\n(?:\s*@[^\n]*\n)*\s*(?:async\s+)?def\s+(\w+)")
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head"}
CLI_RE = re.compile(r"""add_parser\(\s*["']([\w-]+)["']""")


def _ast_rows(tree: ast.AST, rel: str) -> list[tuple[str, str, str]]:
    """Routes, MCP tools and CLI commands declared in real code (text inside strings is ignored).

    Args:
        tree: Parsed module.
        rel: Repo-relative path for the table.

    Returns:
        `(kind, name, location)` rows.
    """
    rows = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for deco in node.decorator_list:
                call = deco if isinstance(deco, ast.Call) else None
                attr = (call.func if call else deco)
                if not isinstance(attr, ast.Attribute):
                    continue
                if attr.attr in HTTP_METHODS and call and call.args and isinstance(call.args[0], ast.Constant):
                    rows.append(("HTTP", f"{attr.attr.upper()} {call.args[0].value}", rel))
                elif attr.attr == "tool":
                    rows.append(("MCP", node.name, rel))
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_parser"
              and node.args and isinstance(node.args[0], ast.Constant)):
            rows.append(("CLI", str(node.args[0].value), rel))
    return rows


def scan_file(path: Path, rel: str) -> list[tuple[str, str, str]]:
    """Features declared in one source file.

    Args:
        path: File to read.
        rel: Repo-relative path for the table.

    Returns:
        `(kind, name, location)` rows.
    """
    text = path.read_text(encoding="utf-8", errors="ignore")
    try:
        rows = _ast_rows(ast.parse(text), rel)
    except SyntaxError:
        rows = [("HTTP", f"{m.group(1).upper()} {m.group(2)}", rel) for m in ROUTE_RE.finditer(text)]
        rows += [("MCP", m.group(1), rel) for m in TOOL_RE.finditer(text)]
        rows += [("CLI", m.group(1), rel) for m in CLI_RE.finditer(text)]
    if "/entrypoints/" in f"/{rel}" and re.search(r"^def main\(", text, re.M) and not any(r[0] == "CLI" for r in rows):
        rows.append(("CLI", path.stem, rel))
    return rows


def mentioned(key: str, tests_text: str) -> bool:
    """Whether a test mentions a feature, matching route parameters against concrete URLs (TASK-015 T4).

    A route such as `/{name}.js` counts as tested when a test calls `/app.js`; `{param}` matches one
    path segment (or an f-string `{...}`). Other names (MCP tools, CLI commands) must appear as written.

    Args:
        key: Route path, tool name or command name.
        tests_text: All test files joined.

    Returns:
        True when the feature is mentioned.
    """
    if key in tests_text:
        return True
    if "{" not in key or not key.startswith("/"):
        return False
    parts = re.split(r"\{[^}/]+\}", key)
    pattern = r"(?:\{[^}/]*\}|[^/\"'\s{}]+)".join(re.escape(part) for part in parts)
    return re.search(rf"[\"']{pattern}[\"']", tests_text) is not None


def collect(root: Path) -> list[tuple[str, str, str, bool]]:
    """Every feature in the source, with whether a test mentions it.

    Args:
        root: Project root.

    Returns:
        Sorted `(kind, name, location, tested)` rows.
    """
    tests_text = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in (root / "tests").rglob("*.py")) \
        if (root / "tests").is_dir() else ""
    rows = []
    for folder in source_dirs(root, load_config(root)):
        for path in sorted(folder.rglob("*.py")):
            rel = path.relative_to(root).as_posix()
            for kind, name, loc in scan_file(path, rel):
                key = name.split(" ", 1)[-1]
                rows.append((kind, name, loc, mentioned(key, tests_text)))
    return sorted(set(rows))


def render(rows: list[tuple[str, str, str, bool]]) -> str:
    """Markdown for FEATURES.md.

    Args:
        rows: Output of `collect()`.

    Returns:
        Document text.
    """
    lines = [
        "# 功能盤點（自動產生，請勿手改）",
        "",
        "> 由 `agentctl inventory` 產生（SPEC-003 R3.5）。發版前逐項確認：還需要嗎？有測試嗎？說明文件寫了嗎？",
        "> 「測試」欄是名稱有沒有出現在 `tests/`，只是提示，不代表行為都測到了。",
        "",
        "| 類型 | 名稱 | 位置 | 測試 |",
        "|---|---|---|---|",
    ]
    lines += [f"| {k} | `{n}` | `{loc}` | {'✅' if t else '❌'} |" for k, n, loc, t in rows]
    untested = sum(1 for *_x, t in rows if not t)
    lines += ["", f"共 {len(rows)} 項，{untested} 項在測試中找不到名稱。", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        1 when `--check` finds the file out of date, else 0.
    """
    parser = argparse.ArgumentParser(description="功能盤點：產生 docs/architecture/FEATURES.md")
    parser.add_argument("--check", action="store_true", help="只比對，過時就回傳 1")
    args = parser.parse_args(argv)
    text = render(collect(ROOT))
    target = ROOT / OUTPUT
    if args.check:
        current = target.read_text(encoding="utf-8") if target.is_file() else ""
        if current != text:
            print(t('inventory.stale', ROOT, output=OUTPUT))
            return 1
        print(t('inventory.current', ROOT, output=OUTPUT))
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    logger.info("inventory written: %s", target)
    print(t('inventory.written', ROOT, output=OUTPUT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
