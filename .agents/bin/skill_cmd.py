#!/usr/bin/env python3
"""`agentctl skill list|promote` — turn a closeout skill draft into a real skill (SPEC-003 R4.9, S51, S52).

Purpose:
    Closeout writes repeatable procedures as drafts in `.agents/skill-drafts/<name>/` (never
    loaded). Promoting one, after the user agrees:
      1. lists existing skills it could be merged into instead (R8.16: merge before adding);
      2. measures what every conversation would load with it; over the `[context]` budget the
         promotion is refused, with the current size, the limit and the merge candidates;
      3. moves it to `.agents/skills/<name>/`, registers it in `catalog.json` (tier `project`)
         and re-runs `agentctl sync` so Claude Code and Antigravity both see it.
    Without `--yes` it only prints the plan.

Usage:
    python3 scripts/agentctl.py skill list
    python3 scripts/agentctl.py skill promote weekly-report            # preview
    python3 scripts/agentctl.py skill promote weekly-report --yes      # after the user agreed
"""
from __future__ import annotations

import argparse
from difflib import SequenceMatcher
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))
sys.path.insert(0, str(FW / "bin"))

from messages import t  # noqa: E402
import docs_tool  # noqa: E402

logger = logging.getLogger(__name__)
DRAFTS = Path(".agents") / "skill-drafts"
SKILLS = Path(".agents") / "skills"


def frontmatter(skill_md: Path) -> str:
    """The YAML front matter of a SKILL.md (what every conversation loads).

    Args:
        skill_md: Path to SKILL.md.

    Returns:
        Front matter text ("" when missing).
    """
    parts = skill_md.read_text(encoding="utf-8").split("---")
    return parts[1] if len(parts) > 2 else ""


def merge_candidates(root: Path, description: str, limit: int = 3) -> list[tuple[str, float]]:
    """Existing skills whose description is closest to the draft's.

    Args:
        root: Project root.
        description: The draft's front matter.
        limit: How many to return.

    Returns:
        `(skill name, similarity)` pairs, most similar first.
    """
    scores = [(p.parent.name, SequenceMatcher(None, description, frontmatter(p)).ratio())
              for p in sorted((root / SKILLS).glob("*/SKILL.md"))]
    return sorted(scores, key=lambda s: -s[1])[:limit]


def promote(root: Path, name: str, apply: bool) -> int:
    """Check and (with `apply`) promote one draft.

    Args:
        root: Project root.
        name: Draft name.
        apply: Move it (the user agreed) instead of only previewing.

    Returns:
        0 when allowed (and done), 1 when refused or missing.
    """
    draft = root / DRAFTS / name
    if not (draft / "SKILL.md").is_file():
        print(t('skill.no_draft', ROOT, drafts=DRAFTS / name))
        return 1
    if (root / SKILLS / name).exists():
        print(t('skill.exists', ROOT, skills=SKILLS / name))
        return 1
    added = len(frontmatter(draft / "SKILL.md"))
    report = docs_tool.context_report(root)
    current = report["always_loaded_chars"]
    limit = int(report["limits"].get("always_loaded_max_chars", 12000))
    candidates = merge_candidates(root, frontmatter(draft / "SKILL.md"))
    merge = "、".join(f"{n}（相似度 {s:.0%}）" for n, s in candidates)
    if current + added > limit:
        print(t('skill.too_big', ROOT, name=name, current=current, after=current + added, limit=limit))
        print(t('skill.merge_hint', ROOT, merge=merge or t('common.none_paren', ROOT)))
        return 1
    print(t('skill.promote_plan', ROOT, name=name, current=current, after=current + added, limit=limit, merge=merge or t('common.none_paren', ROOT)))
    if not apply:
        print(t('skill.promote_preview', ROOT, name=name))
        return 0
    shutil.move(str(draft), str(root / SKILLS / name))
    catalog_path = root / SKILLS / "catalog.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    catalog["skills"][name] = {"tier": "project", "trigger": "見 SKILL.md", "command": f"見 .agents/skills/{name}/SKILL.md"}
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    subprocess.run([sys.executable, str(root / "scripts" / "agentctl.py"), "sync"], cwd=root, capture_output=True, check=False)
    logger.info("skill promoted: %s", name)
    print(t('skill.promoted', ROOT, name=name, folder=name, always_loaded_chars=docs_tool.context_report(root)['always_loaded_chars']))
    return 0


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser(description="skill 草稿：list / promote")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("list", help="列出 .agents/skill-drafts/ 的草稿")
    p_promote = sub.add_parser("promote", help="檢查並啟用一份草稿（--yes 才執行）")
    p_promote.add_argument("name", help="草稿名稱")
    p_promote.add_argument("--yes", action="store_true", help="使用者已同意，真的啟用")
    args = parser.parse_args(argv)
    if args.cmd == "promote":
        return promote(ROOT, args.name, args.yes)
    drafts = sorted(p.parent.name for p in (ROOT / DRAFTS).glob("*/SKILL.md"))
    print("\n".join(f"- {d}" for d in drafts) or t("skill.no_drafts", ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
