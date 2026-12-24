#!/usr/bin/env python3
"""Launcher for `agentctl`, the single entry point of the agent framework.

Purpose:
    The framework's scripts live in `.agents/bin/` (copied into the project, `vendored`) or
    in a shared per-version cache outside the project (`external`, SPEC-009, ADR-011). This
    file finds the right one and forwards every argument to its `agentctl.py`:

    1. The project's own `.agents/bin/agentctl.py`, when it exists.
    2. `AGENTCTL_FRAMEWORK_DIR`, when it holds the version in `.agents/framework.lock`.
    3. `~/.cache/agentctl/<version>/` (`AGENTCTL_CACHE` moves it); a missing version is fetched
       once from `[framework] source` in `.agents/project.toml` (tag `v<version>`), checked
       and only then put in the cache. Exit code 3 when it cannot be found or fetched.

    Standard library only: this file runs before any framework code is available.

Usage:
    python3 scripts/agentctl.py status
    python3 scripts/agentctl.py --help
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".agents" / "bin" / "agentctl.py"
UNAVAILABLE = 3
logger = logging.getLogger(__name__)


class LaunchError(RuntimeError):
    """The framework for this project cannot be found or fetched."""


def lock_version(root: Path = ROOT) -> str:
    """Read the framework version the project is locked to.

    Args:
        root: Project root.

    Returns:
        The version from `.agents/framework.lock`.

    Raises:
        LaunchError: No readable lock.
    """
    try:
        return str(json.loads((root / ".agents" / "framework.lock").read_text(encoding="utf-8"))["framework_version"])
    except (OSError, ValueError, KeyError) as exc:
        raise LaunchError(f"讀不到 .agents/framework.lock 的版本（{exc}）") from exc


def framework_setting(key: str, root: Path = ROOT) -> str:
    """Read one string value from the `[framework]` table of `.agents/project.toml`.

    Args:
        key: `mode` or `source`.
        root: Project root.

    Returns:
        The value, or "" when the table or key is missing.
    """
    try:
        text = (root / ".agents" / "project.toml").read_text(encoding="utf-8")
    except OSError:
        return ""
    table = re.search(r"^\[framework\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S)
    match = re.search(rf'^{key}\s*=\s*"([^"]*)"', table.group(1), re.M) if table else None
    return match.group(1) if match else ""


def cache_root() -> Path:
    """Folder holding one framework copy per version.

    Returns:
        `AGENTCTL_CACHE`, or `~/.cache/agentctl`.
    """
    return Path(os.environ.get("AGENTCTL_CACHE") or Path.home() / ".cache" / "agentctl")


def declared_version(framework: Path) -> str:
    """Read `FRAMEWORK_VERSION` from a framework copy.

    Args:
        framework: Folder holding `bin/` and `lib/`.

    Returns:
        The version, or "" when it cannot be read.
    """
    try:
        text = (framework / "lib" / "project_config.py").read_text(encoding="utf-8")
    except OSError:
        return ""
    match = re.search(r'FRAMEWORK_VERSION\s*=\s*"([^"]+)"', text)
    return match.group(1) if match else ""


def locked_commit(root: Path = ROOT) -> str:
    """The release commit the project's lock expects (`framework_commit`, ADR-019).

    Args:
        root: Project root.

    Returns:
        The 40-character commit, or "" for locks written before ADR-019.
    """
    try:
        value = str(json.loads((root / ".agents" / "framework.lock").read_text(encoding="utf-8")).get("framework_commit", ""))
    except (OSError, ValueError):
        return ""
    return value if re.fullmatch(r"[0-9a-f]{40}", value) else ""


def fetch(source: str, version: str, dest: Path, expected: str = "") -> str:
    """Fetch tag `v<version>` of the framework from `source` into `dest` (all or nothing).

    Args:
        source: Git URL or local path of the template repository.
        version: Framework version to fetch.
        dest: Final cache folder (`<cache>/<version>`).
        expected: Full commit the tag must point at (from the lock); "" skips the check for older locks.

    Raises:
        LaunchError: Clone failed, the tag was moved, the tag has no framework, or its version does not match.

    Returns:
        The commit that was fetched (recorded in the lock when it had none: trust on first use).
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f".{version}-", dir=dest.parent))
    try:
        repo = work / "repo"
        res = subprocess.run(["git", "-c", "advice.detachedHead=false", "clone", "--quiet", "--depth", "1",
                              "--branch", f"v{version}", source, str(repo)], capture_output=True, text=True, check=False)
        if res.returncode != 0:
            raise LaunchError(f"無法從 {source} 取得 v{version}：{res.stderr.strip()[-300:]}")
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=False).stdout.strip()
        if expected and head != expected:  # ADR-019: a moved tag must not swap the framework on new computers
            raise LaunchError(f"{source} 的 v{version} 指向 {head[:12]}，但 framework.lock 記錄的是 {expected[:12]}："
                              "tag 可能被移動過，沒有使用；請確認母版 repo 的狀態")
        if not expected:
            logger.warning("framework.lock has no framework_commit; v%s fetched without a commit check", version)
        stage = work / "stage"
        for part in ("bin", "lib"):
            if not (repo / ".agents" / part).is_dir():
                raise LaunchError(f"{source} 的 v{version} 沒有 .agents/{part}")
            shutil.copytree(repo / ".agents" / part, stage / part, ignore=shutil.ignore_patterns("__pycache__"))
        found = declared_version(stage)
        if found != version:
            raise LaunchError(f"{source} 的 v{version} 裡 FRAMEWORK_VERSION 是 {found or '（讀不到）'}，不符合，沒有使用")
        if not (stage / "bin" / "framework_cmd.py").is_file():  # older frameworks assume they sit inside the project
            raise LaunchError(f"v{version} 的框架還不支援放在專案外（SPEC-009 之後的版本才支援）；"
                              "請先用 vendored 模式執行 `agentctl update` 升級框架")
        try:
            stage.rename(dest)
        except OSError:
            if not (dest / "bin" / "agentctl.py").is_file():  # another process won the race: fine
                raise
        logger.info("framework fetched version=%s commit=%s", version, head[:12])
        return head
    finally:
        shutil.rmtree(work, ignore_errors=True)


