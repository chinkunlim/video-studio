#!/usr/bin/env python3
"""Spec tracing: every acceptance scenario of a finished spec has a test (SPEC-003 R4.1, S13).

Purpose:
    Specs list scenarios as `- **S1（...）**` (or the older `- **場景 1（...）**`). Tests say which
    scenarios they cover with a tag anywhere in the test file, usually in the docstring:
        @spec SPEC-003 S7 S18        (ranges work too: @spec SPEC-003 S19-S24)
    A scenario marked `[Superseded by ADR-NNN]` or `[移至 SPEC-NNN]` on its line needs no test.
    Specs whose status is `Implemented` must be fully traced; at `module` scale and above a gap
    fails `agentctl check` (and so CI), at `feature` scale it is a suggestion. Specs that are still
    Draft/Approved only show their progress. Specs recorded in the scale baseline and unchanged
    since are suggestions too (R0.5).

    `--failing` runs `[commands] test` and lists only the scenarios whose tests fail, with the
    failing output and the `agentctl docs show SPEC-NNN Sx` command to read just that scenario
    (R8.20, S42): during implementation the failing tests are the specification to work from.

Usage:
    python3 .agents/bin/spec_trace.py                 # all specs
    python3 .agents/bin/spec_trace.py --failing       # run the tests; list failing scenarios only
    python3 .agents/bin/spec_trace.py --spec SPEC-003  # require this spec whatever its status
    python3 .agents/bin/spec_trace.py --json
"""
from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
import re
import sys
from typing import Any

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))

from messages import t  # noqa: E402
from project_config import load_config  # noqa: E402
import scale as sc  # noqa: E402

logger = logging.getLogger(__name__)
SCENARIO_RE = re.compile(r"^\s*[-*]\s+\*\*(?:S|場景\s*)(\d+)")
SUPERSEDED_RE = re.compile(r"\[(?:Superseded by ADR-\d{3}|移至 SPEC-\d{3}[^\]]*)\]")  # replaced, or moved to another spec
STATUS_RE = re.compile(r"\*\*狀態\*\*[：:]\s*(\w+)")
TAG_RE = re.compile(r"@spec\s+(SPEC-\d{3})((?:[\s,]+S\d+(?:\s*[-~～]\s*S?\d+)?)+)")
TEST_SUFFIXES = (".py", ".js", ".ts", ".mjs", ".tsx", ".go", ".rs")


def read_spec(path: Path) -> dict[str, Any]:
    """Scenarios and status of one spec file.

    Args:
        path: `docs/specs/NNN-*.md`.

    Returns:
        `{id, status, scenarios: [ids], superseded: [ids]}`.
    """
    text = path.read_text(encoding="utf-8")
    status = STATUS_RE.search(text)
    scenarios, superseded = [], []
    for line in text.splitlines():
        m = SCENARIO_RE.match(line)
        if m:
            (superseded if SUPERSEDED_RE.search(line) else scenarios).append(f"S{int(m.group(1))}")
    return {"id": f"SPEC-{path.name[:3]}", "path": path, "status": status.group(1) if status else "Draft",
            "scenarios": list(dict.fromkeys(scenarios)), "superseded": superseded}


def expand(ids: str) -> set[str]:
    """Turn `S1 S3-S5` (or `S3～5`) into scenario ids.

    Args:
        ids: The id part of an `@spec` tag.

    Returns:
        Scenario ids such as `{"S1", "S3", "S4", "S5"}`.
    """
    found: set[str] = set()
    for m in re.finditer(r"S(\d+)(?:\s*[-~～]\s*S?(\d+))?", ids):
        start, end = int(m.group(1)), int(m.group(2) or m.group(1))
        found.update(f"S{n}" for n in range(start, end + 1))
    return found


def traced(root: Path) -> dict[str, set[str]]:
    """Scenario ids each spec has tests for.

    Args:
        root: Project root.

    Returns:
        `SPEC-NNN` -> set of scenario ids.
    """
    tags: dict[str, set[str]] = {}
    for base in (root / "tests", root / "web", root / "gas", root / "mobile"):
        for path in base.rglob("*") if base.is_dir() else []:
            if path.suffix in TEST_SUFFIXES and "node_modules" not in path.parts:
                for m in TAG_RE.finditer(path.read_text(encoding="utf-8", errors="ignore")):
                    tags.setdefault(m.group(1), set()).update(expand(m.group(2)))
    return tags


def evaluate(root: Path, required: set[str]) -> list[dict[str, Any]]:
    """Compare every spec with the tags.

    Args:
        root: Project root.
        required: Spec ids to require whatever their status.

    Returns:
        One dict per spec: `id`, `status`, `missing`, `covered`, `total`, `required`, `grandfathered`.
    """
    tags = traced(root)
    results = []
    for path in sorted((root / "docs" / "specs").glob("[0-9][0-9][0-9]-*.md")):
        spec = read_spec(path)
        if not spec["scenarios"]:
            continue
        have = tags.get(spec["id"], set())
        rel = path.relative_to(root).as_posix()
        results.append({
            "id": spec["id"], "status": spec["status"], "total": len(spec["scenarios"]),
            "missing": [s for s in spec["scenarios"] if s not in have],
            "covered": len([s for s in spec["scenarios"] if s in have]),
            "required": spec["status"] == "Implemented" or spec["id"] in required,
            "grandfathered": sc.is_pre_baseline(root, rel),
        })
    return results


