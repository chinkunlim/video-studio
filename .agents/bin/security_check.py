#!/usr/bin/env python3
"""Repository-level security baseline checks (SPEC-003 R2.3, R2.4, R2.7, R2.8).

Purpose:
    Checks that do not belong to a single source file: `.gitignore` covers secrets, `.env` and the
    credential folder have tight permissions, Python tests carry the isolation guard, the CI
    workflow is hardened, and public repos keep their extra protection. Run as a gate of
    `agentctl check`; `agentctl doctor` adds the online visibility check and `--fix` repairs.

Results:
    FAIL (exit 1): secrets not ignored, loose permissions, public repo without SECURITY.md or with
    a visibility that does not match GitHub. WARN (printed, exit 0): CI hardening and test guard,
    which older projects adopt on their next `agentctl update`.

Usage:
    python3 .agents/bin/security_check.py [--fix] [--online]
"""
from __future__ import annotations

import argparse
import logging
import os
import re
import shutil
import stat
import sys
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))

import project_config as pc  # noqa: E402
import rule_registry  # noqa: E402

logger = logging.getLogger(__name__)
GITIGNORE_REQUIRED = (".env", ".env.*", "!.env.example", "*.pem", "*.key", "credentials.json")
TEST_GUARD_MARKER = "TEST ISOLATION GUARD"
SHA_RE = re.compile(r"@[0-9a-f]{40}\b")
GITLEAKS_PROJECT_CONFIG = """# Project gitleaks config (SPEC-003 R2.1). The framework rules live in .agents/lib/gitleaks-base.toml;
# add project-only rules or allowlists below. Confirmed false positives: fingerprint in .gitleaksignore.
[extend]
path = ".agents/lib/gitleaks-base.toml"
"""

Result = tuple[str, str, str]  # (status, check name, message)


def _mode(path: Path) -> int:
    """Return the permission bits of a path.

    Args:
        path: File or folder.

    Returns:
        Mode such as `0o600`.
    """
    return stat.S_IMODE(path.stat().st_mode)


def check_gitignore(fix: bool) -> list[Result]:
    """Make sure `.gitignore` keeps `.env` and credential files out of git.

    Args:
        fix: Append the missing entries.

    Returns:
        Results.
    """
    path = ROOT / ".gitignore"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    missing = [entry for entry in GITIGNORE_REQUIRED if entry not in lines]
    if not missing:
        return [("OK", "security:files", ".gitignore 已排除 .env 與憑證檔")]
    if fix:
        with path.open("a", encoding="utf-8") as fh:
            fh.write("\n# === Secrets (added by agentctl doctor --fix, SPEC-003 R2.3) ===\n" + "\n".join(missing) + "\n")
        return [("OK", "security:files", f".gitignore 已補上：{', '.join(missing)}")]
    return [("FAIL", "security:files", f".gitignore 缺少 {', '.join(missing)}（agentctl doctor --fix）")]


def check_permissions(fix: bool) -> list[Result]:
    """Check `.env` files are 600 and the credential folder `~/.config/<project>/` is 700.

    Args:
        fix: Tighten the permissions.

    Returns:
        Results.
    """
    name = str(pc.load_config(ROOT).get("project", {}).get("name") or ROOT.name)
    targets = [(p, 0o600) for p in (ROOT / ".env", ROOT / "mobile" / ".env") if p.is_file()]
    cred = Path.home() / ".config" / name
    targets += [(cred, 0o700)] if cred.is_dir() else []
    results: list[Result] = []
    for path, wanted in targets:
        if _mode(path) & ~wanted == 0:
            continue
        if fix:
            path.chmod(wanted)
            results.append(("OK", "security:files", f"已把 {path} 權限設為 {wanted:o}"))
        else:
            results.append(("FAIL", "security:files", f"{path} 權限 {_mode(path):o}，應為 {wanted:o}（agentctl doctor --fix）"))
    return results or [("OK", "security:files", ".env 與憑證資料夾權限正確")]


def check_test_guard() -> list[Result]:
    """Check that a Python project's `tests/__init__.py` carries the isolation guard.

    Returns:
        Results (WARN when the guard is missing).
    """
    if not (ROOT / "pyproject.toml").exists() or not (ROOT / "tests").is_dir():
        return []
    init = ROOT / "tests" / "__init__.py"
    if init.exists() and TEST_GUARD_MARKER in init.read_text(encoding="utf-8"):
        return [("OK", "security:test_guard", "tests/__init__.py 有測試隔離守衛")]
    return [("WARN", "security:test_guard", "tests/__init__.py 缺少測試隔離守衛（暫存 DATA_DIR、不讀 .env、擋外部連線）")]


