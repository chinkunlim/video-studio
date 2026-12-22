"""Release safety helpers for `agentctl finish --tag` and `agentctl release push` (SPEC-004 phase 1).

v3.7.0 and v3.7.1 passed every local check and then failed CI for reasons only CI could see: a
version file that was never bumped, files that exist only on one computer, a test that spelled out
the old version, and a vulnerability scan that only CI ran. These helpers let the release do the
same checks in the same clean conditions before anything is tagged or pushed.

Standard library only (framework file copied into every project).
"""

from __future__ import annotations

import ast
import logging
import os
import re
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

from project_config import _read_version_from, version_files

import netcheck  # noqa: E402  (same folder: network failure vs result, SPEC-010 R15)

logger = logging.getLogger(__name__)

Runner = Callable[[list[str], Path], tuple[int, str]]
_UV_LOCK_PROJECT_RE = re.compile(r'\[\[package\]\]\nname = "[^"]+"\nversion = "([^"]+)"\nsource = \{ (?:editable|virtual) = "\." \}')
_VULN_LINE_RE = re.compile(r"^(\S+)\s+(\S+)\s+((?:CVE|GHSA|PYSEC)-\S+)\s*(\S*)", re.M)


class ReleaseError(RuntimeError):
    """A release step refused to continue; the message says why and what to do next."""


def version_mismatches(root: Path, config: dict[str, Any], version: str, written: list[str] | None = None) -> list[str]:
    """Version files (and the uv lock's own project entry) that do not hold `version` (R1.1).

    Args:
        root: Project root directory.
        config: Loaded project configuration (`[release] version_files`).
        version: The version every file should now hold.
        written: Unused hint of the files the release wrote; kept for the caller's log.

    Returns:
        One problem per file; empty when every file agrees.
    """
    problems = []
    for path in version_files(root, config):
        found = _read_version_from(path)
        rel = path.relative_to(root).as_posix()
        if found is None:
            problems.append(f"{rel}：找不到可寫入的版本欄位（version = \"…\"、FRAMEWORK_VERSION 或 __version__）")
        elif found != version:
            problems.append(f"{rel}：版本是 {found}，應為 {version}")
    lock = root / "uv.lock"
    if lock.exists():
        match = _UV_LOCK_PROJECT_RE.search(lock.read_text(encoding="utf-8"))
        if match and match.group(1) != version:
            problems.append(f"uv.lock：專案版本是 {match.group(1)}，應為 {version}（執行 uv lock）")
    logger.info("version check version=%s problems=%d written=%s", version, len(problems), written or [])
    return problems


def restore_files(root: Path, paths: list[str]) -> None:
    """Put tracked files back to HEAD so a stopped release leaves nothing half-done (R1.1).

    Args:
        root: Repository root.
        paths: Repo-relative paths the release changed.
    """
    tracked = [p for p in paths if subprocess.run(["git", "ls-files", "--error-unmatch", p], cwd=root,
                                                  capture_output=True).returncode == 0]
    if tracked:
        subprocess.run(["git", "checkout", "--", *tracked], cwd=root, capture_output=True, check=False)
    logger.info("restored files count=%d", len(tracked))


def hardcoded_version_findings(root: Path, version: str) -> list[str]:
    """String constants in `tests/` that equal the current version (R1.6).

    Such a test passes today and fails right after the next release bumps the version.

    Args:
        root: Project root directory.
        version: The current version.

    Returns:
        `path:line` findings with the fix; empty when none.
    """
    findings = []
    tests = root / "tests"
    for path in sorted(tests.rglob("test_*.py")) if tests.is_dir() else []:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and node.value == version:
                rel = path.relative_to(root).as_posix()
                findings.append(f"{rel}:{node.lineno} 寫死了目前的版本 \"{version}\"：改用 project_config.FRAMEWORK_VERSION"
                                "（或 project_config.read_version），否則下次發版就會失敗")
    return findings


def run_in_clean_checkout(root: Path, command: str, timeout: int = 1800) -> tuple[int, str]:
    """Run `command` in a temporary worktree of HEAD: only committed files, nothing ignored (R1.2).

    Args:
        root: Repository root.
        command: Shell command (the project's `[commands] test`).
        timeout: Seconds before the run is stopped.

    Returns:
        `(exit code, combined output)`; the worktree is always removed.
    """
    parent = Path(tempfile.mkdtemp(prefix="release-check-"))
    worktree = parent / root.name
    add = subprocess.run(["git", "worktree", "add", "--detach", "-q", str(worktree), "HEAD"], cwd=root,
                         capture_output=True, text=True)
    if add.returncode != 0:
        shutil.rmtree(parent, ignore_errors=True)
        return add.returncode, f"無法建立乾淨的 checkout：{add.stderr.strip()}"
    logger.info("clean checkout test start path=%s", worktree)
    try:
        env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
        res = subprocess.run(command, shell=True, cwd=worktree, capture_output=True, text=True, timeout=timeout, env=env)
        code, output = res.returncode, res.stdout + res.stderr
    except subprocess.TimeoutExpired:
        code, output = 1, f"乾淨 checkout 的測試超過 {timeout} 秒"
    finally:
        subprocess.run(["git", "worktree", "remove", "--force", str(worktree)], cwd=root, capture_output=True)
        subprocess.run(["git", "worktree", "prune"], cwd=root, capture_output=True)
        shutil.rmtree(parent, ignore_errors=True)
    logger.info("clean checkout test end code=%d", code)
    return code, output