def record_commit(root: Path, commit: str) -> None:
    """Write the fetched release commit into the lock when it has none yet (ADR-019, trust on first use).

    Args:
        root: Project root.
        commit: The 40-character commit.
    """
    path = root / ".agents" / "framework.lock"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if re.fullmatch(r"[0-9a-f]{40}", commit) and not data.get("framework_commit"):
        data["framework_commit"] = commit
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def ensure_framework(root: Path = ROOT, quiet: bool = False, source: str = "") -> Path:
    """Find (or fetch once) the framework copy for the locked version.

    Args:
        root: Project root.
        quiet: Do not print the one-line "fetching" notice.
        source: Repository to fetch from; "" reads `[framework] source`.

    Returns:
        Folder holding `bin/agentctl.py` and `lib/`.

    Raises:
        LaunchError: The version is not available and cannot be fetched.
    """
    version = lock_version(root)
    override = os.environ.get("AGENTCTL_FRAMEWORK_DIR", "")
    if override and declared_version(Path(override)) == version:
        return Path(override)
    dest = cache_root() / version
    if (dest / "bin" / "agentctl.py").is_file():
        return dest
    source = source or framework_setting("source", root)
    if not source:
        raise LaunchError("`.agents/project.toml` 的 [framework] 沒有 source（母版 repo 的網址或本機路徑）")
    if not quiet:
        print(f"⬇️ 取得框架 v{version}（{source} → {dest}），之後離線可用", file=sys.stderr)
    expected = locked_commit(root)
    fetched = fetch(source, version, dest, expected)
    if not expected:
        record_commit(root, fetched)
    return dest


def main() -> int:
    """Run the project's framework, or the cached one for the locked version.

    Returns:
        Exit code (3 when the framework is unavailable); otherwise `agentctl.py` exits itself.
    """
    target = LOCAL
    if not LOCAL.is_file():
        try:
            framework = ensure_framework()
        except LaunchError as exc:
            print(f"❌ 找不到這個專案的框架：{exc}", file=sys.stderr)
            print("   做法：在 .agents/project.toml 的 [framework] 設定可讀的 source（母版 repo）；或把 AGENTCTL_FRAMEWORK_DIR"
                  " 指向同版本的框架副本，再執行 `python3 scripts/agentctl.py framework mode vendored --yes` 把框架複製回專案。",
                  file=sys.stderr)
            return UNAVAILABLE
        os.environ["AGENTCTL_PROJECT_ROOT"] = str(ROOT)
        os.environ["AGENTCTL_FRAMEWORK_DIR"] = str(framework)
        target = framework / "bin" / "agentctl.py"
    sys.argv[0] = str(target)
    runpy.run_path(str(target), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
