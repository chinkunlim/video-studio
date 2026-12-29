#!/usr/bin/env python3
"""Pre-push scan of every commit about to leave this computer (SPEC-003 R2.1, R2.8).

Purpose:
    `.agents/hooks/pre-push` pipes git's ref lines into this script after the user agreed to
    push. Each outgoing commit is scanned on its own, so a key added in one commit and removed in
    the next is still caught (it stays in history).

Engines:
    - gitleaks (installed through `brew bundle --file Brewfile`): built-in rules plus the project
      `.gitleaks.toml` (email / Taiwan phone / Taiwan national ID). False positives are registered
      by fingerprint in `.gitleaksignore`.
    - Fallback when gitleaks is missing: `secret_rules.py` patterns on the added lines. The push is
      still blocked on findings, and the output says to install gitleaks.

Policy:
    Secrets, phone numbers and national IDs always block. Emails block in public repos
    (`[project] visibility = "public"`) and only warn in private ones. Output shows the commit,
    file, line and rule; secret values are always masked.

Commit time (R-08, ISSUE-018):
    `--staged` scans the staged changes with the same gitleaks config, so a finding gitleaks would
    block at push time is blocked at commit time instead. Without gitleaks it does nothing: the
    pre-commit hook's built-in patterns already ran.

Usage:
    git pre-push hook:  python3 .agents/bin/push_scan.py < (git's stdin)
    git pre-commit hook: python3 .agents/bin/push_scan.py --staged
    manual:             python3 .agents/bin/push_scan.py --range origin/main..HEAD
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))
from messages import t  # noqa: E402

import project_config as pc  # noqa: E402
import rule_registry  # noqa: E402
import secret_rules  # noqa: E402

logger = logging.getLogger(__name__)
ZERO = "0" * 40
HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
BASE_CONFIG = FW / "lib" / "gitleaks-base.toml"


@dataclass(frozen=True)
class Finding:
    """One outgoing secret or piece of personal data.

    Attributes:
        commit: Commit id (full).
        path: Repo-relative file path.
        line: Line number in that commit's version of the file.
        kind: `secret`, `email`, `phone` or `national-id`.
        label: Human-readable rule name.
        masked: Masked value (never the original).
    """

    commit: str
    path: str
    line: int
    kind: str
    label: str
    masked: str


def git(*args: str) -> str:
    """Run git in the project root.

    Args:
        *args: git arguments.

    Returns:
        Standard output ("" on failure).
    """
    import gitrun  # noqa: E402  (framework library: the one git runner)

    return gitrun.out(ROOT, *args, strip=False)


def git_checked(*args: str) -> str | None:
    """Run git in the project root, telling a failure apart from empty output (ISSUE-079).

    Args:
        *args: git arguments.

    Returns:
        Standard output, or None when git failed.
    """
    import gitrun  # noqa: E402  (framework library: the one git runner)

    return gitrun.checked(ROOT, *args, strip=False)


def ranges_from_stdin(text: str) -> list[list[str]]:
    """Turn pre-push stdin lines into `git rev-list` arguments.

    Args:
        text: Lines `<local ref> <local sha> <remote ref> <remote sha>`.

    Returns:
        One argument list per pushed ref (deleted refs are skipped). A remote commit this clone does not
        have (someone else pushed) cannot bound the range, so the scan covers every commit no remote branch
        has yet (ISSUE-079).
    """
    ranges = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) != 4 or parts[1] == ZERO:
            continue
        local, remote = parts[1], parts[3]
        known = remote != ZERO and git_checked("cat-file", "-e", f"{remote}^{{commit}}") is not None
        ranges.append([f"{remote}..{local}"] if known else [local, "--not", "--remotes"])
    return ranges


def outgoing_commits(ranges: list[list[str]]) -> list[str] | None:
    """List the commits that would be pushed, oldest first, without duplicates.

    Args:
        ranges: Output of `ranges_from_stdin()` or `[["A..B"]]`.

    Returns:
        Commit ids, or None when git could not list them (the caller blocks the push: ISSUE-079).
    """
    seen: list[str] = []
    for args in ranges:
        listed = git_checked("rev-list", "--reverse", *args)
        if listed is None:
            logger.warning("rev-list failed for %s", args)
            return None
        for sha in listed.split():
            if sha not in seen:
                seen.append(sha)
    return seen


def _classify(label: str) -> str:
    """Map a rule label to a finding kind.

    Args:
        label: Rule id or label.

    Returns:
        `email`, `phone`, `national-id` or `secret`.
    """
    low = label.lower()
    return next((k for k in ("email", "phone", "national-id") if k in low), "secret")


def scan_commit_fallback(sha: str) -> list[Finding]:
    """Scan the lines one commit adds, using the built-in patterns.

    Args:
        sha: Commit id.

    Returns:
        Findings in that commit; a commit git cannot show is reported as one finding (fail closed, ISSUE-079).
    """
    findings: list[Finding] = []
    path, line_no = "", 0
    diff = git_checked("show", "--format=", "--unified=0", "--no-color", "--no-renames", "--no-ext-diff", sha)
    if diff is None:
        return [Finding(sha, "-", 0, "secret", "git show failed", "-")]
    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            path = raw[6:] if raw.startswith("+++ b/") else ""
            continue
        hunk = HUNK_RE.match(raw)
        if hunk:
            line_no = int(hunk.group(1))
            continue
        if not raw.startswith("+") or not path:
            continue
        text = raw[1:]
        hits = [("secret", *h) for h in secret_rules.secret_findings(text)]
        hits += [(kind, kind, masked) for kind, masked in secret_rules.pii_findings(text)]
        findings += [Finding(sha, path, line_no, kind, label, masked) for kind, label, masked in hits]
        line_no += 1
    return findings


def gitleaks_config(scratch: Path | None = None) -> Path | None:
    """Pick the gitleaks configuration file.

    A project's `.gitleaks.toml` extends `.agents/lib/gitleaks-base.toml`; when the project keeps
    no framework copy (external mode, SPEC-009) that path is rewritten to the shared base config
    in a temporary copy, so the project's own rules still apply.

    Args:
        scratch: Folder for that temporary copy; None returns the project file unchanged.

    Returns:
        Project `.gitleaks.toml` (or its rewritten copy), else the framework base config, else None.
    """
    project = ROOT / ".gitleaks.toml"  # Refs: ISSUE-021
    relative = ".agents/lib/gitleaks-base.toml"
    if project.is_file() and scratch is not None and not (ROOT / relative).is_file():
        text = project.read_text(encoding="utf-8")
        if relative in text:
            copy = scratch / "gitleaks.toml"
            copy.write_text(text.replace(f'"{relative}"', json.dumps(str(BASE_CONFIG))), encoding="utf-8")
            return copy
    return next((p for p in (project, BASE_CONFIG) if p.is_file()), None)


def _gitleaks_report(exe: str, scope: list[str]) -> list[dict] | None:
    """Run one gitleaks scan of the project and read its JSON report.

    Args:
        exe: Path of the gitleaks binary.
        scope: What to scan, e.g. `["--log-opts", "A..B"]` or `["--staged", "--pre-commit"]`.

    Returns:
        Report entries, or None when gitleaks failed to run.
    """
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.json"
        cmd = [exe, "git", "--no-banner", "--redact", "--exit-code", "0", "--report-format", "json",
               "--report-path", str(report), *scope]
        config = gitleaks_config(Path(tmp))
        cmd += ["--config", str(config)] if config else []
        res = subprocess.run([*cmd, str(ROOT)], cwd=ROOT, capture_output=True, text=True, check=False)
        if res.returncode != 0 or not report.exists():
            logger.warning("gitleaks failed rc=%s: %s", res.returncode, res.stderr.strip()[-300:])
            return None
        return list(json.loads(report.read_text(encoding="utf-8") or "[]"))


def _finding(item: dict) -> Finding:
    """Turn one gitleaks report entry into a Finding (value masked).

    Args:
        item: gitleaks JSON entry.

    Returns:
        The finding.
    """
    rule = str(item.get("RuleID", "secret"))
    return Finding(str(item.get("Commit", "")), str(item.get("File", "")), int(item.get("StartLine", 0)),
                   _classify(rule), rule, secret_rules.mask(str(item.get("Secret", ""))))


def scan_with_gitleaks(exe: str, ranges: list[list[str]]) -> list[Finding] | None:
    """Scan the outgoing commits with gitleaks.

    Args:
        exe: Path of the gitleaks binary.
        ranges: rev-list argument lists.

    Returns:
        Findings, or None when gitleaks failed to run (the caller then uses the fallback).
    """
    findings: list[Finding] = []
    for args in ranges:
        report = _gitleaks_report(exe, ["--log-opts", " ".join(args)])
        if report is None:
            return None
        findings += [_finding(item) for item in report]
    return findings


def is_public() -> bool:
    """Whether `[project] visibility` is public.

    Returns:
        True for a public repository.
    """
    return str(pc.load_config(ROOT).get("project", {}).get("visibility", "private")).lower() == "public"


def run_staged() -> int:
    """Scan the staged changes with gitleaks before a commit (R-08, ISSUE-018).

    The pre-commit hook has already run its built-in patterns, so without gitleaks (or when it
    fails) this stays silent and lets the commit through; the push-time scan still applies.

    Returns:
        1 when the commit must be blocked, else 0 (the hook records the rule hit).
    """
    exe = shutil.which("gitleaks")
    report = _gitleaks_report(exe, ["--staged", "--pre-commit"]) if exe else None
    if report is None:
        return 0
    block, warn = blocking([_finding(item) for item in report], is_public())
    if warn:
        print_findings("⚠️  [RULE-SEC-002] 暫存的變更含 email（私人 repo 只警告；公開 repo 會擋下）：", warn)
    if not block:
        return 0
    print_findings("❌ [PRE-COMMIT BLOCKED] 暫存的變更含秘密或個資（gitleaks，和推送前同一套規則）：", block)
    print(t('push.secret_fix', ROOT))
    return 1


def blocking(findings: list[Finding], public: bool) -> tuple[list[Finding], list[Finding]]:
    """Split findings into those that block the push and those that only warn.

    Args:
        findings: All findings.
        public: Whether the repo is public.

    Returns:
        `(blocking, warnings)`.
    """
    block = [f for f in findings if f.kind != "email" or public]
    return block, [f for f in findings if f not in block]


def print_findings(title: str, findings: list[Finding]) -> None:
    """Print findings grouped by commit (values masked).

    Args:
        title: Heading line.
        findings: Findings to show.
    """
    print(title)
    for f in findings:
        print(f"   {f.commit[:8] or 'staged'}  {f.path}:{f.line}  {f.label}  {f.masked}")


def run(ranges: list[list[str]]) -> int:
    """Scan the outgoing commits and print the verdict.

    Args:
        ranges: rev-list argument lists.

    Returns:
        1 when the push must be blocked, else 0.
    """
    commits = outgoing_commits(ranges)
    if commits is None:
        print(t('push.scan_unreadable', ROOT, detail=" ".join(" ".join(r) for r in ranges)[:120]))
        return 1
    if not commits:
        return 0
    exe = shutil.which("gitleaks")
    findings = scan_with_gitleaks(exe, ranges) if exe else None
    engine = "gitleaks"
    if findings is None:
        engine = "內建規則（備用）"
        findings = [f for sha in commits for f in scan_commit_fallback(sha)]
    block, warn = blocking(findings, is_public())
    if warn:
        print_findings("⚠️  [RULE-SEC-002] 要推送的 commit 含 email（私人 repo 只警告；公開 repo 會擋下）：", warn)
    if not exe:
        print(t('push.no_gitleaks', ROOT))
    if not block:
        print(t('push.scan_ok', ROOT, commits_count=len(commits), engine=engine))
        return 0
    checks = sorted({"pre-push:pii" if f.kind != "secret" else "pre-push:secrets" for f in block})
    rule_registry.log_rule_hits(ROOT, [rule_registry.describe(c)[0] for c in checks], source="pre-push")
    print_findings(f"❌ [PRE-PUSH BLOCKED] 要推送的 commit 含秘密或個資（{engine}）：", block)
    print(t('push.history_fix', ROOT))
    return 1


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and scan.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser(description="推送前掃描要送出的 commit 是否含秘密或個資")
    parser.add_argument("--range", help="手動指定範圍，例如 origin/main..HEAD（預設讀 pre-push 的 stdin）")
    parser.add_argument("--staged", action="store_true", help="commit 前用 gitleaks 掃暫存區（pre-commit 使用）")
    args = parser.parse_args(argv)
    if args.staged:
        return run_staged()
    ranges = [[args.range]] if args.range else ranges_from_stdin(sys.stdin.read())
    return run(ranges)


if __name__ == "__main__":
    raise SystemExit(main())