def ci_issues(text: str, has_python: bool, has_node: bool) -> list[str]:
    """List hardening gaps of one GitHub Actions workflow.

    Args:
        text: Workflow YAML.
        has_python: The project has `pyproject.toml`.
        has_node: The project has a `package.json`.

    Returns:
        Human-readable gaps (empty when hardened).
    """
    gaps = []
    if not re.search(r"(?m)^permissions:\s*\n\s+contents:\s*read", text):
        gaps.append("缺少頂層 `permissions: contents: read`")
    unpinned = [m.group(1) for m in re.finditer(r"uses:\s*([^\s#]+)", text) if not SHA_RE.search(m.group(1))]
    if unpinned:
        gaps.append(f"actions 未以 commit SHA 鎖版：{', '.join(sorted(set(unpinned)))}")
    if len(re.findall(r"actions/checkout@", text)) > len(re.findall(r"persist-credentials:\s*false", text)):
        gaps.append("actions/checkout 沒有設 `persist-credentials: false`（GitHub token 會留在 .git/config，ISSUE-080）")
    if has_python and "pip-audit" not in text:
        gaps.append("缺少 pip-audit 依賴稽核")
    if has_python and "pip-licenses" not in text:
        gaps.append("缺少授權檢查（pip-licenses）")
    if has_node and "pnpm audit" not in text:
        gaps.append("缺少 pnpm audit 依賴稽核")
    return gaps


def check_ci() -> list[Result]:
    """Check every workflow in `.github/workflows/`.

    Returns:
        Results (WARN per workflow with gaps).
    """
    folder = ROOT / ".github" / "workflows"
    files = sorted(folder.glob("*.y*ml")) if folder.is_dir() else []
    has_node = any((ROOT / d / "package.json").exists() for d in (".", "gas", "web", "mobile"))
    results: list[Result] = []
    for wf in files:
        gaps = ci_issues(wf.read_text(encoding="utf-8"), (ROOT / "pyproject.toml").exists(), has_node)
        if gaps:
            results.append(("WARN", "security:ci", f"{wf.relative_to(ROOT)}：{'；'.join(gaps)}"))
    return results or ([("OK", "security:ci", "CI workflow 已加固")] if files else [])


def github_visibility() -> str:
    """Ask GitHub for the repo's visibility through `gh`.

    Returns:
        `public`, `private`, `internal`, or "" when gh is missing, offline or not a GitHub repo.
    """
    if not shutil.which("gh"):
        return ""
    import netcheck  # noqa: E402  (gh with a time limit, ISSUE-078)

    res = netcheck.run_gh(["repo", "view", "--json", "visibility", "--jq", ".visibility"], ROOT, timeout=20)
    return res.stdout.strip().lower() if res.returncode == 0 else ""


def check_public(online: bool) -> list[Result]:
    """Apply the public-repo rules, which depend on visibility and never on project scale.

    Args:
        online: Also compare `[project] visibility` with GitHub (`gh repo view`).

    Returns:
        Results.
    """
    declared = str(pc.load_config(ROOT).get("project", {}).get("visibility", "private")).lower()
    results: list[Result] = []
    if declared == "public" and not (ROOT / "SECURITY.md").exists():
        results.append(("FAIL", "security:public", "公開 repo 缺少 SECURITY.md"))
    actual = github_visibility() if online else ""
    if actual and (actual == "public") != (declared == "public"):
        results.append(("FAIL", "security:public",
                        f"GitHub 上是 {actual}，但 .agents/project.toml 的 [project] visibility 是 {declared}：改成一致"))
    return results or [("OK", "security:public", f"repo 可見度：{declared}" + (f"（GitHub：{actual}）" if actual else ""))]


def check_push_scan(fix: bool) -> list[Result]:
    """Check the pre-push scan setup: project `.gitleaks.toml` and the gitleaks binary.

    Args:
        fix: Create `.gitleaks.toml` when missing.

    Returns:
        Results.
    """
    results: list[Result] = []
    cfg = ROOT / ".gitleaks.toml"
    if not cfg.exists() and fix:
        cfg.write_text(GITLEAKS_PROJECT_CONFIG, encoding="utf-8")
        results.append(("OK", "security:files", "已建立 .gitleaks.toml"))
    elif not cfg.exists():
        results.append(("WARN", "security:files", "缺少 .gitleaks.toml（agentctl doctor --fix）"))
    if not shutil.which("gitleaks"):
        results.append(("WARN", "security:files", "沒有安裝 gitleaks：推送前改用內建規則；執行 brew bundle --file Brewfile"))
    return results


def run_checks(fix: bool = False, online: bool = False) -> list[Result]:
    """Run every security baseline check.

    Args:
        fix: Repair what can be repaired safely (append-only, never overwrites).
        online: Include the GitHub visibility check.

    Returns:
        All results.
    """
    return [*check_gitignore(fix), *check_permissions(fix), *check_test_guard(), *check_ci(),
            *check_public(online), *check_push_scan(fix)]


def main(argv: list[str] | None = None) -> int:
    """Print problems (WARN / FAIL only) and return the exit code.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        1 when any check FAILs, else 0.
    """
    parser = argparse.ArgumentParser(description="資安底線檢查（.gitignore、權限、測試隔離、CI、公開 repo）")
    parser.add_argument("--fix", action="store_true", help="補 .gitignore、收緊權限、建立 .gitleaks.toml")
    parser.add_argument("--online", action="store_true", help="用 gh 比對 GitHub 上的可見度")
    args = parser.parse_args(argv)
    results = run_checks(args.fix, args.online)
    for status, check, message in results:
        if status != "OK":
            rule = rule_registry.describe(check)[0]
            print(f"{'❌' if status == 'FAIL' else '⚠️ '} [{rule}] {message}")
    failed = [check for status, check, _ in results if status == "FAIL"]
    if failed:
        rule_registry.log_rule_hits(ROOT, [rule_registry.describe(c)[0] for c in sorted(set(failed))], source="security_check")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
