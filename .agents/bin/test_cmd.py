#!/usr/bin/env python3
"""`agentctl test`: run the project's tests, or only those related to the current changes (SPEC-004 R3).

Purpose:
    Agents change a little and want to know quickly whether it broke anything. `--changed` picks the
    related tests (graphify when available, otherwise imports, plus tests naming the file) and falls
    back to the whole suite for framework-core changes or code no test can be traced to. Releases
    (`finish`) always run everything.

Usage:
    python3 scripts/agentctl.py test                 # whole suite
    python3 scripts/agentctl.py test --changed       # only the tests related to uncommitted changes
    python3 scripts/agentctl.py test --changed --json
"""
from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))
from messages import t  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_runner  # noqa: E402
import test_select  # noqa: E402
from project_config import load_config  # noqa: E402

logger = logging.getLogger(__name__)
FAILED_RE = re.compile(r"^(?:FAIL|ERROR): (\S+) \(([\w.]+)\)", re.M)


def command_for(base: str, modules: list[str] | None) -> str:
    """Turn the configured test command into one that runs only `modules`.

    Args:
        base: `[commands] test`, e.g. `uv run python -m unittest discover -s tests -t . -b`.
        modules: Dotted test modules, or None for the whole suite.

    Returns:
        The command to run.
    """
    if modules is None or "discover" not in base:
        return base
    flags = " -b" if re.search(r"\s-b\b", base) else ""
    return re.sub(r"discover\b.*$", " ".join(modules), base) + flags


def run_tests(changed: bool) -> dict:
    """Select and run the tests.

    Args:
        changed: Only the tests related to the uncommitted changes.

    Returns:
        `{"ok", "selected", "total", "mode", "reason", "failed", "seconds", "output"}`.
    """
    base, hints = check_runner.configured_command("test")
    if not base and hints:  # a test command is set but its tools are missing: nothing ran, so not a pass (ISSUE-068)
        return {"ok": False, "selected": 0, "total": 0, "mode": "none", "reason": t("tests.not_run", ROOT),
                "failed": [], "seconds": 0.0, "output": "\n".join(hints)}
    if not base:
        return {"ok": True, "selected": 0, "total": 0, "mode": "none", "reason": "未設定 [commands] test",
                "failed": [], "seconds": 0.0, "output": ""}
    total = len(test_select.test_modules(ROOT))
    selection = test_select.Selection(None, "full", "跑全部測試", total)
    if changed:
        selection = test_select.select_tests(ROOT, check_runner.changed_files(ROOT), graphify=shutil.which("graphify"))
    if selection.modules == []:
        return {"ok": True, "selected": 0, "total": total, "mode": selection.mode, "reason": "改到的檔案沒有相關測試",
                "failed": [], "seconds": 0.0, "output": ""}
    command = command_for(base, selection.modules)
    logger.info("tests start mode=%s command=%s", selection.mode, command)
    started = time.monotonic()
    res = subprocess.run(command, shell=True, cwd=ROOT, capture_output=True, text=True, check=False)
    seconds = round(time.monotonic() - started, 1)
    output = res.stdout + res.stderr
    failed = [f"{m.group(2)}.{m.group(1)}" for m in FAILED_RE.finditer(output)]
    logger.info("tests end code=%d seconds=%.1f failed=%d", res.returncode, seconds, len(failed))
    selected = total if selection.modules is None else len(selection.modules)
    return {"ok": res.returncode == 0, "selected": selected, "total": total, "mode": selection.mode,
            "reason": selection.reason, "failed": failed, "seconds": seconds, "output": output}


def project_python() -> list[str]:
    """The interpreter the project's tests need: `uv run python` when the test command uses uv (SPEC-011 R16).

    `python3` that started agentctl is often the system one, without the project's dependencies.

    Returns:
        Command prefix.
    """
    command = str(load_config(ROOT)["commands"].get("test", ""))
    return ["uv", "run", "python"] if command.startswith("uv run") else [sys.executable]


