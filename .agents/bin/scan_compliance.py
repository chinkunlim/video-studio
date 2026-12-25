#!/usr/bin/env python3
"""Comprehensive project architecture & template compliance scanner.

Purpose:
    Performs an end-to-end audit on any project built with 01 project_template:
    1. Framework & Upstream Sync: verifies version alignment and pending updates.
    2. Architecture Layers & Code Quality: checks unidirectionality and coding rules.
    3. Dependency Graph & Coupling: detects circular dependencies and layer breaches.
    4. Environment & Data Isolation: validates external DATA_DIR and credential hygiene.
    5. Core Iron Laws Compliance: validates Rule 14 (one-click install & update) and Rule 13.
    6. Offline Test Suite: verifies all offline unit and integration tests pass.

Usage:
    python3 scripts/agentctl.py scan
    python3 .agents/bin/scan_compliance.py [--fix] [--json] [--strict]
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
import re
import subprocess
import sys
from typing import Any
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))  # framework library (messages)
from messages import t  # noqa: E402

logger = logging.getLogger(__name__)


def find_root() -> Path:
    """Locate the project root (folder containing `.agents/project.toml`).

    Returns:
        The project root directory.
    """
    current = Path.cwd().resolve()
    for candidate in (current, *current.parents, *Path(__file__).resolve().parents):
        if (candidate / ".agents" / "project.toml").exists():
            return candidate
    return current


def run_command(cmd: list[str], cwd: Path) -> tuple[int, str, str]:
    """Execute a subprocess command and return exit code, stdout, and stderr.

    Args:
        cmd: Command arguments list.
        cwd: Directory where the command executes.

    Returns:
        Tuple of (exit_code, stdout, stderr).
    """
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=False)
    return proc.returncode, proc.stdout, proc.stderr


def resolve_template_info(root: Path) -> tuple[str, Path | None]:
    """Read `FRAMEWORK_VERSION` dynamically from the template (or local config when absent).

    Args:
        root: Project root directory.

    Returns:
        Tuple of `(template_version, template_root_or_none)`.
    """
    candidates = [_fw(root) / "lib" / "project_config.py"]
    sibling = root.parent / "01 project_template"
    sibling_cfg = sibling / ".agents" / "lib" / "project_config.py"
    tpl_root = sibling if sibling_cfg.is_file() else None
    if sibling_cfg.is_file():
        candidates.insert(0, sibling_cfg)
    for cfg in candidates:
        if cfg.is_file():
            match = re.search(r'FRAMEWORK_VERSION\s*=\s*"([^"]+)"', cfg.read_text(encoding="utf-8"))
            if match:
                return match.group(1), tpl_root
    return "3.6.0", tpl_root


def _detect_drift(root: Path, template_root: Path | None) -> list[str]:
    """Invoke `detect_framework_drift` from `.agents/lib/framework_install.py` when available.

    Args:
        root: Project root directory.
        template_root: Template directory or None.

    Returns:
        List of drift findings.
    """
    lib_dir = _fw(root) / "lib"
    if not (lib_dir / "framework_install.py").is_file():
        return []
    if str(lib_dir) not in sys.path:
        sys.path.insert(0, str(lib_dir))
    import framework_install  # type: ignore

    return list(framework_install.detect_framework_drift(root, template_root))


def check_framework_status(root: Path) -> dict[str, Any]:
    """Inspect framework version, file synchronization, and rules/skills drift with the template.

    Args:
        root: Project root directory.

    Returns:
        Dictionary with status, version, template version, and findings.
    """
    current_ver = "unknown"
    lock_file = root / ".agents" / "framework.lock"
    config_file = root / ".agents" / "project.toml"

    if lock_file.exists():
        try:
            data = json.loads(lock_file.read_text(encoding="utf-8"))
            current_ver = data.get("framework_version", "unknown")
        except (OSError, ValueError) as exc:  # SPEC-011 R4: say why the version is unknown
            logger.warning("framework.lock unreadable: %s", exc)
    elif (_fw(root) / "lib" / "project_config.py").exists():
        match = re.search(r'FRAMEWORK_VERSION\s*=\s*"([^"]+)"', (_fw(root) / "lib" / "project_config.py").read_text(encoding="utf-8"))
        if match:
            current_ver = match.group(1)
    elif config_file.exists():
        match = re.search(r'version\s*=\s*"([^"]+)"', config_file.read_text(encoding="utf-8"))
        if match:
            current_ver = match.group(1)

    template_ver, template_dir = resolve_template_info(root)
    findings: list[str] = []
    drift_findings: list[str] = []
    is_template = (root / "src" / "project_template").exists()

    if is_template:
        findings.append("當前專案為母版核心庫 (project_template)，處於最新 SSOT 基準版本。")
        drift_findings = _detect_drift(root, root)
        findings.extend(drift_findings)
    else:
        if current_ver != template_ver:
            findings.append(f"專案框架版本 ({current_ver}) 落後於母版最新版本 ({template_ver})。")
        update_bin = _fw(root) / "bin" / "update_framework.py"
        if update_bin.exists() and template_dir is not None:
            code, out, _ = run_command(
                [sys.executable, str(update_bin), "--from", str(template_dir), "--dry-run"],
                root,
            )
            if code == 0 and ("🔄 更新" in out or "➕ 新增" in out):
                findings.append("母版有待同步的框架檔案，可執行 `python3 scripts/agentctl.py update` 更新。")
        drift_findings = _detect_drift(root, template_dir)
        findings.extend(drift_findings)

    has_warn = bool(drift_findings) if is_template else bool(findings)
    status = "WARN" if has_warn else "PASS"
    return {
        "category": "框架與母版同步 (Framework Sync)",
        "status": status,
        "current_version": current_ver,
        "template_version": template_ver,
        "findings": findings,
    }


def check_architecture_and_code(root: Path) -> dict[str, Any]:
    """Audit unidirectional layering, comments, and coding principles.

    Args:
        root: Project root directory.

    Returns:
        Inspection result for architecture and code review guard.
    """
    findings: list[str] = []
    check_script = root / ".agents" / "skills" / "code-review-guard" / "scripts" / "review_guard.py"
    if not check_script.exists():
        check_script = root / "scripts" / "agentctl.py"
        cmd = [sys.executable, str(check_script), "check"]
    else:
        cmd = [sys.executable, str(check_script)]

    code, out, err = run_command(cmd, root)
    critical_errors = [line for line in (out + err).splitlines() if "CRITICAL" in line or "Error" in line]
    important_warnings = [line for line in out.splitlines() if "[IMPORTANT]" in line or "⚠️" in line]

    if critical_errors:
        findings.extend(critical_errors[:5])
    if important_warnings:
        findings.extend([w.strip() for w in important_warnings[:5]])

    status = "FAIL" if code != 0 or critical_errors else ("WARN" if important_warnings else "PASS")
    return {
        "category": "分層與代碼規範 (Layers & Code Review)",
        "status": status,
        "findings": findings,
    }


def check_dependency_graph(root: Path) -> dict[str, Any]:
    """Verify architectural coupling, clean graphify ignore, and circular imports.

    Args:
        root: Project root directory.

    Returns:
        Inspection result for dependency graph and graphify hygiene.
    """
    findings: list[str] = []
    graph_script = _fw(root) / "bin" / "build_graph.py"
    if graph_script.exists():
        code, out, _ = run_command([sys.executable, str(graph_script)], root)
        if "分層違規" in out or "循環依賴" in out:
            findings.append("發現分層逆向引用或循環依賴，請檢視 docs/architecture/GRAPH_REPORT.md。")

    if not (root / ".graphifyignore").exists():
        findings.append("缺少 .graphifyignore 設定檔，無法排除第三方噪聲。")

    status = "FAIL" if any("循環依賴" in f for f in findings) else ("WARN" if findings else "PASS")
    return {
        "category": "依賴拓撲與圖譜純淨 (Dependency Graph & Parity)",
        "status": status,
        "findings": findings,
    }


def check_environment_and_data(root: Path) -> dict[str, Any]:
    """Validate external DATA_DIR, environment isolation, and git hooks.

    Args:
        root: Project root directory.

    Returns:
        Inspection result for environment and data directory layout.
    """
    findings: list[str] = []
    doctor_script = _fw(root) / "bin" / "doctor.py"
    if doctor_script.exists():
        code, out, _ = run_command([sys.executable, str(doctor_script)], root)
        if code != 0:
            issues = [line.strip() for line in out.splitlines() if line.startswith("-") or "WARN" in line or "FAIL" in line]
            findings.extend(issues[:4])

    env_example = root / ".env.example"
    if not env_example.exists():
        findings.append("缺少 .env.example 環境變數範本。")

    status = "WARN" if findings else "PASS"
    return {
        "category": "環境隔離與 DATA_DIR (Environment & Data Hygiene)",
        "status": status,
        "findings": findings,
    }


def scale_findings(root: Path) -> list[str]:
    """Files the project scale requires (update.sh, SECURITY.md, ...), as errors only (SPEC-003 R0.3).

    Items of higher scales and gaps recorded before `agentctl update` adopted the scale are
    suggestions and are left to `agentctl scale show`.

    Args:
        root: Project root directory.

    Returns:
        Finding lines (empty when the scale library is not installed).
    """
    lib = _fw(root) / "lib"
    if not (lib / "scale.py").is_file():
        return []
    sys.path.insert(0, str(lib))
    import scale  # type: ignore
    from project_config import load_config  # type: ignore

    try:
        config = load_config(root)
        errors, _suggestions = scale.file_findings(root, config)
    except scale.ScaleError as exc:
        return [f"【專案規模】{exc}"]
    found = [f"【專案規模】{line.removeprefix('❌ ')}" for line in errors]
    if scale.project_scale(config) == "system" and hasattr(scale, "mapping_gaps"):  # SPEC-003 R6.2
        found += [f"【OWASP／Twelve-Factor】{gap}（RULE-ARCH-020）" for gap in scale.mapping_gaps(root)]
    return found


def check_iron_laws(root: Path) -> dict[str, Any]:
    """Validate compliance with core iron laws, especially Rule 14 and Rule 13.

    Args:
        root: Project root directory.

    Returns:
        Inspection result for Iron Rules.
    """
    findings: list[str] = []

    # Check Rule 14: One-click installation and update documentation
    has_install_script = (
        (root / "install.sh").exists()
        or (root / "scripts" / "setup_env.py").exists()
        or (_fw(root) / "bin" / "setup_env.py").exists()
    )
    if not has_install_script:
        findings.append("【鐵律 14】缺少一鍵安裝腳本（建議提供 ./install.sh 或 agentctl setup）。")

    readme = root / "README.md"
    if readme.exists():
        readme_text = readme.read_text(encoding="utf-8")
        if "安裝" not in readme_text and "Install" not in readme_text:
            findings.append("【鐵律 14】README.md 缺少清晰的安裝步驟說明。")
        if "更新" not in readme_text and "Update" not in readme_text:
            findings.append("【鐵律 14】README.md 缺少後期平滑更新說明。")
    else:
        findings.append("【鐵律 14】缺少 README.md 說明文件。")

    findings += scale_findings(root)

    # Check Rule 9: 127.0.0.1 binding (no 0.0.0.0)
    src_dir = root / "src"
    if src_dir.exists():
        for file in src_dir.rglob("*.py"):
            text = file.read_text(encoding="utf-8", errors="ignore")
            if 'bind="0.0.0.0"' in text or 'host="0.0.0.0"' in text:
                findings.append(f"【鐵律 9】{file.relative_to(root)} 綁定 0.0.0.0，本機服務只可綁定 127.0.0.1。")
                break

    status = "WARN" if findings else "PASS"
    return {
        "category": "核心鐵律檢核 (Core Iron Laws Compliance)",
        "status": status,
        "findings": findings,
    }


ACTIVE_TASK_STATUSES = {"open", "in_progress", "handed_off", "waiting_user", "deferred"}


def _fw(root: Path) -> Path:
    """The framework folder serving `root`: its own `.agents` when it carries `.agents/bin`, else this shared copy (SPEC-009).

    Args:
        root: Project root being scanned.

    Returns:
        A folder holding `bin/` and `lib/`.
    """
    own = root / ".agents"
    return own if (own / "bin").is_dir() else Path(__file__).resolve().parents[1]


def _git_out(root: Path, *args: str) -> str:
    """Run a git command and return its stripped stdout (empty on failure).

    Args:
        root: Repository root.
        *args: Git arguments.

    Returns:
        Standard output, or `""` when git fails.
    """
    code, out, _ = run_command(["git", *args], root)
    return out.strip() if code == 0 else ""


def _declared_version(root: Path) -> str:
    """Read the project version from `pyproject.toml` or `package.json`.

    Args:
        root: Project root directory.

    Returns:
        Version string, or `""` when none is declared.
    """
    pyproject = root / "pyproject.toml"
    if pyproject.exists():
        match = re.search(r'(?m)^version\s*=\s*"([^"]+)"', pyproject.read_text(encoding="utf-8"))
        if match:
            return match.group(1)
    package = root / "package.json"
    if package.exists():
        try:
            return str(json.loads(package.read_text(encoding="utf-8")).get("version", ""))
        except ValueError:
            return ""
    return ""


def version_consistency_issues(root: Path) -> list[str]:
    """Check that the declared version has a CHANGELOG section and (once the repo releases) a git tag.

    In the template also compare `FRAMEWORK_VERSION` (SPEC-003 R1.7, R1.10). Version 0.1.0 of a
    project that has never released is not reported.

    Args:
        root: Project root directory.

    Returns:
        Human-readable problems; empty when consistent.
    """
    version = _declared_version(root)
    if not version:
        return []
    problems: list[str] = []
    lib = _fw(root) / "lib" / "project_config.py"
    if (root / "src" / "project_template").exists() and lib.exists():
        match = re.search(r'FRAMEWORK_VERSION\s*=\s*"([^"]+)"', lib.read_text(encoding="utf-8"))
        if match and match.group(1) != version:
            problems.append(f"FRAMEWORK_VERSION ({match.group(1)}) 與 pyproject.toml ({version}) 不一致。")
    tags = _git_out(root, "tag", "--list", "v*").split()
    if version == "0.1.0" and not tags:
        return problems
    changelog = root / "CHANGELOG.md"
    text = changelog.read_text(encoding="utf-8") if changelog.exists() else ""
    if f"## [{version}]" not in text:
        problems.append(f"版本 {version} 在 CHANGELOG.md 沒有對應的段落（請用 `agentctl finish --tag` 發版，不要手改版號）。")
    if f"v{version}" not in tags:
        problems.append(f"版本 {version} 沒有對應的 git 標籤 v{version}。")
    return problems


def unattributed_commit_issues(root: Path) -> list[str]:
    """Report commits since the latest tag that were not made with `agentctl commit` (SPEC-008 R7).

    The handoff board no longer changes on every commit, so the old "commits skipped the board"
    check (SPEC-003 R1.9) is replaced by its purpose: every commit carries an `Agent:` trailer.
    Commits authored by a bot (`dependabot[bot]`, merged on GitHub) are left out: they cannot use agentctl.

    Args:
        root: Project root directory.

    Returns:
        One hint listing up to five such commits, else nothing.
    """
    if not _git_out(root, "rev-parse", "--verify", "-q", "HEAD"):
        return []
    tag = _git_out(root, "describe", "--tags", "--abbrev=0")
    span = [f"{tag}..HEAD"] if tag else ["-n", "50", "HEAD"]
    log = _git_out(root, "log", "--no-merges", "--format=%h%x1f%an%x1f%B%x1e", *span)
    rows = [entry.strip().split("\x1f", 2) for entry in log.split("\x1e") if entry.count("\x1f") >= 2]
    missing = [sha for sha, author, body in rows  # bots (Dependabot PRs merged on GitHub) cannot use agentctl; Refs: ISSUE-065
               if not author.endswith("[bot]") and not re.search(r"^Agent:\s*\S", body, re.M)]
    if not missing:
        return []
    return [f"有 {len(missing)} 個 commit 沒有用 `agentctl commit` 提交（缺 Agent: 署名：{', '.join(missing[:5])}）；之後請改用 `agentctl commit`。"]


def task_board_issues(root: Path) -> list[str]:
    """Compare active task cards with the tasks listed on the board's live section (SPEC-003 R1.4).

    Args:
        root: Project root directory.

    Returns:
        Mismatches between task cards and the board.
    """
    board = root / ".agents" / "handoff" / "LATEST.md"
    folder = root / ".agents" / "tasks"
    if not board.exists() or not folder.exists():
        return []
    text = board.read_text(encoding="utf-8")
    live = text.split("<!-- LIVE_STATE_START -->", 1)[-1].split("<!-- LIVE_STATE_END -->", 1)[0]
    on_board = set(re.findall(r"\*\*(TASK-\d+)\*\*", live))
    active = set()
    for card in folder.glob("TASK-*.json"):
        try:
            data = json.loads(card.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if data.get("status", "open") in ACTIVE_TASK_STATUSES:
            active.add(str(data.get("id")))
    problems = [f"{t} 是進行中的任務卡，但交接看板沒有列出（任務狀態只能經 `agentctl task` 修改）。" for t in sorted(active - on_board)]
    problems += [f"交接看板列出 {t}，但任務卡已結束或不存在。" for t in sorted(on_board - active)]
    return problems


def hardcoded_version_issues(root: Path) -> list[str]:
    """Tests that spell out the current version break at the next release (SPEC-004 R1.6).

    Args:
        root: Project root directory.

    Returns:
        `path:line` findings; empty when none or when the release helpers are not installed.
    """
    version = _declared_version(root)
    lib = _fw(root) / "lib"
    if not version or not (lib / "release_tools.py").exists():
        return []
    sys.path.insert(0, str(lib))
    import release_tools  # noqa: E402  (framework library of the checked project)

    return release_tools.hardcoded_version_findings(root, version)


def check_records(root: Path) -> dict[str, Any]:
    """Check version consistency, board freshness and task/board agreement.

    Args:
        root: Project root directory.

    Returns:
        Inspection result; FAIL when task cards and the board disagree, WARN for other findings.
    """
    task_findings = task_board_issues(root)
    hardcoded = hardcoded_version_issues(root)
    findings = version_consistency_issues(root) + unattributed_commit_issues(root) + task_findings + hardcoded
    status = "FAIL" if task_findings or hardcoded else "WARN" if findings else "PASS"
    return {"category": "紀錄與版本一致性 (Records & Versions)", "status": status, "findings": findings}


def check_tests(root: Path, skip: bool = False) -> dict[str, Any]:
    """Execute the project test command to verify offline test health.

    Args:
        root: Project root directory.
        skip: Whether to skip running tests.

    Returns:
        Inspection result for the test suite.
    """
    if skip:
        return {
            "category": "離線測試套件 (Offline Tests)",
            "status": "SKIP",
            "findings": ["測試執行已略過 (--skip-tests)。"],
        }

    config_file = root / ".agents" / "project.toml"
    test_cmd = "uv run python -m unittest discover -s tests -t . -b"
    if config_file.exists():
        match = re.search(r'test\s*=\s*"([^"]+)"', config_file.read_text(encoding="utf-8"))
        if match and match.group(1).strip():
            test_cmd = match.group(1).strip()

    proc = subprocess.run(test_cmd, shell=True, cwd=root, capture_output=True, text=True, check=False)
    findings: list[str] = []
    if proc.returncode != 0:
        error_lines = [l for l in (proc.stdout + proc.stderr).splitlines() if "FAIL" in l or "ERROR" in l]
        findings.extend(error_lines[:3] or ["測試未全數通過。"])

    status = "PASS" if proc.returncode == 0 else "FAIL"
    return {
        "category": "離線測試套件 (Offline Tests)",
        "status": status,
        "findings": findings,
    }


def calculate_score(checks: list[dict[str, Any]]) -> tuple[int, str]:
    """Calculate the overall compliance score and letter grade.

    Args:
        checks: List of inspection results.

    Returns:
        Tuple of (score, grade).
    """
    score = 100
    for check in checks:
        st = check["status"]
        if st == "FAIL":
            score -= 25
        elif st == "WARN":
            score -= 8

    score = max(0, min(100, score))
    if score >= 95:
        grade = "A+ (完美合規)"
    elif score >= 85:
        grade = "A (良好)"
    elif score >= 70:
        grade = "B (需調整)"
    elif score >= 50:
        grade = "C (多項違規)"
    else:
        grade = "F (嚴重不合規)"
    return score, grade


def format_report(root: Path, checks: list[dict[str, Any]], score: int, grade: str) -> str:
    """Format human-readable CLI report.

    Args:
        root: Project root directory.
        checks: List of check outputs.
        score: Total score.
        grade: Total grade.

    Returns:
        Terminal report string.
    """
    lines: list[str] = [
        "=" * 64,
        "🔍 專案架構合規與母版同步全面掃描報告",
        f"📂 專案目錄: {root.name}",
        f"🎯 綜合評分: {score} / 100 ➔ {grade}",
        "=" * 64,
        "",
    ]

    icons = {"PASS": "✅", "WARN": "⚠️", "FAIL": "❌", "SKIP": "⏭️"}
    for c in checks:
        icon = icons.get(c["status"], "ℹ️")
        lines.append(f"{icon} 【{c['status']}】 {c['category']}")
        for f in c.get("findings", []):
            lines.append(f"     • {f}")
        lines.append("")

    lines.append("-" * 64)
    lines.append("🛠️ 建議改善動作 (Next Steps):")
    has_issues = any(c["status"] in ("WARN", "FAIL") for c in checks)
    if not has_issues:
        lines.append("  🎉 專案各項架構、規範與鐵律落實均已完全合規，狀態極佳！")
    else:
        lines.append("  1. 同步母版最新規範: python3 scripts/agentctl.py update")
        lines.append("  2. 自動修復環境配置: python3 scripts/agentctl.py doctor --fix")
        lines.append("  3. 執行程式碼複查:   python3 scripts/agentctl.py check")
        lines.append("  4. 驗證離線測試:     uv run python -m unittest discover -s tests -t . -b")
    lines.append("=" * 64)
    return "\n".join(lines)


def auto_fix(root: Path) -> None:
    """Execute common safe automatic fixes.

    Args:
        root: Project root directory.
    """
    print(t('scan.fixing'))
    run_command([sys.executable, str(root / "scripts" / "agentctl.py"), "doctor", "--fix"], root)
    run_command([sys.executable, str(root / "scripts" / "agentctl.py"), "sync"], root)
    run_command([sys.executable, str(root / "scripts" / "agentctl.py"), "tree"], root)
    print(t('scan.fixed'))


def parse_args() -> argparse.Namespace:
    """Parse command line arguments.

    Returns:
        Parsed arguments namespace.
    """
    parser = argparse.ArgumentParser(description="專案架構合規與母版同步掃描工具")
    parser.add_argument("--fix", action="store_true", help="自動執行可安全修復之項目")
    parser.add_argument("--json", action="store_true", help="輸出 JSON 格式")
    parser.add_argument("--skip-tests", action="store_true", help="略過執行測試套件")
    parser.add_argument("--strict", action="store_true", help="若有任何警示或錯誤則回傳非 0 退出碼")
    parser.add_argument("--records", action="store_true", help="只檢查版本、交接看板與任務卡一致性（agentctl check 使用）")
    return parser.parse_args()


def main() -> int:
    """Main CLI entrypoint.

    Returns:
        Process exit code.
    """
    args = parse_args()
    root = find_root()

    if args.fix:
        auto_fix(root)
    if args.records:
        result = check_records(root)
        for finding in result["findings"]:
            print(("❌ " if result["status"] == "FAIL" else "⚠️ ") + finding)
        return 1 if result["status"] == "FAIL" else 0

    checks = [
        check_framework_status(root),
        check_architecture_and_code(root),
        check_dependency_graph(root),
        check_environment_and_data(root),
        check_iron_laws(root),
        check_records(root),
        check_tests(root, skip=args.skip_tests),
    ]

    score, grade = calculate_score(checks)

    if args.json:
        data = {
            "project": root.name,
            "score": score,
            "grade": grade,
            "checks": checks,
        }
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(format_report(root, checks, score, grade))

    if args.strict and (score < 90 or any(c["status"] == "FAIL" for c in checks)):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
