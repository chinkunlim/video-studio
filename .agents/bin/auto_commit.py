#!/usr/bin/env python3
"""Local git commit tool with agent attribution, changelog entries and secret scanning.

Purpose:
    Lets any AI agent commit its work in one command while keeping a consistent,
    traceable history: who (agent/model) changed what, and for which task.

What one run does:
    1. Refreshes the directory tree (`update_tree.py`).
    2. Collects changed files (optionally limited by `--task` or `--paths`).
    3. Infers a Conventional Commit subject (`feat(services): ...`) unless `-m` is given.
    4. Adds one fragment file under `changelog.d/` (SPEC-008; skipped for `--bump none`,
       test-only commits and commits that only touch the handoff board / task cards). The version number is NOT bumped here: releasing is a
       separate, deliberate step (`agentctl finish --tag`).
    5. Stages exactly the collected files, scans the staged diff for secrets, and commits
       with trailers: `Agent:`, `Model:`, `Task:`, `Version:` (current base), `Co-Authored-By:`.
    If staging, scanning or committing fails, every file this tool edited is restored.

Usage:
    python3 scripts/agentctl.py commit --agent claude-code --model claude-opus-5-5
    python3 scripts/agentctl.py commit --task TASK-001 -m "fix(api): handle timeout"
    python3 scripts/agentctl.py commit --dry-run
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))

from project_config import (  # noqa: E402
    SECRET_PATTERNS,
    detect_layer,
    git_changed_files,
    load_config,
    read_version,
    resolve_agent_identity,
)
from changelog_fragments import FRAGMENT_DIR, TEMPLATE, write_fragment  # noqa: E402
import messages  # noqa: E402

CHANGELOG_FILE = ROOT / "CHANGELOG.md"
GENERATED_FILES = ("AGENTS.md", "docs/architecture/PROJECT_TREE.md")
ALWAYS_IN_SCOPE = (".agents/handoff/", ".agents/tasks/", "CHANGELOG.md", f"{FRAGMENT_DIR}/", *GENERATED_FILES)
SECTION_MAP = {"feat": "Added", "fix": "Fixed", "docs": "Documentation", "refactor": "Changed", "test": "Testing", "chore": "Chore"}
DEPENDENCY_FILES = ("pyproject.toml", "uv.lock", "requirements.txt", "package.json", "package-lock.json", ".python-version", "Cargo.toml", "go.mod")


@dataclass
class CommitPlan:
    """Everything decided before touching git, shared between the helper steps."""

    agent: str
    model: str
    task: str
    commit_type: str
    scope: str
    summary: str
    bullets: list[str]
    bump: str
    version: str
    changes: list[tuple[str, str]] = field(default_factory=list)
    trailers: list[str] = field(default_factory=list)  # e.g. `Reason: ...`, `Refs: ISSUE-012` (SPEC-003 S23)


class FileSnapshot:
    """Remember original file contents so failed commits can be rolled back."""

    def __init__(self) -> None:
        """Start with no saved files."""
        self._saved: dict[Path, bytes | None] = {}

    def save(self, path: Path) -> None:
        """Record the current content of `path` (once) before it is modified.

        Args:
            path: File that is about to be written or created.
        """
        if path not in self._saved:
            self._saved[path] = path.read_bytes() if path.exists() else None

    def created(self, path: Path) -> None:
        """Record a file this commit just created, so a rollback deletes it.

        Args:
            path: The new file.
        """
        self._saved.setdefault(path, None)

    def restore(self) -> None:
        """Put every recorded file back to its original content (deleting new files)."""
        for path, content in self._saved.items():
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(content)


def run_git(args: list[str], check: bool = True) -> str:
    """Run a git command in the project root.

    Args:
        args: Arguments after `git`.
        check: Raise `CalledProcessError` on a non-zero exit code.

    Returns:
        Standard output with trailing whitespace removed (leading spaces are kept).
    """
    res = subprocess.run(["git", *args], cwd=ROOT, text=True, capture_output=True, check=check)
    return res.stdout.rstrip()


def has_head() -> bool:
    """Tell whether the repository already has at least one commit.

    Returns:
        True when `HEAD` resolves to a commit.
    """
    return subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=ROOT, capture_output=True).returncode == 0


def ensure_git_repo() -> None:
    """Initialise a git repository with a `main` branch when none exists."""
    if not (ROOT / ".git").exists():
        run_git(["init", "-b", "main"])


def in_scope(rel_path: str, prefixes: list[str]) -> bool:
    """Check whether a changed file belongs to the requested scope.

    Args:
        rel_path: Repo-relative POSIX path.
        prefixes: Allowed path prefixes; framework bookkeeping files are always allowed.

    Returns:
        True when the file should be committed.
    """
    if any(rel_path == a or rel_path.startswith(a) for a in ALWAYS_IN_SCOPE):
        return True
    norm = rel_path.strip("/")
    return any(norm == p.strip("/") or norm.startswith(p.strip("/") + "/") for p in prefixes)


def resolve_task_scopes(task_id: str) -> list[str]:
    """Read the `paths` of a task card.

    Args:
        task_id: Task ID such as `TASK-001`.

    Returns:
        The task's paths, or an empty list when the task does not exist.
    """
    tasks_dir = ROOT / ".agents" / "tasks"
    for f in sorted(tasks_dir.glob("TASK-*.json")) if tasks_dir.exists() else []:
        if f.name.upper().startswith(task_id.upper() + "-") or f.name.upper() == f"{task_id.upper()}.JSON":
            return list(json.loads(f.read_text(encoding="utf-8")).get("paths", []))
    return []


def collect_changes(prefixes: list[str]) -> list[tuple[str, str]]:
    """List changed files, limited to `prefixes` when any are given.

    Args:
        prefixes: Path prefixes from `--paths` / `--task`; empty means every change.

    Returns:
        List of `(status, path)` pairs.
    """
    changes = git_changed_files(ROOT)
    return [c for c in changes if in_scope(c[1], prefixes)] if prefixes else changes


def print_left_out(changes: list[tuple[str, str]]) -> list[str]:
    """Warn about changed files that a commit limited by `--task` / `--paths` does not include (ISSUE-057).

    A task card's paths are written when the task starts; files added later are easy to miss, and the
    commit then looks complete but leaves the repository broken at that point.

    Args:
        changes: The changes this commit includes.

    Returns:
        The changed paths left out (also printed, at most 15 by name).
    """
    included = {path for _, path in changes}
    left = [path for _, path in git_changed_files(ROOT)
            if path not in included and not _bookkeeping(path) and not path.startswith("docs/history/")]  # autosaves
    if left:
        shown = "、".join(left[:15]) + (f"…（共 {len(left)} 個）" if len(left) > 15 else "")
        print(messages.t("commit.left_out", ROOT, count=len(left), files=shown))
    return left


def scan_secrets_in_diff(diff_text: str) -> list[str]:
    """Find likely credentials on added lines of a unified diff.

    Args:
        diff_text: Output of `git diff`.

    Returns:
        Human-readable findings (the matched line is truncated).
    """
    findings: list[str] = []
    for line in diff_text.splitlines():
        if not line.startswith("+") or line.startswith("+++"):
            continue
        for pattern, label in SECRET_PATTERNS:
            if re.search(pattern, line):
                findings.append(f"疑似 {label}: {line[:60]}...")
                break
    return findings


def _classify(paths: list[str], config: dict) -> tuple[list[str], set[str]]:
    """Map changed paths to commit scopes and broad categories.

    Args:
        paths: Changed repo-relative paths.
        config: Loaded project configuration.

    Returns:
        Tuple of scope names (in order) and categories from {src, test, docs, tooling}.
    """
    rules = (
        (lambda p: p.startswith("docs/adr"), "adr", "docs"),
        (lambda p: p.startswith("docs/known-issues"), "issues", "docs"),
        (lambda p: p.startswith("docs/"), "docs", "docs"),
        (lambda p: p.startswith(("test/", "tests/")), "test", "test"),
        (lambda p: p.startswith(".agents/skills"), "skills", "tooling"),
        (lambda p: p in DEPENDENCY_FILES, "deps", "tooling"),
        (lambda p: p.startswith(("scripts/", "dev/", ".agents/")), "tooling", "tooling"),
    )
    scopes: list[str] = []
    kinds: set[str] = set()
    for p in paths:
        layer = detect_layer(p, config)
        if layer:
            scopes.append(layer)
            kinds.add("src")
            continue
        for matcher, scope, kind in rules:
            if matcher(p):
                scopes.append(scope)
                kinds.add(kind)
                break
    return list(dict.fromkeys(scopes)), kinds


def _bookkeeping(path: str) -> bool:
    """Tell whether a path is release bookkeeping rather than a real change.

    Args:
        path: Repository-relative path.

    Returns:
        True for the CHANGELOG, its fragments and generated files.
    """
    return path in ("CHANGELOG.md", *GENERATED_FILES) or path.startswith(f"{FRAGMENT_DIR}/")


def infer_commit_metadata(changes: list[tuple[str, str]], diff_text: str, config: dict) -> tuple[str, str, str, list[str], str]:
    """Infer a Conventional Commit type, scope, subject, body bullets and version bump.

    Args:
        changes: `(status, path)` pairs that will be committed.
        diff_text: Diff of those changes (used to spot fixes and ADR/ISSUE/TASK references).
        config: Loaded project configuration.

    Returns:
        Tuple `(commit_type, scope, summary, bullets, bump)`.
    """
    paths = [p for _, p in changes]
    added = [p for st, p in changes if "A" in st or "?" in st]
    meaningful = [p for p in paths if not _bookkeeping(p) and not p.startswith(".agents/")]
    scopes, kinds = _classify(meaningful or paths, config)
    scope = scopes[0] if len(scopes) == 1 else ("/".join(scopes[:2]) if scopes else "project")
    refs = sorted(set(re.findall(r"\b(?:ADR|ISSUE|TASK)-\d{3}\b", diff_text + " " + " ".join(paths))))

    if "src" in kinds:
        if any(detect_layer(p, config) for p in added):
            commit_type, bump, action = "feat", "minor", f"add {scope} module"
        elif re.search(r"\b(fix|bug|error)\b|修復|修正", diff_text, re.I):
            commit_type, bump, action = "fix", "patch", f"fix {scope} logic"
        else:
            commit_type, bump, action = "feat", "patch", f"update {scope}"
    elif kinds == {"test"}:
        commit_type, bump, action = "test", "none", "update automated tests"
    elif "docs" in kinds and "tooling" not in kinds:
        commit_type, bump, action = "docs", "patch", f"update {scope} documentation"
    else:
        commit_type, bump, action = "chore", "patch", f"update {scope} tooling and config"
    if not meaningful:  # only handoff board / task cards / generated files: not a release note
        bump = "none"

    summary = f"{commit_type}({scope}): {action}" + (f" ({', '.join(refs)})" if refs else "")
    bullets = []
    for st, p in changes[:10]:
        if _bookkeeping(p):
            continue
        label = "add" if ("A" in st or "?" in st) else ("delete" if "D" in st else "update")
        bullets.append(f"{label} `{p}`")
    if refs:
        bullets.append(f"refs: {', '.join(refs)}")
    return commit_type, scope, summary, bullets, bump


def refresh_handoff_board(agent: str, snapshot: FileSnapshot) -> list[str]:
    """Bring the handoff board's live section up to date so the commit includes it.

    Without this only task commands updated the board, and every later commit was reported
    as "did not update the handoff board".

    Args:
        agent: Agent making the commit.
        snapshot: Records the original board for rollback when the commit fails.

    Returns:
        `[".agents/handoff/LATEST.md"]` when the board changed, else an empty list.
    """
    board = ROOT / ".agents" / "handoff" / "LATEST.md"
    if not board.exists():
        return []
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import agent_task  # noqa: E402  (same folder; imported here to keep the commit path light)

    snapshot.save(board)
    return [".agents/handoff/LATEST.md"] if agent_task.refresh_board(agent, root=ROOT) else []


def update_changelog(plan: CommitPlan, snapshot: FileSnapshot) -> list[str]:
    """Record this commit as a new fragment in `changelog.d/` (SPEC-008 R1, ADR-010).

    The shared `CHANGELOG.md` is not touched, so parallel sessions never conflict on it;
    `finish --tag` merges the fragments at release.

    Args:
        plan: The commit plan (uses `bump`, `commit_type`, `summary`, `task`, `agent`).
        snapshot: Records the new files so a failed commit deletes them.

    Returns:
        Paths of the new files (the fragment, plus the folder `_TEMPLATE.md` the first time).
    """
    if plan.bump == "none" or not CHANGELOG_FILE.exists():
        return []
    template = ROOT / FRAGMENT_DIR / TEMPLATE
    new_template = not template.exists()
    meta = ([f"`{plan.task}`"] if plan.task else []) + [f"by `@{plan.agent}`"]
    subject = re.sub(r"\s*\[agent:[^\]]+\]", "", plan.summary)
    fragment = write_fragment(ROOT, SECTION_MAP.get(plan.commit_type, "Changed"), f"{subject} ({', '.join(meta)})")
    snapshot.created(fragment)
    written = [fragment]
    if new_template:
        snapshot.created(template)
        written.append(template)
    return [p.relative_to(ROOT).as_posix() for p in written]


def record_gate_block(plan: CommitPlan, changes: list[tuple[str, str]]) -> bool:
    """Stop a fix without an ISSUE or a decision without an ADR, unless a reason was written (SPEC-012).

    Args:
        plan: The commit plan (type, subject, trailers).
        changes: `(status, path)` pairs about to be committed.

    Returns:
        True (and prints what is missing and how to fix it) when the commit must stop.
    """
    import record_gate  # noqa: E402  (.agents/lib is on sys.path)

    watched = [p for _, p in changes if Path(p).name in record_gate.DEP_FILES or p == ".agents/project.toml"]
    diffs = {p: run_git(["diff", "HEAD", "--", p], check=False) if has_head() else "" for p in watched}
    problems = record_gate.commit_problems("\n".join([plan.summary, *plan.trailers]), plan.commit_type, changes, diffs)
    if not problems:
        return False
    print(messages.t("commit.blocked", ROOT, problems="；".join(problems)), file=sys.stderr)
    if any(p.startswith("修正") for p in problems):
        print(messages.t("commit.issue_hint", ROOT), file=sys.stderr)
        print(messages.t("commit.no_issue_hint", ROOT), file=sys.stderr)
    if any(p.startswith("決策") for p in problems):
        print(messages.t("commit.adr_hint", ROOT), file=sys.stderr)
    return True


def foreign_files_block(agent: str, changes: list[tuple[str, str]]) -> bool:
    """Stop when uncommitted files belong to another agent's in-progress task card (SPEC-011 R6).

    Args:
        agent: The agent committing.
        changes: `(status, path)` pairs about to be committed.

    Returns:
        True (and prints the files) when the commit must stop.
    """
    import collab  # noqa: E402  (.agents/lib is on sys.path)

    conflicts = collab.foreign_in_progress_files(ROOT, agent, [path for _, path in changes])
    if not conflicts:
        return False
    print(messages.t("commit.foreign_files", ROOT), file=sys.stderr)
    for task_id, owner, rel in conflicts[:10]:
        print(f"   • {task_id} (@{owner}) ➔ {rel}", file=sys.stderr)
    print(messages.t("commit.foreign_hint", ROOT), file=sys.stderr)
    return True


def build_commit_message(plan: CommitPlan) -> str:
    """Compose the full commit message with body bullets and trailers.

    Args:
        plan: The commit plan.

    Returns:
        Commit message text.
    """
    agent_tag = f"[agent:{plan.agent}]"
    subject = plan.summary if agent_tag in plan.summary else f"{plan.summary} {agent_tag}"
    trailers = [f"Agent: {plan.agent}"]
    trailers += [f"Model: {plan.model}"] if plan.model else []
    trailers += [f"Task: {plan.task}"] if plan.task else []
    trailers += plan.trailers
    trailers.append(f"Version: v{plan.version}")
    safe_agent = re.sub(r"[^a-zA-Z0-9_.-]", "-", plan.agent)
    trailers.append(f"Co-Authored-By: {plan.agent} <agent+{safe_agent}@local>")
    body = "\n".join(f"- {b}" for b in plan.bullets)
    return "\n\n".join(part for part in (subject, body, "\n".join(trailers)) if part)


def unstage(paths: list[str]) -> None:
    """Remove paths from the index without touching the working tree.

    Args:
        paths: Repo-relative paths to unstage.
    """
    if has_head():
        run_git(["reset", "-q", "--", *paths], check=False)
    else:
        run_git(["rm", "-q", "-r", "--cached", "--ignore-unmatch", "--", *paths], check=False)


def stage_scan_commit(plan: CommitPlan, to_stage: list[str], snapshot: FileSnapshot) -> int:
    """Stage files, block on secrets, and create the commit (rolling back on failure).

    Args:
        plan: The commit plan.
        to_stage: Repo-relative paths to stage.
        snapshot: Files to restore if anything fails.

    Returns:
        Process exit code (0 when the commit was created).
    """
    staged = sorted(set(to_stage))
    existing = [p for p in staged if (ROOT / p).exists()]
    ignored = set(git_lines("check-ignore", "--", *existing)) if existing else set()  # e.g. a git-ignored handoff board (ISSUE-047)
    existing = [p for p in existing if p not in ignored]
    missing = [p for p in staged if not (ROOT / p).exists()]
    add = (
        subprocess.run(["git", "add", "-A", "--", *existing], cwd=ROOT, text=True, capture_output=True)
        if existing
        else subprocess.CompletedProcess(args=[], returncode=0, stderr="", stdout="")
    )
    if missing and add.returncode == 0:
        rm_res = subprocess.run(
            ["git", "rm", "-q", "--cached", "--ignore-unmatch", "--", *missing],
            cwd=ROOT,
            text=True,
            capture_output=True,
        )
        if rm_res.returncode != 0:
            add = rm_res
    if add.returncode == 0:
        hits = scan_secrets_in_diff(run_git(["diff", "--cached", "--", *staged], check=False))
        if hits:
            print(messages.t("commit.secret_block", ROOT, hits="\n  - ".join(hits)), file=sys.stderr)
            add = subprocess.CompletedProcess(args=[], returncode=1, stderr="")
    result = add if add.returncode != 0 else subprocess.run(
        ["git", "commit", "-m", build_commit_message(plan)], cwd=ROOT, text=True, capture_output=True
    )
    if result.returncode != 0:
        unstage(staged)
        snapshot.restore()
        print(messages.t("commit.failed_restored", ROOT, output=(result.stderr or "") + (getattr(result, "stdout", "") or "")), file=sys.stderr)
        return 1
    print(messages.t("commit.done", ROOT, sha=run_git(['rev-parse', '--short', 'HEAD']), summary=plan.summary))
    return 0


CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def warn_if_not_english(message: str) -> None:
    """Remind the agent that commit messages must be written in English.

    Args:
        message: Commit subject given with `-m`.
    """
    if CJK_RE.search(message):
        print(messages.t("commit.english", ROOT), file=sys.stderr)


def push_with_permission() -> None:
    """Push to the remote; `ALLOW_PUSH=1` lets the version-controlled pre-push hook through.

    Only called with `--push`, which agents may use only after the user explicitly agreed.
    """
    subprocess.run(["git", "push"], cwd=ROOT, check=True, env={**os.environ, "ALLOW_PUSH": "1"})


def wait_for_ci() -> int:
    """Wait for the CI run of the pushed commit (`agentctl ci --wait`, read-only).

    Returns:
        0 when CI passed, otherwise non-zero.
    """
    res = subprocess.run([sys.executable, str(FW / "bin" / "ci_status.py"), "--wait"], cwd=ROOT, check=False)
    return res.returncode


def push_then_wait(wait_ci: bool) -> int:
    """Push, then optionally wait for CI, in one command (TASK-015 T5).

    Args:
        wait_ci: Wait for the CI run of the pushed commit.

    Returns:
        0 when pushed (and CI passed when waited for), otherwise the CI exit code.
    """
    push_with_permission()
    print(messages.t("commit.pushed", ROOT))
    return wait_for_ci() if wait_ci else 0


def get_unpushed_commits() -> tuple[list[str], bool]:
    """List commits that are not on the upstream branch yet.

    Returns:
        Tuple of one-line commit descriptions and whether an upstream branch exists.
    """
    upstream = run_git(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], check=False)
    rev_range = [f"{upstream}..HEAD"] if upstream else []
    log_out = run_git(["log", *rev_range, "--oneline"], check=False)
    return [line.strip() for line in log_out.splitlines() if line.strip()], bool(upstream)


def print_push_reminder(version: str, closeout: bool, threshold: int) -> None:
    """Print the closeout report or a push reminder when many commits are unpushed.

    Args:
        version: Version to display.
        closeout: Print the full end-of-session report.
        threshold: Number of unpushed commits that triggers a reminder.
    """
    unpushed, has_upstream = get_unpushed_commits()
    remote = run_git(["remote", "get-url", "origin"], check=False)
    if closeout:
        print("\n" + "=" * 64 + "\n" + messages.t("commit.closeout_title", ROOT) + "\n" + "=" * 64)
        print(messages.t("commit.closeout_version", ROOT, version=version))
        print(messages.t("commit.closeout_remote", ROOT, remote=remote) if remote else messages.t("commit.closeout_no_remote", ROOT))
        print(messages.t("commit.closeout_unpushed", ROOT, count=len(unpushed)) + ("" if has_upstream else messages.t("commit.closeout_no_upstream", ROOT)))
        for c in unpushed[:10]:
            print(f"   • {c}")
        if unpushed:
            print(messages.t("commit.closeout_ask_push", ROOT, count=len(unpushed)))
        print("=" * 64)
        return
    if len(unpushed) >= threshold:
        print(messages.t("commit.push_reminder", ROOT, count=len(unpushed), threshold=threshold))


def build_plan(args: argparse.Namespace, config: dict, changes: list[tuple[str, str]]) -> CommitPlan:
    """Turn CLI arguments and the detected changes into a `CommitPlan`.

    Args:
        args: Parsed command-line arguments.
        config: Loaded project configuration.
        changes: `(status, path)` pairs to commit.

    Returns:
        A fully populated commit plan.
    """
    agent, model = resolve_agent_identity(args.agent, args.model, root=ROOT, task_id=args.task)
    diff_text = run_git(["diff", "HEAD"], check=False) if has_head() else ""
    commit_type, scope, auto_summary, bullets, bump = infer_commit_metadata(changes, diff_text, config)
    summary = args.message.strip() if args.message else auto_summary
    if args.message:
        warn_if_not_english(summary)
    typed = re.match(r"^(\w+)(?:\(([^)]+)\))?:", summary)
    if args.commit_type:
        commit_type = args.commit_type.strip()
        bump = "minor" if commit_type == "feat" and bump == "patch" else bump
    elif args.message and typed:
        commit_type = typed.group(1)
    task = args.task.upper()
    if task and task not in summary:
        summary = f"{summary} ({task})"
    bump = bump if args.bump == "auto" else args.bump
    extra = [f"Reason: {args.reason.strip()}"] if args.reason.strip() else []
    extra += [f"Refs: {', '.join(args.refs)}"] if args.refs else []
    extra += [f"No-Issue: {args.no_issue.strip()}"] if args.no_issue.strip() else []
    extra += [f"No-Adr: {args.no_adr.strip()}"] if args.no_adr.strip() else []
    return CommitPlan(agent, model, task, commit_type, scope, summary, bullets, bump, read_version(ROOT, config), changes, extra)


GENERATED_STEPS = (  # (script, arguments, file that must exist for the step to run)
    ("update_tree.py", [], ""),
    ("readme_facts.py", ["--fix"], "README.md"),
    ("feature_inventory.py", [], "docs/architecture/FEATURES.md"),
    ("module_map.py", [], "docs/architecture/MODULES.md"),
    ("docs_check.py", ["--fix"], "docs"),
)


def refresh_generated_docs() -> list[str]:
    """Bring generated files up to date before committing, so a stale one never fails the agent (SPEC-007 R1.5).

    Runs the directory tree, README facts, feature inventory and missing document back-links.
    Each step only touches files that already exist.

    Returns:
        Repo-relative paths that these steps changed (they are committed with the change).
    """
    before = _dirty_contents()
    for script_name, extra, needed in GENERATED_STEPS:
        s_path = FW / "bin" / script_name
        if s_path.exists() and (not needed or (ROOT / needed).exists()):
            subprocess.run([sys.executable, str(s_path), *extra], cwd=ROOT, check=False, capture_output=True)
    after = _dirty_contents()
    return sorted(path for path, digest in after.items() if before.get(path) != digest)


def _dirty_contents() -> dict[str, str]:
    """Hash every changed or untracked file, so an edit to an already-dirty file is noticed too.

    Comparing `git status` lines missed a generated fix to a file that was already modified or
    untracked (its status line stays the same).

    Returns:
        Repo-relative path -> SHA-256 of its content ("" for a deleted file).
    """
    contents = {}
    for line in git_lines("status", "--porcelain", "-uall"):
        rel = line[3:].split(" -> ")[-1].strip('"')
        path = ROOT / rel
        contents[rel] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""
    return contents


def git_lines(*args: str) -> list[str]:
    """Run git in the project and return its output lines.

    Args:
        *args: Arguments after `git`.

    Returns:
        Non-empty output lines ([] when git fails).
    """
    res = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False)
    return [ln for ln in res.stdout.splitlines() if ln.strip()] if res.returncode == 0 else []


def agent_mode() -> bool:
    """Whether an AI agent is running the command (Claude Code sets CLAUDECODE=1; others can set AGENT_MODE=1).

    Returns:
        True when the output should be short (SPEC-007 R3.2).
    """
    return any(os.environ.get(name, "") not in ("", "0") for name in ("CLAUDECODE", "AGENT_MODE"))


def reminder_lines(plan: CommitPlan, paths: list[str]) -> list[str]:
    """Rules worth recalling at commit time: related ADRs and the folders' manual rules.

    Args:
        plan: The commit plan.
        paths: Repo-relative paths being committed.

    Returns:
        Lines to print (may be empty).
    """
    sys.path.insert(0, str(FW / "lib"))
    import adr_links  # noqa: E402
    import path_rules  # noqa: E402

    import record_gate  # noqa: E402

    lines = adr_links.hint_lines(ROOT, paths) + path_rules.hint_lines(ROOT, load_config(ROOT), paths)  # SPEC-010 R7
    split = record_gate.split_hint(plan.commit_type, "\n".join([plan.summary, *plan.trailers]))  # R-15
    return lines + ([split] if split else [])  # the fix → ISSUE reminder became a check (SPEC-012, record_gate_block)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments.

    Args:
        argv: Arguments to parse; defaults to `sys.argv[1:]`.

    Returns:
        Parsed arguments.
    """
    parser = argparse.ArgumentParser(description="Agent 署名、版本管理與秘密掃描的本機 Git Commit 工具")
    parser.add_argument("-m", "--message", help="自訂 Commit 標題 (建議 Conventional Commit 格式)")
    parser.add_argument("positional_message", nargs="?", default=None, metavar="MESSAGE",
                        help="同 -m：agentctl commit \"fix: …\"（ISSUE-077）")
    parser.add_argument("--type", dest="commit_type", default="", help="強制指定類型 (feat/fix/docs/refactor/test/chore)")
    parser.add_argument("--agent", default="", help="AI Agent 名稱 (如 claude-code / cursor)")
    parser.add_argument("--model", default="", help="AI 模型名稱 (如 claude-opus-5-5)")
    parser.add_argument("--bump", choices=["auto", "patch", "minor", "major", "none"], default="auto",
                        help="none = 不寫 CHANGELOG 片段（交接、純文件）；版本號只在 finish --tag 時升級")
    parser.add_argument("--paths", nargs="+", default=[], help="只提交這些路徑")
    parser.add_argument("--task", default="", help="綁定任務編號 (如 TASK-001)，只提交該任務 paths 內的檔案")
    parser.add_argument("--reason", default="", help="寫進訊息的 Reason: 行（刪除測試檔時必填）")
    parser.add_argument("--refs", nargs="+", default=[], help="寫進訊息的 Refs: 行，如 ISSUE-012 ADR-008")
    parser.add_argument("--no-issue", default="", metavar="原因",
                        help="這個修正不寫 ISSUE 的原因（錯字、措辭、只改測試…），寫進 No-Issue: trailer（SPEC-012）")
    parser.add_argument("--no-adr", default="", metavar="原因",
                        help="這個依賴或分層變更不寫 ADR 的原因（例如安全性小版本升級），寫進 No-Adr: trailer（SPEC-012）")
    parser.add_argument("--force-all", action="store_true",
                        help="確認已接手後，連其他 Agent 進行中任務的檔案也一起提交（預設會擋下，SPEC-011）")
    parser.add_argument("--dry-run", action="store_true", help="只預覽，不修改任何檔案")
    parser.add_argument("--closeout", action="store_true", help="輸出結束對話收尾報告")
    parser.add_argument("--push", action="store_true", help="Commit 後推送至遠端（只有使用者明確同意時才可使用）")
    parser.add_argument("--wait-ci", action="store_true", help="和 --push 一起用：推送後等 CI 結果（agentctl ci --wait）")
    args = parser.parse_args(argv)
    if args.positional_message and args.message:
        parser.error("-m 和直接給的訊息只能擇一")
    args.message = args.message or args.positional_message
    return args