def parallel_jobs(asked: int, config: dict, cpus: int | None) -> int:
    """Decide how many test processes run at once (ROADMAP R-19).

    Args:
        asked: `--parallel N` (0 when not given).
        config: Project configuration; `[testing] parallel_jobs` overrides the default.
        cpus: CPU count (None when unknown).

    Returns:
        The process count: `--parallel N`, else the configured value, else the CPU count minus two (at least one).
    """
    configured = int(config.get("testing", {}).get("parallel_jobs", 0) or 0)
    return asked or configured or max(1, (cpus or 2) - 2)


COVERAGE_TOOL = "coverage==7.18.0"  # the same pin as CI (packs/ci_files.CI_TOOLS)


def coverage_commands(root: Path, data_dir: Path) -> list[list[str]]:
    """The commands CI runs for coverage: tests under coverage, combine, JSON report (ISSUE-077).

    Args:
        root: Project root.
        data_dir: Folder for the coverage data, outside the checkout (like `COVERAGE_FILE` in CI).

    Returns:
        Three commands; the template also measures its framework (`.agents`).
    """
    source = "src,.agents" if (root / "src" / "project_template").is_dir() else "src"
    tool = ["uv", "run", "--with", COVERAGE_TOOL, "coverage"]
    return [[*tool, "run", f"--source={source}", "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-b"],
            [*tool, "combine", "-q"], [*tool, "json", "-q", "-o", str(data_dir / "coverage.json")]]


def run_coverage(root: Path) -> int:
    """Run the tests the way CI does — under coverage, data outside the checkout — then the coverage gate.

    Args:
        root: Project root.

    Returns:
        0 when the tests and the gate pass, otherwise the failing step's exit code.
    """
    with tempfile.TemporaryDirectory(prefix="agentctl-coverage-") as tmp:
        env = {**os.environ, "COVERAGE_FILE": str(Path(tmp) / ".coverage")}
        logger.info("coverage run in %s", root)
        for command in coverage_commands(root, Path(tmp)):
            code = subprocess.run(command, cwd=root, env=env, check=False).returncode
            if code:
                return code
        gate = [sys.executable, str(FW / "bin" / "coverage_gate.py"), str(Path(tmp) / "coverage.json")]
        return subprocess.run(gate, cwd=root, check=False).returncode


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        0 when the tests pass, otherwise 1.
    """
    parser = argparse.ArgumentParser(description="執行測試（--changed 只跑和修改相關的測試）")
    parser.add_argument("--changed", action="store_true", help="只跑和尚未 commit 的修改相關的測試")
    parser.add_argument("--json", action="store_true", help="輸出 JSON")
    parser.add_argument("--verbose", action="store_true", help="成功時也印完整輸出")
    parser.add_argument("--parallel", nargs="?", type=int, const=0, default=None, metavar="N",
                        help="每個測試類別一個程序平行執行（N 預設 [testing] parallel_jobs，否則 CPU 數減 2；SPEC-011）")
    parser.add_argument("--coverage", action="store_true",
                        help="照 CI 的方式跑：覆蓋率模式（含子行程）加覆蓋率門檻，較慢（ISSUE-077）")
    args = parser.parse_args(argv)
    if args.coverage:
        return run_coverage(ROOT)
    if args.parallel is not None:
        jobs = ["--jobs", str(parallel_jobs(args.parallel, load_config(ROOT), os.cpu_count()))]
        return subprocess.run([*project_python(), str(FW / "bin" / "parallel_tests.py"), *jobs], cwd=ROOT, check=False).returncode
    result = run_tests(args.changed)
    if args.json:
        print(json.dumps({k: v for k, v in result.items() if k != "output"}, ensure_ascii=False))
        return 0 if result["ok"] else 1
    if not result["ok"] or args.verbose:
        print(result["output"].rstrip()[-6000:])
    mark = "✅ 測試通過" if result["ok"] else ("❌ 沒有執行測試" if result["mode"] == "none" else "❌ 測試失敗")
    failed = t("tests.failed_suffix", ROOT, count=len(result["failed"])) if result["failed"] else ""
    print(t("tests.result", ROOT, mark=mark, reason=result["reason"], seconds=result["seconds"], failed=failed))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
