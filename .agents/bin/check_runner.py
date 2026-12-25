#!/usr/bin/env python3
"""Run the quality gates for `agentctl check` with compact output (SPEC-003 R8.12, R8.17, R8.18, R8.25).

Usage:
    python3 scripts/agentctl.py check [--verbose] [--json] [--changed] [--tests] [--no-cache] [--evals]

Behaviour:
    - Each gate prints one line when it passes; its full output only when it fails (`--verbose`: always).
    - `--json`: one JSON document with every gate's name, exit code and (for failures) output.
    - `--changed`: code-review-guard only reviews files in the git diff (plus new files);
      `agentctl check` without it, `finish` and CI always run the full review.
    - `--tests`: also run `[commands] test`. The result is cached in `DATA_DIR/cache/` by a hash of
      the source, tests and lock files; an unchanged tree reuses the last pass. `--no-cache` forces a run.
      With `--changed --tests` (Python projects) only test modules that mention a changed module run.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
SCRIPTS = FW / "bin"
SKILLS = ROOT / ".agents" / "skills"
sys.path.insert(0, str(FW / "lib"))

from messages import t  # noqa: E402
from project_config import load_config, venv_moved  # noqa: E402

logger = logging.getLogger(__name__)
CACHE_SOURCES = ("src", "tests", "scripts", ".agents/bin", ".agents/lib", "pyproject.toml", "uv.lock",
                 "package.json", "pnpm-lock.yaml", ".agents/project.toml")


@dataclass
class GateResult:
    """Outcome of one gate.

    Attributes:
        name: Gate name shown to the user.
        returncode: Exit code (0 = passed).
        summary: One line on success; the captured output on failure or with verbose.
        skipped: Nothing ran because its tools are missing (no `.venv` yet): not a pass (ISSUE-068).
    """

    name: str
    returncode: int
    summary: str
    skipped: bool = False



def warnings_fail() -> bool:
    """Whether `[quality] warnings_fail` makes IMPORTANT warnings fail `agentctl check`.

    Returns:
        The setting; False when it is missing (existing projects keep their behaviour).
    """
    sys.path.insert(0, str(FW / "lib"))
    from project_config import load_config  # noqa: E402

    return bool(load_config(ROOT).get("quality", {}).get("warnings_fail", False))

def run_gate(name: str, cmd: list[str] | str, cwd: Path, verbose: bool) -> GateResult:
    """Run one gate and keep its output only when it matters.

    Args:
        name: Gate name.
        cmd: Command list, or a shell string.
        cwd: Working directory.
        verbose: Keep the full output even on success.

    Returns:
        The gate result.
    """
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, shell=isinstance(cmd, str), check=False)
    output = (res.stdout + res.stderr).strip()
    hints = "\n".join(ln for ln in output.splitlines() if ln.startswith(("ℹ️", "⚠️")))
    if res.returncode == 0 and not verbose:
        summary = f"✅ {name}" + (f"\n{hints}" if hints else "")
    else:
        summary = f"{'✅' if res.returncode == 0 else '❌'} {name}\n{output}".rstrip()
    return GateResult(name, res.returncode, summary)


def split_commands(command: str) -> list[str]:
    """Split a shell command on top-level `&&` (parenthesised sub-shells stay whole).

    Args:
        command: Command such as `uv run mypy && (cd mobile && pnpm exec tsc --noEmit)`.

    Returns:
        The parts, stripped.
    """
    parts, depth, current = [], 0, ""
    i = 0
    while i < len(command):
        ch = command[i]
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if depth == 0 and command.startswith("&&", i):
            parts.append(current.strip())
            current, i = "", i + 2
            continue
        current += ch
        i += 1
    return [p for p in [*parts, current.strip()] if p]


def missing_tool_hint(part: str) -> str:
    """Tell why one command part cannot run yet (its project-local tools are not installed).

    Args:
        part: One part from `split_commands()`.

    Returns:
        A hint, or an empty string when the part can run.
    """
    if "uv run" in part and not (ROOT / ".venv").exists():
        return "尚未建立 .venv"
    if "uv run" in part and venv_moved(ROOT):
        return "專案資料夾移動過，.venv 要重建（python3 scripts/agentctl.py doctor --fix）"
    folder = re.match(r"\(\s*cd\s+(\S+)\s*&&\s*pnpm\s", part)
    if folder and not (ROOT / folder.group(1) / "node_modules").exists():
        return f"尚未安裝 {folder.group(1)}/node_modules"
    return ""


def configured_command(name: str) -> tuple[str, list[str]]:
    """Build the runnable part of a `[commands]` entry, skipping parts whose tools are missing.

    Args:
        name: Key under `[commands]` (`lint`, `typecheck`, `dbcheck`, `evals`, `test`).

    Returns:
        `(command, hints)`: the joined runnable command (empty when nothing can run) and skip hints.
    """
    command = str(load_config(ROOT)["commands"].get(name, "")).strip()
    runnable, hints = [], []
    for part in split_commands(command):
        hint = missing_tool_hint(part)
        if hint:
            fix = "" if "doctor --fix" in hint else "（先執行 python3 scripts/agentctl.py setup --install）"
            hints.append(f"ℹ️ 略過 {name}（{part}）：{hint}{fix}")
        else:
            runnable.append(part)
    return " && ".join(runnable), hints


def changed_files(root: Path) -> list[str]:
    """List repo-relative files changed against HEAD, plus untracked files.

    Args:
        root: Project root directory.

    Returns:
        Sorted POSIX paths.
    """
    diff = subprocess.run(["git", "diff", "HEAD", "--name-only"], cwd=root, capture_output=True, text=True).stdout
    new = subprocess.run(["git", "ls-files", "--others", "--exclude-standard"], cwd=root, capture_output=True, text=True).stdout
    return sorted({ln.strip() for ln in (diff + new).splitlines() if ln.strip()})


def cache_key(root: Path) -> str:
    """Hash the source, tests and lock files that decide the test result.

    Args:
        root: Project root directory.

    Returns:
        Hex digest; any edit to a tracked source file changes it.
    """
    digest = hashlib.sha256()
    for rel in CACHE_SOURCES:
        base = root / rel
        paths = [base] if base.is_file() else sorted(p for p in base.rglob("*") if p.is_file()) if base.is_dir() else []
        for path in paths:
            if "__pycache__" in path.parts:
                continue
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def _cache_file(root: Path, data_dir: Path | None) -> Path | None:
    """Locate the test-result cache file.

    Args:
        root: Project root directory.
        data_dir: DATA_DIR override (tests); defaults to the environment / `.env`.

    Returns:
        Cache file path, or None when DATA_DIR is unknown.
    """
    if data_dir is None:
        from rule_registry import hits_file  # noqa: E402  (shares the DATA_DIR lookup)

        hits = hits_file(root)
        data_dir = hits.parent.parent if hits else None
    return (data_dir / "cache" / f"tests-{root.name}.json") if data_dir else None


def cache_hit(root: Path, key: str, data_dir: Path | None = None) -> bool:
    """Tell whether the last passing test run had the same cache key.

    Args:
        root: Project root directory.
        key: Output of `cache_key()`.
        data_dir: DATA_DIR override.

    Returns:
        True when the cached pass can be reused.
    """
    path = _cache_file(root, data_dir)
    try:
        return bool(path and json.loads(path.read_text(encoding="utf-8")).get("key") == key)
    except (OSError, ValueError):
        return False


def store_pass(root: Path, key: str, data_dir: Path | None = None) -> None:
    """Remember a passing test run.

    Args:
        root: Project root directory.
        key: Output of `cache_key()`.
        data_dir: DATA_DIR override.
    """
    path = _cache_file(root, data_dir)
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"key": key}), encoding="utf-8")


def test_gate(args: argparse.Namespace, files: list[str]) -> GateResult:
    """Run (or reuse) the project's tests.

    Args:
        args: Parsed options (`changed`, `quick`, `no_cache`, `verbose`). `--quick` runs
            `[commands] test_quick`, or the tests related to the changed files when it is empty.
        files: Changed files (used with `--changed`).

    Returns:
        The gate result.
    """
    quick, _quick_hints = configured_command("test_quick") if args.quick else ("", [])
    if quick:  # the project's fast subset (SPEC-003 R3.4); never cached, never replaces the full run in CI
        return run_gate("tests (--quick)", quick, ROOT, args.verbose)
    command, hints = configured_command("test")
    if not command:
        return GateResult("tests", 0, "\n".join(["ℹ️ 未設定或無法執行 [commands] test", *hints]), skipped=bool(hints))
    if args.changed or args.quick:  # same selection as `agentctl test --changed` (SPEC-004 R3.1)
        import shutil

        import test_select

        selection = test_select.select_tests(ROOT, files, graphify=shutil.which("graphify"))
        if selection.modules == []:
            return GateResult("tests (--changed)", 0, "✅ tests (--changed)：改到的檔案沒有相關測試")
        if selection.modules is not None and "discover" in command:
            command = re.sub(r"discover\b.*$", " ".join(selection.modules), command)
        return run_gate(f"tests (--changed，{selection.reason})", command, ROOT, args.verbose)
    key = cache_key(ROOT)
    if not args.no_cache and cache_hit(ROOT, key):
        return GateResult("tests", 0, "✅ tests（沿用快取：程式與測試自上次通過後沒有變更）")
    result = run_gate("tests", command, ROOT, args.verbose)
    if result.returncode == 0:
        store_pass(ROOT, key)
    return result


def build_gates(args: argparse.Namespace, files: list[str]) -> list[tuple[str, list[str] | str]]:
    """List the gates to run, in order.

    Args:
        args: Parsed options.
        files: Changed files (for `--changed`).

    Returns:
        `(name, command)` pairs.
    """
    py = sys.executable
    guard = [py, str(SKILLS / "code-review-guard" / "scripts" / "review_guard.py"), str(ROOT)]
    if warnings_fail():  # RULE-CORE-015: warnings are fixed now, so they fail the gate (SPEC-007 R1.2)
        guard.append("--strict")
    if args.changed:
        guard += ["--files", *files] if files else ["--files"]
    gates: list[tuple[str, list[str] | str]] = [
        ("code-review-guard", guard),
        ("tree", [py, str(SCRIPTS / "update_tree.py")]),
        ("graph", [py, str(SCRIPTS / "build_graph.py")]),
    ]
    docs_tool = SCRIPTS / "docs_tool.py"
    if docs_tool.exists():
        gates.append(("docs lint", [py, str(docs_tool), "lint"]))
    if (SCRIPTS / "security_check.py").exists():  # .gitignore, permissions, test guard, CI, public repo (SPEC-003 R2)
        gates.append(("security", [py, str(SCRIPTS / "security_check.py")]))
    readme = ROOT / "README.md"
    if (SCRIPTS / "readme_facts.py").exists() and readme.is_file() and "<!-- fact:" in readme.read_text(encoding="utf-8"):
        gates.append(("readme facts", [py, str(SCRIPTS / "readme_facts.py")]))  # SPEC-003 R3.4 (F8)
    if (SCRIPTS / "docs_check.py").exists():  # links, back-links, orphans, numbering, status (SPEC-003 R4.4)
        gates.append(("docs links", [py, str(SCRIPTS / "docs_check.py")]))
    if (SCRIPTS / "spec_trace.py").exists() and (ROOT / "docs" / "specs").is_dir():  # SPEC-003 R4.1
        gates.append(("spec trace", [py, str(SCRIPTS / "spec_trace.py")]))
    if (SCRIPTS / "roles_cmd.py").exists():  # a kickoff plan from every review role (SPEC-023 R7, ADR-024)
        gates.append(("kickoff", [py, str(SCRIPTS / "roles_cmd.py"), "kickoff-check"]))
    if (SCRIPTS / "scale_cmd.py").exists():  # files the scale requires + task work scope (SPEC-003 R0.3, R0.7)
        gates.append(("scale", [py, str(SCRIPTS / "scale_cmd.py"), "check"]))
    scanner = SCRIPTS / "scan_compliance.py"
    if scanner.exists():  # versions, handoff board freshness, task cards vs board (SPEC-003 R1.4, R1.9)
        gates.append(("records", [py, str(scanner), "--records"]))
    if (ROOT / "pyproject.toml").exists():
        gates.append(("imports", [py, str(SCRIPTS / "setup_env.py"), "--check"]))
    return gates


def refresh_generated() -> list[str]:
    """Update generated files before checking, the same set `commit` updates (SPEC-010 R9).

    A stale README count or a missing back-link is fixed instead of failing the check and making
    the agent run two more commands. CI and `finish` pass `--no-fix` so they stay read-only.

    Returns:
        Repo-relative paths that changed.
    """
    sys.path.insert(0, str(SCRIPTS))
    import auto_commit  # noqa: E402  (same folder; owns the list of generated files)

    return auto_commit.refresh_generated_docs()


def rule_lines(output: str) -> list[str]:
    """Rule IDs behind the ruff codes in a failed lint (SPEC-010 R2); empty without the registry.

    Args:
        output: Lint output.

    Returns:
        Lines from `rule_registry.ruff_rule_lines`.
    """
    try:
        import rule_registry
    except ImportError:
        return []
    return rule_registry.ruff_rule_lines(output) if hasattr(rule_registry, "ruff_rule_lines") else []


def run_all(args: argparse.Namespace) -> list[GateResult]:
    """Run every gate, configured command and (optionally) the tests.

    Args:
        args: Parsed options.

    Returns:
        Results in run order.
    """
    files = changed_files(ROOT) if args.changed or args.quick else []
    results = [run_gate(name, cmd, ROOT, args.verbose) for name, cmd in build_gates(args, files)]
    for name in ("lint", "typecheck", "dbcheck") + (("evals",) if args.evals else ()):
        command, hints = configured_command(name)
        if command:
            result = run_gate(name, command, ROOT, args.verbose)
            rules = rule_lines(result.summary) if name == "lint" and result.returncode else []
            result.summary = "\n".join([result.summary, *rules, *hints])
            results.append(result)
        elif hints:
            results.append(GateResult(name, 0, "\n".join(hints), skipped=True))
    if args.tests:
        results.append(test_gate(args, files))
    if args.extra:  # optional slow tests, never part of a plain check or CI (SPEC-003 R6.4)
        import optional_tests

        gates, notes = optional_tests.plan(load_config(ROOT))
        results += [run_gate(name, cmd, ROOT, args.verbose) for name, cmd in gates]
        results += [GateResult("extra", 0, note) for note in notes]
        if not gates and not notes:
            results.append(GateResult("extra", 0, "ℹ️ [testing.optional] 沒有打開任何項目（docs/standards/testing/optional_tests.md）"))
    return results


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        0 when every gate passes, otherwise 1.
    """
    parser = argparse.ArgumentParser(description="執行品質檢查（成功只印一行）")
    for flag, text in (("--verbose", "成功時也印完整輸出"), ("--json", "輸出 JSON"),
                       ("--changed", "只檢查 git diff 涉及的檔案"), ("--tests", "也執行 [commands] test"),
                       ("--quick", "搭配 --tests：只跑快速測試組（[commands] test_quick，未設定時跑改到的檔案相關測試）"),
                       ("--no-cache", "不沿用測試結果快取"),
                       ("--extra", "也執行 [testing.optional] 打開的選用測試（負載、資安掃描、無障礙、視覺）"), ("--evals", "也執行 [commands] evals"),
                       ("--no-fix", "只檢查，不自動更新產生的檔案（CI、--json 與 finish 一律如此）")):
        parser.add_argument(flag, action="store_true", help=text)
    args = parser.parse_args(argv)
    fixed = [] if args.no_fix or args.json or os.environ.get("CI") else refresh_generated()
    if fixed:
        print(t('check.refreshed', ROOT, files=', '.join(fixed)))
    results = run_all(args)
    failed = [r for r in results if r.returncode != 0]
    if args.json:
        print(json.dumps({"passed": not failed, "skipped": [r.name for r in results if r.skipped], "gates": [
            {"name": r.name, "returncode": r.returncode, "output": r.summary if r.returncode else ""} for r in results
        ]}, ensure_ascii=False, indent=2))
    else:  # success: only hints and one summary line; failures and --verbose: full output (SPEC-004 R3.2)
        for r in results:
            if r.returncode or args.verbose:
                print(r.summary)
                continue
            hints = [ln for ln in r.summary.splitlines() if ln.startswith(("ℹ️", "⚠️"))]
            if hints:
                print("\n".join(hints))
        if args.changed:  # RULE-CORE-003 and the folder's manual rules at the moment they matter (SPEC-007 R1.1, SPEC-010 R7)
            import adr_links  # noqa: E402
            import path_rules  # noqa: E402

            changed = changed_files(ROOT)
            for line in adr_links.hint_lines(ROOT, changed) + path_rules.hint_lines(ROOT, load_config(ROOT), changed):
                print(line)
        skipped = [r.name for r in results if r.skipped]
        summary = (t("check.summary_failed", ROOT, failed=len(failed), count=len(results)) if failed
                   else t("check.summary_skipped", ROOT, count=len(results) - len(skipped), names="、".join(skipped)) if skipped
                   else t("check.summary_ok", ROOT, count=len(results)))
        print(summary)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
