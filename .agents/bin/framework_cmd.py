#!/usr/bin/env python3
"""`agentctl framework`: where the framework is, run one of its scripts, switch modes (SPEC-009, ADR-011).

Purpose:
    The framework (`.agents/bin`, `.agents/lib`) is either copied into the project (`vendored`)
    or kept outside it in a shared per-version cache (`external`). Hooks, CI and skill scripts
    must work in both, so they reach framework scripts through this command instead of a path.

Usage:
    python3 scripts/agentctl.py framework path
    python3 scripts/agentctl.py framework exec push_scan.py --staged
    python3 scripts/agentctl.py framework mode external [--source <repo>] [--yes]
    python3 scripts/agentctl.py framework mode vendored [--yes]
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))

import framework_install as installer  # noqa: E402
from messages import t  # noqa: E402

logger = logging.getLogger(__name__)
PARTS = ("bin", "lib")
FRAMEWORK_REF_RE = re.compile(r"""\.agents/(?:bin|lib)\b|\.agents["']\s*[/,]\s*["'](?:bin|lib)["']""")  # SPEC-018 R6
SKIP_PREFIXES = (".agents/", "docs/", "scripts/agentctl.py")


def script_path(name: str) -> Path | None:
    """Find a framework script by file name in `bin/`, then `lib/`.

    Args:
        name: Bare file name such as `push_scan.py` (no folders, so nothing outside the framework runs).

    Returns:
        The script path, or None when the name is not a framework script.
    """
    if not name or Path(name).name != name or name.startswith("."):
        return None
    for folder in ("bin", "lib"):
        candidate = FW / folder / name
        if candidate.is_file():
            return candidate
    return None


def child_env() -> dict[str, str]:
    """Environment for framework scripts: they must act on this project, wherever the framework is.

    Returns:
        A copy of the environment with `AGENTCTL_PROJECT_ROOT` and `AGENTCTL_FRAMEWORK_DIR` set.
    """
    return {**os.environ, "AGENTCTL_PROJECT_ROOT": str(ROOT), "AGENTCTL_FRAMEWORK_DIR": str(FW)}


def cmd_exec(argv: list[str]) -> int:
    """Run one framework script in this project with the remaining arguments (SPEC-009 R1.2).

    Args:
        argv: Script name followed by its arguments.

    Returns:
        The script's exit code; 2 when the script does not exist.
    """
    if not argv:
        print(t("framework.exec_usage", ROOT), file=sys.stderr)
        return 2
    script = script_path(argv[0])
    if script is None:
        print(t("framework.no_script", ROOT, name=argv[0], bin=FW / "bin", lib=FW / "lib"), file=sys.stderr)
        return 2
    logger.info("framework exec script=%s", script.name)
    return subprocess.run([sys.executable, str(script), *argv[1:]], cwd=ROOT, env=child_env(), check=False).returncode


def launcher() -> ModuleType:
    """Load the project's `scripts/agentctl.py`, which owns finding and fetching framework versions.

    Returns:
        The launcher module (its `main()` is not run).

    Raises:
        FileNotFoundError: When the project has no scripts/agentctl.py.
    """
    spec = importlib.util.spec_from_file_location("agentctl_launcher", ROOT / "scripts" / "agentctl.py")
    if spec is None or spec.loader is None:
        raise FileNotFoundError(ROOT / "scripts" / "agentctl.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def local_changes(lock_files: dict[str, str]) -> list[str]:
    """Framework files in the project that differ from the install record, or were added by the project.

    Args:
        lock_files: `files` of `.agents/framework.lock` (path -> SHA-256).

    Returns:
        Repository-relative paths that switching to `external` would lose.
    """
    changed = []
    for part in PARTS:
        for path in sorted((ROOT / ".agents" / part).rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            rel = path.relative_to(ROOT).as_posix()
            if lock_files.get(rel) != installer.sha256_of(path):
                changed.append(rel)
    return changed


def framework_references(root: Path) -> list[str]:
    """Project files that reach straight into `.agents/bin` or `.agents/lib`, which external mode removes (SPEC-018 R6).

    Args:
        root: Project root (a git repository).

    Returns:
        `path:line` entries, at most 20, outside `.agents/`, `docs/`, Markdown and the launcher.
    """
    res = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=root, capture_output=True, text=True, check=False)
    found: list[str] = []
    for rel in res.stdout.splitlines():
        if rel.startswith(SKIP_PREFIXES) or rel.endswith(".md") or not (root / rel).is_file():
            continue
        try:
            lines = (root / rel).read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        found += [f"{rel}:{no}" for no, line in enumerate(lines, 1) if FRAMEWORK_REF_RE.search(line)]
        if len(found) >= 20:
            break
    return found[:20]


def to_external(source: str, yes: bool) -> int:
    """Remove the framework copy from the project and use the shared cache (SPEC-009 R2.3).

    Args:
        source: Template repository to fetch versions from ("" keeps the configured one).
        yes: Apply; without it only print the plan.

    Returns:
        0 on success or preview, 1 when local changes block it, 3 when the framework cannot be fetched.
    """
    source = source or installer.framework_table(ROOT).get("source", "")
    if not source:
        print(t("framework.no_source", ROOT), file=sys.stderr)
        return 2
    lock = installer.read_lock(ROOT)
    blocked = local_changes(lock.get("files", {}))
    version = lock.get("framework_version", "?")
    local_source = not source.startswith(("https://", "git@", "ssh://", "git://"))
    print(t("framework.to_external", ROOT, version=version, source=source))
    print(t("framework.to_external_detail", ROOT))
    if local_source:
        print(t("framework.local_source", ROOT))
    refs = framework_references(ROOT)
    if refs:
        logger.warning("project files reference the framework folder count=%d", len(refs))
        print(t("framework.direct_refs", ROOT))
        print("\n".join(f"     - {ref}" for ref in refs))
    if blocked:
        print(t("framework.local_changes", ROOT, files=", ".join(blocked[:10])), file=sys.stderr)
        return 1
    if not yes:
        print(t("framework.confirm_external", ROOT, source=f' --source "{source}"' if source else ""))
        return 0
    forget_commit()  # ADR-019: the switch is the user's choice of source; its first fetch records the commit
    try:
        cached = launcher().ensure_framework(ROOT, source=source)
    except (RuntimeError, OSError) as exc:  # LaunchError (a RuntimeError) lives in the launcher module
        print(t("framework.fetch_failed", ROOT, version=version, error=exc), file=sys.stderr)
        return 3
    subprocess.run(["git", "rm", "-r", "-q", "--ignore-unmatch", "--", ".agents/bin", ".agents/lib"], cwd=ROOT, check=False)
    for part in PARTS:
        shutil.rmtree(ROOT / ".agents" / part, ignore_errors=True)
    installer.set_framework_table(ROOT, mode="external", source=source)
    prune_lock(drop=True)
    logger.info("framework mode external version=%s cache=%s", version, cached)
    print(t("framework.external_done", ROOT, version=version, path=cached))
    return 0


def to_vendored(yes: bool) -> int:
    """Copy the framework back into the project (SPEC-009 R2.3).

    Args:
        yes: Apply; without it only print the plan.

    Returns:
        0 on success or preview.
    """
    print(t("framework.to_vendored", ROOT, bin=FW / "bin", lib=FW / "lib"))
    if not yes:
        print(t("framework.confirm_vendored", ROOT))
        return 0
    for part in PARTS:
        shutil.copytree(FW / part, ROOT / ".agents" / part, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    installer.set_framework_table(ROOT, mode="vendored")
    prune_lock(drop=False)
    print(t("framework.vendored_done", ROOT))
    return 0


def forget_commit() -> None:
    """Drop `framework_commit` from the lock, so the next fetch from a new source records its own (ADR-019)."""
    path = ROOT / installer.LOCK_RELATIVE_PATH
    if not path.is_file():
        return
    data = installer.read_lock(ROOT)
    if data.pop("framework_commit", None) is not None:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        logger.info("framework_commit cleared for a new source")


def prune_lock(drop: bool) -> None:
    """Keep the lock's file hashes in step with the mode: no bin/lib entries in external, fresh ones in vendored.

    Args:
        drop: True to remove `.agents/bin` and `.agents/lib` entries, False to record them again.
    """
    path = ROOT / installer.LOCK_RELATIVE_PATH
    if not path.is_file():
        return
    data = installer.read_lock(ROOT)
    files = {k: v for k, v in data.get("files", {}).items() if not k.startswith(installer.EXTERNAL_PARTS)}
    if not drop:
        for part in PARTS:
            for f in (ROOT / ".agents" / part).rglob("*"):
                if f.is_file() and "__pycache__" not in f.parts:
                    files[f.relative_to(ROOT).as_posix()] = installer.sha256_of(f)
    data["files"] = dict(sorted(files.items()))
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def cmd_mode(target: str, source: str, yes: bool) -> int:
    """Switch between `vendored` and `external`.

    Args:
        target: `external` or `vendored`.
        source: Template repository for `external` ("" keeps the configured one).
        yes: Apply instead of previewing.

    Returns:
        Process exit code (2 for the template itself).
    """
    if (ROOT / "src" / "project_template").is_dir():
        print(t("framework.template_refuses", ROOT), file=sys.stderr)
        return 2
    has_copy = (ROOT / ".agents" / "bin").is_dir()
    if target == "external" and not has_copy or target == "vendored" and has_copy:
        print(t("framework.already", ROOT, mode=target))
        return 0
    return to_external(source, yes) if target == "external" else to_vendored(yes)


def main(argv: list[str] | None = None) -> int:
    """Dispatch `path`, `exec` and `mode`.

    Args:
        argv: Command-line arguments after `framework`.

    Returns:
        Process exit code.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["exec"]:  # everything after the script name belongs to the script
        return cmd_exec(args[1:])
    parser = argparse.ArgumentParser(prog="agentctl framework", description="框架的位置、執行框架腳本（SPEC-009）")
    sub = parser.add_subparsers(dest="verb", required=True)
    sub.add_parser("path", help="印出框架所在的 .agents 資料夾")
    sub.add_parser("exec", help="在這個專案執行框架裡的某個腳本：exec <腳本> [參數…]")
    mode = sub.add_parser("mode", help="切換 vendored（框架複製進專案）／external（專案外的每版共用快取）")
    mode.add_argument("target", choices=["external", "vendored"])
    mode.add_argument("--source", default="", help="external：母版 repo 的網址或本機路徑（預設用 project.toml 的設定）")
    mode.add_argument("--yes", action="store_true", help="執行（預設只預覽）")
    parsed = parser.parse_args(args)
    if parsed.verb == "path":
        print(FW)
        return 0
    if parsed.verb == "mode":
        return cmd_mode(parsed.target, parsed.source, parsed.yes)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
