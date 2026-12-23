#!/usr/bin/env python3
"""Run a unittest suite class by class in parallel and report like one run (SPEC-011 R16).

Purpose:
    The template's full suite took 7–12 minutes in one process, and a release runs it again in a
    clean checkout. Test classes are independent (each builds its own temporary projects), so
    they run in a pool of processes; the result is one summary with only the failures printed.

Usage:
    python3 .agents/bin/parallel_tests.py                 # tests/ from the project root, one job per CPU
    python3 .agents/bin/parallel_tests.py --jobs 4 --start tests --top .
    python3 scripts/agentctl.py test --parallel 4
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))  # framework library (messages)
from messages import t  # noqa: E402

logger = logging.getLogger(__name__)
RAN_RE = re.compile(r"^Ran (\d+) tests? in", re.M)
SKIP_RE = re.compile(r"skipped=(\d+)")


@dataclass(frozen=True)
class UnitResult:
    """Outcome of one test class.

    Attributes:
        unit: `module.Class` id.
        code: Exit code of its process.
        ran: Tests run.
        skipped: Tests skipped.
        seconds: Wall time.
        output: Combined output (printed only on failure).
    """

    unit: str
    code: int
    ran: int
    skipped: int
    seconds: float
    output: str


def units(start: str, top: str) -> list[str]:
    """Collect the `module.Class` ids of a suite, largest classes first (better packing).

    Args:
        start: Start folder for discovery.
        top: Top-level folder (import root).

    Returns:
        Unit ids.

    Raises:
        RuntimeError: When a test module fails to import.
    """
    suite = unittest.defaultTestLoader.discover(start, top_level_dir=top)
    counts: dict[str, int] = {}

    def walk(item: unittest.TestSuite | unittest.TestCase) -> None:
        """Count test cases per class.

        Args:
            item: A suite or a test case.

        Raises:
            RuntimeError: When a test module cannot be loaded.
        """
        if isinstance(item, unittest.TestSuite):
            for child in item:
                walk(child)
            return
        test_id = item.id()
        if test_id.startswith("unittest.loader._FailedTest"):
            raise RuntimeError(f"無法載入測試：{test_id}")
        counts[test_id.rsplit(".", 1)[0]] = counts.get(test_id.rsplit(".", 1)[0], 0) + 1

    walk(suite)
    return sorted(counts, key=lambda unit: -counts[unit])


def run_unit(unit: str, cwd: Path) -> UnitResult:
    """Run one test class in its own interpreter.

    Args:
        unit: `module.Class` id.
        cwd: Project root.

    Returns:
        Its result.
    """
    started = time.monotonic()
    res = subprocess.run([sys.executable, "-m", "unittest", "-b", unit], cwd=cwd, capture_output=True, text=True, check=False)
    output = res.stdout + res.stderr
    ran = int(m.group(1)) if (m := RAN_RE.search(output)) else 0
    skipped = int(m.group(1)) if (m := SKIP_RE.search(output)) else 0
    return UnitResult(unit, res.returncode, ran, skipped, time.monotonic() - started, output)


def run_all(found: list[str], jobs: int, cwd: Path) -> list[UnitResult]:
    """Run every unit in a pool, printing a progress line every 30 seconds.

    Args:
        found: Unit ids.
        jobs: Parallel processes.
        cwd: Project root.

    Returns:
        Results in completion order.
    """
    results: list[UnitResult] = []
    last = time.monotonic()
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = [pool.submit(run_unit, unit, cwd) for unit in found]
        for future in as_completed(futures):
            results.append(future.result())
            if time.monotonic() - last >= 30:
                print(t('tests.progress', results_count=len(results), found_count=len(found)), flush=True)
                last = time.monotonic()
    return results


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        0 when every class passed, 1 otherwise.
    """
    parser = argparse.ArgumentParser(description="平行執行 unittest（每個測試類別一個程序），結果彙總成一份")
    parser.add_argument("--jobs", type=int, default=0, help="同時幾個程序（預設：CPU 數減 2，至少 1）")
    parser.add_argument("--start", default="tests", help="探索的起始資料夾")
    parser.add_argument("--top", default=".", help="import 的根目錄")
    args = parser.parse_args(argv)
    cwd = Path.cwd()
    sys.path.insert(0, str(cwd / args.top))
    try:
        found = units(args.start, args.top)
    except (RuntimeError, ImportError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1
    jobs = args.jobs or max(1, (os.cpu_count() or 2) - 2)  # leave two CPUs for the editor and agents (R-19)
    started = time.monotonic()
    results = run_all(found, jobs, cwd)
    failed = [r for r in results if r.code != 0]
    for result in failed:
        print(t('tests.unit_failed', unit=result.unit, seconds=result.seconds, output=result.output[-4000:].rstrip()))
    ran, skipped = sum(r.ran for r in results), sum(r.skipped for r in results)
    print(f"\nRan {ran} tests in {time.monotonic() - started:.1f}s ({len(found)} classes, {jobs} jobs)")
    print("OK" + (f" (skipped={skipped})" if skipped else "") if not failed else f"FAILED ({len(failed)} classes failed)")
    logger.info("parallel tests ran=%s failed_classes=%s", ran, len(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
