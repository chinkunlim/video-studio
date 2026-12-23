#!/usr/bin/env python3
"""README numbers that cannot drift: compare `<!-- fact:name -->value<!-- /fact -->` with reality (SPEC-003 R3.4, F8).

Purpose:
    README sentences such as "152 tests" go stale silently. Wrap the number in a marker and
    `agentctl check` fails when it no longer matches; `--fix` rewrites it. Built-in facts:
      tests   number of test functions (`def test_` in tests/, `test(`/`it(` in *.test.[jt]s)
      skills  number of skills in `.agents/skills/` (folders with SKILL.md)
      rules   number of numbered rules in `docs/standards/rules.lock.json`
    Projects add their own in `.agents/project.toml`: `[readme.facts] name = "<shell command>"`
    (the command's trimmed output is the value).

Usage:
    python3 .agents/bin/readme_facts.py          # check (exit 1 on mismatch)
    python3 scripts/agentctl.py framework exec readme_facts.py --fix    # rewrite README values
"""
from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import sys

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))
from messages import t  # noqa: E402

from project_config import load_config  # noqa: E402

logger = logging.getLogger(__name__)
MARKER_RE = re.compile(r"<!-- fact:([\w-]+) -->(.*?)<!-- /fact -->")
SKIP_DIRS = {"node_modules", ".venv", ".git"}


def count_tests(root: Path) -> int:
    """Count test functions.

    Args:
        root: Project root.

    Returns:
        Python `def test_` plus JS/TS `test(` / `it(` calls.
    """
    total = 0
    tracked = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=root, capture_output=True, text=True, check=False)
    files = [root / p for p in tracked.stdout.splitlines()] if tracked.returncode == 0 and tracked.stdout else list(root.rglob("*"))
    for path in files:  # git-tracked files only: ignored caches exist on one computer, not in CI (ISSUE-009)
        if not path.is_file() or SKIP_DIRS & set(path.relative_to(root).parts):
            continue
        name = path.name
        if path.suffix == ".py" and (name.startswith("test_") or name.endswith("_test.py")):
            total += len(re.findall(r"^\s*(?:async\s+)?def test_", path.read_text(encoding="utf-8", errors="ignore"), re.M))
        elif re.search(r"\.(test|spec)\.[jt]sx?$", name):
            total += len(re.findall(r"^\s*(?:test|it)\(", path.read_text(encoding="utf-8", errors="ignore"), re.M))
    return total


def builtin_facts(root: Path) -> dict[str, str]:
    """Values of the built-in facts.

    Args:
        root: Project root.

    Returns:
        Fact name -> value text.
    """
    skills = root / ".agents" / "skills"
    lock = root / "docs" / "standards" / "rules.lock.json"
    rules = json.loads(lock.read_text(encoding="utf-8")) if lock.is_file() else {}
    return {
        "tests": str(count_tests(root)),
        "skills": str(sum(1 for d in skills.iterdir() if (d / "SKILL.md").is_file()) if skills.is_dir() else 0),
        "rules": str(len(rules)),
    }


def fact_value(root: Path, name: str, custom: dict) -> str | None:
    """Current value of one fact.

    Args:
        root: Project root.
        name: Fact name.
        custom: `[readme.facts]` table (name -> shell command).

    Returns:
        Value text, or None when the fact is unknown.
    """
    if name in custom:
        res = subprocess.run(custom[name], cwd=root, shell=True, capture_output=True, text=True, check=False)
        return res.stdout.strip()
    return builtin_facts(root).get(name)


def review(root: Path, fix: bool) -> list[str]:
    """Compare (and optionally rewrite) every marker in README.md.

    Args:
        root: Project root.
        fix: Rewrite mismatching values.

    Returns:
        Problem messages (empty when all match or after fixing).
    """
    readme = root / "README.md"
    if not readme.is_file():
        return []
    text = readme.read_text(encoding="utf-8")
    custom = load_config(root).get("readme", {}).get("facts", {})
    problems, cache = [], {}

    def replace(match: re.Match) -> str:
        """Check one marker and return its (possibly corrected) text.

        Args:
            match: A `MARKER_RE` match.

        Returns:
            The marker with the current value, or the original text when unchanged or unknown.
        """
        name, shown = match.group(1), match.group(2)
        value = cache.setdefault(name, fact_value(root, name, custom))
        if value is None:
            problems.append(f"❌ README 的 fact:{name} 不認得（內建：tests、skills、rules；或在 [readme.facts] 定義）")
        elif value != shown.strip():
            if not fix:
                problems.append(f"❌ README 寫 {name} = {shown.strip()}，實際是 {value}。修正：python3 scripts/agentctl.py framework exec readme_facts.py --fix")
            return f"<!-- fact:{name} -->{value}<!-- /fact -->"
        return match.group(0)

    new = MARKER_RE.sub(replace, text)
    if fix and new != text:
        readme.write_text(new, encoding="utf-8")
        logger.info("README facts rewritten")
    return problems


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        1 when a README number does not match, else 0.
    """
    parser = argparse.ArgumentParser(description="比對 README 的數字與實際值")
    parser.add_argument("--fix", action="store_true", help="改寫不一致的數字")
    args = parser.parse_args(argv)
    problems = review(ROOT, args.fix)
    for line in problems:
        print(line)
    if not problems:
        print(t('readme.facts_ok', ROOT))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
