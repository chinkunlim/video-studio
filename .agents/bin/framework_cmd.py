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
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))

import framework_install as installer  # noqa: E402

logger = logging.getLogger(__name__)
PARTS = ("bin", "lib")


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
        print("❌ 用法：agentctl framework exec <腳本名稱> [參數…]", file=sys.stderr)
        return 2
    script = script_path(argv[0])
    if script is None:
        print(f"❌ 框架裡沒有 {argv[0]}（在 {FW / 'bin'} 與 {FW / 'lib'} 找過）", file=sys.stderr)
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
        print("❌ 沒有 source：加上 --source <母版 repo 的網址或路徑>", file=sys.stderr)
        return 2
    lock = installer.read_lock(ROOT)
    blocked = local_changes(lock.get("files", {}))
    version = lock.get("framework_version", "?")
    local_source = not source.startswith(("https://", "git@", "ssh://", "git://"))
    print(f"🔀 vendored → external：框架 v{version}，來源 {source}")
    print("  從 git 移除 .agents/bin、.agents/lib；之後由 scripts/agentctl.py 使用 ~/.cache/agentctl/<版本>/")
    if local_source:
        print("  ⚠️ source 是本機路徑：CI（GitHub Actions）讀不到，CI 會失敗；要用 CI 請改成 GitHub 網址")
    if blocked:
        print(f"❌ 這些框架檔案和安裝紀錄不同（本機修改或專案自己加的），切換會遺失，已停止：{', '.join(blocked[:10])}", file=sys.stderr)
        return 1
    if not yes:
        print("\n確認後執行：agentctl framework mode external" + (f' --source "{source}"' if source else "") + " --yes")
        return 0
    try:
        cached = launcher().ensure_framework(ROOT, source=source)
    except (RuntimeError, OSError) as exc:  # LaunchError (a RuntimeError) lives in the launcher module
        print(f"❌ 取不到框架 v{version}：{exc}；專案沒有任何改變。", file=sys.stderr)
        return 3
    subprocess.run(["git", "rm", "-r", "-q", "--ignore-unmatch", "--", ".agents/bin", ".agents/lib"], cwd=ROOT, check=False)
    for part in PARTS:
        shutil.rmtree(ROOT / ".agents" / part, ignore_errors=True)
    installer.set_framework_table(ROOT, mode="external", source=source)
    prune_lock(drop=True)
    logger.info("framework mode external version=%s cache=%s", version, cached)
    print(f"✅ 已切到 external（框架 v{version} 在 {cached}）。請 `agentctl commit` 提交這次改動。")
    return 0


def to_vendored(yes: bool) -> int:
    """Copy the framework back into the project (SPEC-009 R2.3).

    Args:
        yes: Apply; without it only print the plan.

    Returns:
        0 on success or preview.
    """
    print(f"🔀 external → vendored：把 {FW / 'bin'}、{FW / 'lib'} 複製回專案的 .agents/")
    if not yes:
        print("\n確認後執行：agentctl framework mode vendored --yes")
        return 0
    for part in PARTS:
        shutil.copytree(FW / part, ROOT / ".agents" / part, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    installer.set_framework_table(ROOT, mode="vendored")
    prune_lock(drop=False)
    print("✅ 已切回 vendored。請 `agentctl commit` 提交這次改動。")
    return 0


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
        print("❌ 母版就是框架的來源，不能切換模式。", file=sys.stderr)
        return 2
    has_copy = (ROOT / ".agents" / "bin").is_dir()
    if target == "external" and not has_copy or target == "vendored" and has_copy:
        print(f"ℹ️ 已經是 {target}。")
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