def _handle_no_changes(args: argparse.Namespace, config: dict, threshold: int) -> int:
    """Handle the case where there are no uncommitted changes (supports `--push` and `--closeout`).

    Args:
        args: Parsed command-line arguments.
        config: Loaded project configuration.
        threshold: Push reminder threshold.

    Returns:
        Process exit code (0 on success, 1 when `--push` fails due to missing upstream).
    """
    print(messages.t("commit.nothing", ROOT))
    if args.push:
        unpushed, has_upstream = get_unpushed_commits()
        if not has_upstream:
            print(messages.t("commit.no_upstream", ROOT), file=sys.stderr)
            return 1
        if unpushed:
            print(messages.t("commit.push_existing", ROOT, count=len(unpushed)))
            return push_then_wait(args.wait_ci)
        else:
            print(messages.t("commit.up_to_date", ROOT))
        return 0
    if args.closeout:
        print_push_reminder(read_version(ROOT, config), True, threshold)
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run the full commit pipeline.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """
    args = parse_args(argv)
    ensure_git_repo()
    config = load_config(ROOT)
    threshold = int(config["git"].get("push_reminder_threshold", 5))
    prefixes = list(args.paths) + (resolve_task_scopes(args.task) if args.task else [])
    refreshed = [] if args.dry_run else refresh_generated_docs()
    changes = collect_changes(prefixes)
    if not changes:
        return _handle_no_changes(args, config, threshold)
    if prefixes:  # ISSUE-057: say which changed files this limited commit leaves out
        print_left_out(changes)

    plan = build_plan(args, config, changes)
    if not prefixes and not args.force_all and foreign_files_block(plan.agent, changes):
        return 1
    if record_gate_block(plan, changes):  # SPEC-012: a fix needs an ISSUE, a decision an ADR (or a written reason)
        return 1
    if not agent_mode():
        print("=" * 64)
        print(messages.t("commit.plan_agent", ROOT, agent=plan.agent) + (f" ({plan.model})" if plan.model else ""))
        print(messages.t("commit.plan_version_skip", ROOT, version=plan.version) if plan.bump == "none" else messages.t("commit.plan_version", ROOT, version=plan.version))
        print(messages.t("commit.plan_title", ROOT, summary=plan.summary))
        print(messages.t("commit.plan_files", ROOT, count=len(changes)))
        print("=" * 64)
    if refreshed:
        print(messages.t("commit.refreshed", ROOT, files=", ".join(refreshed)))
    for line in reminder_lines(plan, [path for _, path in changes]):
        print(line)
    if args.dry_run:
        return 0

    snapshot = FileSnapshot()
    extra = update_changelog(plan, snapshot)
    if f"{FRAGMENT_DIR}/{TEMPLATE}" in extra:  # a new changelog.d: the tree refreshed above does not list it yet (ISSUE-042)
        extra += [p for p in refresh_generated_docs() if p not in extra]
    extra += refresh_handoff_board(plan.agent, snapshot)
    rc = stage_scan_commit(plan, [p for _, p in changes] + extra, snapshot)
    if rc != 0:
        return rc
    if args.push:
        code = push_then_wait(args.wait_ci)
        if code:
            return code
    else:
        print_push_reminder(plan.version, args.closeout, threshold)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
