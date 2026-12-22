"""A fix needs an ISSUE and a decision needs an ADR, checked at commit and before a release (SPEC-012).

Purpose:
    Agents fixing a problem often changed the code and moved on; a one-line reminder at commit was
    easy to skip and only looked at `fix` commits. This module decides, for one commit, whether it
    is a fix or a decision that has no record, so `agentctl commit` can stop it (unless a reason is
    written: `--no-issue` / `--no-adr`, kept as `No-Issue:` / `No-Adr:` trailers) and `finish` can
    list what slipped through since the last tag.

What counts:
    fix       type `fix`; or `feat`/`refactor`/`perf`/`chore` whose subject says fix/bug/修正/錯誤…, or
              that changes program code together with an existing test file.
    decision  dependencies added, removed or re-pinned in `pyproject.toml` / `package.json`, or the
              `layers` / `env_access_layers` of `.agents/project.toml` changed.
    recorded  `ISSUE-NNN` / `ADR-NNN` in the message, a record file of that kind in the change, the
              matching `No-…:` trailer, or (history only) a record whose text names the commit.
"""

from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)
FIX_TYPES = {"fix"}
MAYBE_FIX_TYPES = {"feat", "refactor", "perf", "chore"}
FIX_WORDS = re.compile(r"\b(fix|fixes|fixed|bug|bugs|bugfix|hotfix|regression)\b|修正|修復|錯誤|誤判|誤報", re.I)
CODE_SUFFIXES = (".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".gs", ".sh")
DEP_FILES = ("pyproject.toml", "package.json")
PY_SPEC = re.compile(r'"[A-Za-z0-9_.\-]+(\[[^\]]*\])?\s*(==|>=|<=|~=|!=|<|>)[^"]*"')
JS_SPEC = re.compile(r'^\s*"(@?[\w./-]+)"\s*:\s*"(?:[\^~]|>=?)?\d')
LAYER_KEYS = re.compile(r"^\s*(layers|env_access_layers)\s*=")
ISSUE_FILE = re.compile(r"^docs/known-issues/\d{3}-[^/]+\.md$")
ADR_FILE = re.compile(r"^docs/adr/\d{3}-[^/]+\.md$")


def is_test(path: str) -> bool:
    """Whether a path is a test file.

    Args:
        path: Repo-relative path.

    Returns:
        True for files under a tests folder or named like a test; never for framework files under `.agents/`
        (for example `.agents/bin/test_cmd.py`, Refs: ISSUE-044).
    """
    if path.startswith(".agents/"):
        return False
    name = Path(path).name
    return path.startswith(("tests/", "test/")) or "/tests/" in path or name.startswith("test_") or ".test." in name or ".spec." in name


def is_code(path: str) -> bool:
    """Whether a path is program code (not a test, not documentation).

    Args:
        path: Repo-relative path.

    Returns:
        True for source files outside tests.
    """
    return path.endswith(CODE_SUFFIXES) and not is_test(path)


def fix_reason(commit_type: str, subject: str, changes: list[tuple[str, str]]) -> str:
    """Why this commit counts as a fix ("" when it does not).

    Args:
        commit_type: Conventional commit type.
        subject: Commit subject line.
        changes: `(status, path)` pairs.

    Returns:
        A short reason.
    """
    if commit_type in FIX_TYPES:
        return "類型是 fix"
    if commit_type not in MAYBE_FIX_TYPES:
        return ""
    if FIX_WORDS.search(subject):
        return f"{commit_type} 的訊息提到修正"
    changed_tests = [p for st, p in changes if is_test(p) and "M" in st]
    if changed_tests and any(is_code(p) for _, p in changes):
        return f"{commit_type} 同時改了程式與既有的測試（{changed_tests[0]}）"
    return ""


def decision_reason(diffs: dict[str, str]) -> str:
    """Why this change counts as an architecture decision ("" when it does not).

    Args:
        diffs: Repo-relative path -> unified diff of that file.

    Returns:
        A short reason.
    """
    for path, diff in diffs.items():
        lines = [ln[1:] for ln in diff.splitlines() if ln[:1] in "+-" and not ln.startswith(("+++", "---"))]
        name = Path(path).name
        if name == "pyproject.toml" and any(PY_SPEC.search(ln) for ln in lines):
            return f"{path} 的依賴有變更"
        if name == "package.json" and any(JS_SPEC.match(ln) and '"version"' not in ln for ln in lines):
            return f"{path} 的依賴有變更"
        if path == ".agents/project.toml" and any(LAYER_KEYS.match(ln) for ln in lines):
            return ".agents/project.toml 的分層設定有變更"
    return ""


def commit_problems(message: str, commit_type: str, changes: list[tuple[str, str]], diffs: dict[str, str]) -> list[str]:
    """What record this commit is missing.

    Args:
        message: Full commit message (subject, body, trailers).
        commit_type: Conventional commit type.
        changes: `(status, path)` pairs.
        diffs: Diffs of the dependency and project files (see `decision_reason`).

    Returns:
        One line per missing record (empty when nothing is missing).
    """
    subject = message.splitlines()[0] if message else ""
    paths = [p for _, p in changes]
    problems = []
    why = fix_reason(commit_type, subject, changes)
    has_issue = re.search(r"\bISSUE-\d{3}\b", message) or any(ISSUE_FILE.match(p) for p in paths) or re.search(r"^No-Issue:\s*\S", message, re.M)
    if why and not has_issue:
        problems.append(f"修正沒有 ISSUE（{why}）")
    decided = decision_reason(diffs)
    has_adr = re.search(r"\bADR-\d{3}\b", message) or any(ADR_FILE.match(p) for p in paths) or re.search(r"^No-Adr:\s*\S", message, re.M)
    if decided and not has_adr:
        problems.append(f"決策沒有 ADR（{decided}）")
    return problems


def split_hint(commit_type: str, message: str) -> str:
    """Suggest splitting a fix commit that names several ISSUEs (ROADMAP R-15).

    Args:
        commit_type: Conventional commit type.
        message: Full commit message.

    Returns:
        A hint line, or "" when the commit is not a fix or names at most one ISSUE.
    """
    issues = sorted(set(re.findall(r"\bISSUE-\d{3}\b", message)))
    if commit_type not in FIX_TYPES or len(issues) < 2:
        return ""
    return f"💡 這個 fix 修了 {len(issues)} 個 bug（{', '.join(issues)}）：一個 bug 一個 commit 比較好回溯與還原，能拆就拆開"


def _git(root: Path, *args: str) -> str:
    """Run git and return its output ("" on failure).

    Args:
        root: Project root.
        *args: Git arguments.

    Returns:
        Standard output.
    """
    res = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)
    return res.stdout if res.returncode == 0 else ""


