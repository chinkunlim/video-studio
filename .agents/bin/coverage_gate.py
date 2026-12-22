#!/usr/bin/env python3
"""Coverage gate: overall minimum plus per-module minimums (SPEC-003 R3.4, feedback F4).

Purpose:
    CI runs the tests under `coverage` and writes `coverage.json`; this script compares it with
    `[testing] coverage_min` (whole project, percent) and `[testing.coverage_modules]`
    (path prefix -> percent) in `.agents/project.toml`. A minimum of 0 only reports the number.
    Raise the numbers as tests grow; lowering them needs a reason in the commit (like any rule).

Usage:
    uv run --with coverage coverage json -q -o coverage.json
    python3 .agents/bin/coverage_gate.py coverage.json
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import sys

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))

from project_config import load_config  # noqa: E402

logger = logging.getLogger(__name__)


def percent(covered: int, total: int) -> float:
    """Coverage percentage.

    Args:
        covered: Covered statements.
        total: All statements.

    Returns:
        Percentage (100 when there is nothing to cover).
    """
    return 100.0 if total == 0 else 100.0 * covered / total


def module_coverage(files: dict, prefix: str) -> tuple[float, int]:
    """Combined coverage of the files under one path prefix.

    Args:
        files: `files` section of `coverage.json`.
        prefix: Repo-relative folder or file, e.g. `src/app/services`.

    Returns:
        `(percent, number_of_files)`.
    """
    chosen = [v["summary"] for k, v in files.items() if Path(k).as_posix().startswith(prefix.rstrip("/"))]
    covered = sum(s["covered_lines"] for s in chosen)
    total = sum(s["num_statements"] for s in chosen)
    return percent(covered, total), len(chosen)


def evaluate(report: dict, testing: dict) -> list[tuple[bool, str]]:
    """Compare a coverage report with the configured minimums.

    Args:
        report: Parsed `coverage.json`.
        testing: `[testing]` section of the project config.

    Returns:
        `(passed, message)` pairs, the overall line first.
    """
    totals = report.get("totals", {})
    overall = float(totals.get("percent_covered", 0.0))
    floor = float(testing.get("coverage_min", 0) or 0)
    results = [(overall >= floor, f"整體覆蓋率 {overall:.1f}%（下限 {floor:g}%）")]
    for prefix, minimum in sorted((testing.get("coverage_modules") or {}).items()):
        value, count = module_coverage(report.get("files", {}), prefix)
        ok = count > 0 and value >= float(minimum)
        results.append((ok, f"{prefix}：{value:.1f}%（下限 {float(minimum):g}%，{count} 個檔案）" if count else f"{prefix}：找不到檔案"))
    return results


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: `[coverage.json]`; defaults to `sys.argv[1:]`.

    Returns:
        1 when a minimum is not met, else 0.
    """
    args = sys.argv[1:] if argv is None else argv
    path = Path(args[0] if args else "coverage.json")
    if not path.is_file():
        print(f"❌ 找不到 {path}：先執行 `uv run --with coverage coverage json -q -o {path}`")
        return 1
    results = evaluate(json.loads(path.read_text(encoding="utf-8")), load_config(ROOT).get("testing", {}))
    for ok, message in results:
        print(f"{'✅' if ok else '❌'} {message}")
    failed = [m for ok, m in results if not ok]
    if failed:
        print("修正：補上測試讓覆蓋率回到下限以上；下限在 .agents/project.toml 的 [testing]。")
    logger.info("coverage gate failed=%d", len(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