FAIL_RE = re.compile(r"^(?:FAIL|ERROR): (\w+) \(([\w.]+)\)", re.M)
PYTEST_FAIL_RE = re.compile(r"^FAILED ([\w/.-]+\.py)::(?:\w+::)?(\w+)", re.M)


def test_tags(path: Path, name: str) -> list[tuple[str, set[str]]]:
    """`@spec` tags in one test function's docstring.

    Args:
        path: Test file.
        name: Test function name.

    Returns:
        `(SPEC-NNN, scenario ids)` pairs.
    """
    import ast

    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            doc = ast.get_docstring(node) or ""
            return [(m.group(1), expand(m.group(2))) for m in TAG_RE.finditer(doc)]
    return []


def failing_scenarios(root: Path, output: str) -> dict[tuple[str, str], list[str]]:
    """Map failing tests in a unittest/pytest output to the scenarios they cover.

    Args:
        root: Project root.
        output: Combined test output.

    Returns:
        `(SPEC-NNN, Sx)` -> failing test names.
    """
    failed: list[tuple[Path, str]] = []
    for name, dotted in FAIL_RE.findall(output):
        parts = dotted.split(".")  # module[.Class][.method]; keep the longest prefix that is a file
        files = [root / ("/".join(parts[:i]) + ".py") for i in range(len(parts), 0, -1)]
        failed.append((next((f for f in files if f.is_file()), files[-1]), name))
    failed += [(root / rel, name) for rel, name in PYTEST_FAIL_RE.findall(output)]
    scenarios: dict[tuple[str, str], list[str]] = {}
    for path, name in failed:
        for spec, ids in test_tags(path, name) if path.is_file() else []:
            for sid in sorted(ids, key=lambda s: int(s[1:])):
                scenarios.setdefault((spec, sid), []).append(name)
    return scenarios


def report_failing(root: Path) -> int:
    """Run the tests and print only the failing scenarios (S42).

    Args:
        root: Project root.

    Returns:
        1 when a test fails, else 0.
    """
    import subprocess

    command = str(load_config(root).get("commands", {}).get("test", "")).strip()
    if not command:
        print(t('spec_trace.no_test_command', ROOT))
        return 0
    res = subprocess.run(command, cwd=root, shell=True, capture_output=True, text=True, check=False)
    output = res.stdout + res.stderr
    if res.returncode == 0:
        print(t('spec_trace.all_pass', ROOT))
        return 0
    scenarios = failing_scenarios(root, output)
    for (spec, sid), tests in sorted(scenarios.items()):
        print(t('spec_trace.failing', ROOT, spec=spec, sid=sid, detail=', '.join(tests), doc_spec=spec, doc_scenario=sid))
    if not scenarios:
        print(t('spec_trace.untagged_failures', ROOT))
    blocks = re.split(r"^=+$", output, flags=re.M)
    print("\n--- 失敗測試的輸出 ---\n" + "\n".join(b.strip() for b in blocks if re.search(r"^(FAIL|ERROR):|Traceback", b, re.M))[:4000])
    return 1


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        1 when a required spec has untested scenarios at module scale or above, else 0.
    """
    parser = argparse.ArgumentParser(description="規格追蹤：每個驗收場景都有 @spec 標註的測試")
    parser.add_argument("--spec", action="append", default=[], help="不論狀態都要求這份規格（可重複）")
    parser.add_argument("--json", action="store_true", help="輸出 JSON")
    parser.add_argument("--failing", action="store_true", help="執行測試，只列出未通過的驗收場景與失敗輸出")
    args = parser.parse_args(argv)
    if args.failing:
        return report_failing(ROOT)
    config = load_config(ROOT)
    blocking = sc.rank(sc.project_scale(config)) >= sc.rank("module")
    results = evaluate(ROOT, set(args.spec))
    failing = [r for r in results if r["missing"] and r["required"] and blocking and not r["grandfathered"]]
    if args.json:
        print(json.dumps({"passed": not failing, "specs": results}, ensure_ascii=False, indent=2))
        return 1 if failing else 0
    errors = 0
    for r in results:
        head = f"{r['id']}（{r['status']}）：{r['covered']}/{r['total']} 個場景有測試"
        if not r["missing"]:
            print(f"✅ {head}")
        elif r in failing:
            errors += 1
            print(f"❌ [RULE-TEST-023] {head}；缺：{', '.join(r['missing'])}。修正：在測試加 `@spec {r['id']} {r['missing'][0]}`，"
                  f"或在規格該場景加 [Superseded by ADR-NNN]")
        else:
            why = "基準前的規格" if r["grandfathered"] and r["required"] else ("feature 級只提醒" if r["required"] else "尚未 Implemented")
            print(t('spec_trace.missing', ROOT, head=head, why=why, missing=', '.join(r['missing'][:12]), more=' …' if len(r['missing']) > 12 else ''))
    logger.info("spec trace errors=%d", errors)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