def commit_type_of(subject: str) -> str:
    """The conventional type of a commit subject (`fix(scope): …` -> `fix`).

    Args:
        subject: Commit subject.

    Returns:
        The type, or "".
    """
    match = re.match(r"^(\w+)(?:\([^)]*\))?!?:", subject)
    return match.group(1) if match else ""


def unrecorded_since_tag(root: Path) -> list[str]:
    """Commits since the latest tag that still miss an ISSUE or ADR (SPEC-012 R5).

    A record written later counts when its text names the commit's short SHA.

    Args:
        root: Project root.

    Returns:
        `<sha> <subject> — <what is missing>` lines.
    """
    tag = _git(root, "describe", "--tags", "--abbrev=0").strip()
    span = f"{tag}..HEAD" if tag else "HEAD"
    shas = _git(root, "log", "--no-merges", "--format=%H", span).split()
    records = "\n".join(p.read_text(encoding="utf-8", errors="ignore")
                        for folder in ("docs/known-issues", "docs/adr") for p in (root / folder).glob("[0-9]*.md"))
    found = []
    for sha in shas:
        if sha[:7] in records:
            continue
        message = _git(root, "log", "-1", "--format=%B", sha).strip()
        status = _git(root, "show", "--name-status", "--format=", "--no-renames", sha)
        changes = [(ln.split("\t", 1)[0], ln.split("\t", 1)[1]) for ln in status.splitlines() if "\t" in ln]
        diffs = {p: _git(root, "show", "--format=", sha, "--", p) for _, p in changes
                 if Path(p).name in DEP_FILES or p == ".agents/project.toml"}
        problems = commit_problems(message, commit_type_of(message.splitlines()[0] if message else ""), changes, diffs)
        if problems:
            found.append(f"{sha[:7]} {message.splitlines()[0][:70]} — {'；'.join(problems)}")
    return found