def _run(cmd: list[str], cwd: Path) -> tuple[int, str]:
    """Run a command and return its exit code and output.

    Args:
        cmd: Command and arguments.
        cwd: Working directory.

    Returns:
        `(exit code, stdout + stderr)`; 127 when the tool is missing.
    """
    try:
        res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=600)
    except FileNotFoundError:
        return 127, f"找不到 {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, f"{cmd[0]} 超過 600 秒"
    return res.returncode, res.stdout + res.stderr


def is_online(host: str = "pypi.org", timeout: float = 3.0) -> bool:
    """Whether the vulnerability database can be reached.

    Args:
        host: Host to try on port 443.
        timeout: Seconds to wait.

    Returns:
        True when a connection opens.
    """
    try:
        with socket.create_connection((host, 443), timeout=timeout):
            return True
    except OSError:
        return False


def vulnerability_scan(root: Path, runner: Runner = _run, online: bool | None = None) -> tuple[str, str]:
    """Scan locked dependencies for known vulnerabilities, with the same tools as CI (R1.3).

    Args:
        root: Project root directory.
        runner: Runs one command (replaced in tests).
        online: Whether the network is available; checked when None.

    Returns:
        `(status, message)` where status is `pass`, `fail` or `unchecked` (no network or tool:
        never reported as a pass).
    """
    scans = []
    if (root / "uv.lock").exists():
        scans.append(("Python", ["uv", "run", "--with", "pip-audit", "pip-audit", "--skip-editable"]))
    if (root / "pnpm-lock.yaml").exists():
        scans.append(("Node", ["pnpm", "audit", "--prod"]))
    if not scans:
        return "pass", "沒有 uv.lock 或 pnpm-lock.yaml，不需要漏洞掃描"
    if online is None:
        online = is_online()
    if not online:
        return "unchecked", "未檢查：連不上漏洞資料庫（沒有網路），請連網後重跑 finish --tag"
    problems = []
    for name, cmd in scans:
        code, output = runner(cmd, root)
        logger.info("vulnerability scan tool=%s code=%d", name, code)
        if code in (124, 127):
            return "unchecked", f"未檢查：{output}"
        if code != 0:
            found = [f"{m.group(1)} {m.group(2)} {m.group(3)}（修正版本 {m.group(4) or '尚無'}）" for m in _VULN_LINE_RE.finditer(output)]
            if not found and netcheck.is_network_error(output):  # died on the network: found nothing (ISSUE-022)
                return "unchecked", f"未檢查：{name} 漏洞掃描連線逾時或失敗，請稍後重跑（{output.strip().splitlines()[-1][:200]}）"
            problems.append(f"{name}：" + ("；".join(found) if found else output.strip()[-400:]))
    if problems:
        return "fail", "依賴有已知漏洞，先升級再發版：" + " ／ ".join(problems)
    return "pass", "依賴沒有已知漏洞（" + "、".join(n for n, _ in scans) + "）"


def _git(root: Path, *args: str) -> str:
    """Run git and return stripped stdout ("" on failure).

    Args:
        root: Repository root.
        *args: Git arguments.

    Returns:
        Standard output.
    """
    res = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    return res.stdout.strip() if res.returncode == 0 else ""


def push_plan(root: Path, remote: str = "origin") -> dict[str, Any]:
    """Work out the atomic push of the current branch and the release tag on HEAD (R1.4).

    Args:
        root: Repository root.
        remote: Remote name.

    Returns:
        `{"branch", "tag", "version", "command"}`.

    Raises:
        ReleaseError: When HEAD has no release tag or is not on a branch.
    """
    tags = [t for t in _git(root, "tag", "--points-at", "HEAD").split() if re.fullmatch(r"v\d+\.\d+\.\d+", t)]
    if not tags:
        raise ReleaseError("HEAD 沒有發版 tag：先執行 `python3 scripts/agentctl.py finish --tag`")
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
    if not branch or branch == "HEAD":
        raise ReleaseError("目前不在分支上（detached HEAD），無法推送發版")
    tag = sorted(tags, key=lambda t: [int(x) for x in t[1:].split(".")])[-1]
    return {"branch": branch, "tag": tag, "version": tag[1:], "command": ["git", "push", "--atomic", remote, branch, tag]}


def push_release(root: Path, plan: dict[str, Any], env: dict[str, str] | None = None) -> tuple[int, str]:
    """Push the branch and the tag in one atomic push, so CI sees the tag with the commit (R1.4).

    Only called after the user agreed (RULE-CORE-010); the pre-push scan still runs.

    Args:
        root: Repository root.
        plan: Result of `push_plan`.
        env: Extra environment (the consent flag `ALLOW_PUSH=1`).

    Returns:
        `(exit code, output)`.
    """
    logger.info("release push start tag=%s branch=%s", plan["tag"], plan["branch"])
    res = subprocess.run(plan["command"], cwd=root, capture_output=True, text=True, env={**os.environ, **(env or {})})
    logger.info("release push end code=%d", res.returncode)
    return res.returncode, res.stdout + res.stderr


def fix_forward_hint(version: str) -> str:
    """What to do when CI fails after a release was pushed: fix and release the next patch (R1.5).

    A pushed tag is never deleted or moved: other projects may already have updated to it.

    Args:
        version: The version that was pushed, e.g. `1.2.3`.

    Returns:
        The instruction text.
    """
    major, minor, patch = (int(x) for x in version.split("."))
    nxt = f"{major}.{minor}.{patch + 1}"
    return (f"v{version} 已公開，不刪除也不移動這個 tag。修好問題後 commit，再執行 "
            f"`python3 scripts/agentctl.py finish --tag --bump patch` 發布 v{nxt}，"
            "然後 `python3 scripts/agentctl.py release push --yes`（需使用者同意）。")
