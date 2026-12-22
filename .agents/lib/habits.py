"""Closeout habit consolidation: file each user habit where it belongs (SPEC-003 R4.6, R4.9, S50, S51).

Purpose:
    At closeout the agent passes each habit or rule the user expressed, already classified:
        project:<text>          only this project        -> docs/standards/PROJECT_RULES.md
        template:<text>         every project            -> docs/TEMPLATE_FEEDBACK.md (row TF-NNN, 待決定)
        check:<text>            can be checked by code   -> ROADMAP R-NN (規則下沉), else PROJECT_RULES
        skill:<name>:<text>     a repeatable procedure   -> draft .agents/skill-drafts/<name>/SKILL.md
        conflict:<text>         duplicates/contradicts   -> listed in the closeout report only
    Before writing, a program compares each one with what already exists (the destination's
    entries and every numbered RULE): near-identical text is skipped, overlap with a rule is
    moved to the report for the user. Every written entry carries its source (date + summary
    file). Skill drafts are outside the skill folders, so nothing new is loaded (S51);
    `agentctl skill promote` enables one after the user agrees.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher
import logging
from pathlib import Path
import re

import roadmap

logger = logging.getLogger(__name__)

ALIASES = {
    "project": "project", "本專案": "project", "template": "template", "每個專案": "template",
    "check": "check", "檢查": "check", "skill": "skill", "流程": "skill", "conflict": "conflict", "衝突": "conflict",
}
SAME = 0.82  # text this similar to an existing entry is the same habit
RULE_OVERLAP = 0.6  # this similar to a numbered rule: let the user decide
RULE_RE = re.compile(r"^- \*\*(RULE-[A-Z]+-\d{3})\*\*[：:](.*)$")
HABIT_HEADER = "## 使用者習慣（收工時記錄）"


@dataclass
class Report:
    """What `apply_habits` did.

    Attributes:
        written: `(category, destination, text)` entries written.
        skipped: `(text, reason)` entries already present.
        to_user: `(text, reason)` entries the user must decide (conflicts, overlaps with rules).
    """

    written: list[tuple[str, str, str]] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    to_user: list[tuple[str, str]] = field(default_factory=list)


def parse(raw: str) -> tuple[str, str, str]:
    """Split `category:text` (or `skill:name:text`).

    Args:
        raw: One `--habit` value.

    Returns:
        `(category, name, text)`; name is "" except for skills.

    Raises:
        ValueError: When the category is unknown or the text is empty.
    """
    head, _, rest = raw.partition(":")
    category = ALIASES.get(head.strip().lower()) or ALIASES.get(head.strip())
    if not category or not rest.strip():
        raise ValueError(f"習慣要寫成「類別:內容」，類別是 {', '.join(sorted(set(ALIASES.values())))}：{raw}")
    name = ""
    if category == "skill":
        name, _, rest = rest.partition(":")
        name = re.sub(r"[^a-z0-9-]+", "-", name.strip().lower()).strip("-")
        if not name or not rest.strip():
            raise ValueError(f"skill 要寫成「skill:<英文名稱>:<內容>」：{raw}")
    return category, name, rest.strip()


def normalize(text: str) -> str:
    """Comparable form of a sentence.

    Args:
        text: Any text.

    Returns:
        Lower-case text without spaces, punctuation and Markdown marks.
    """
    return re.sub(r"[\s`*_|，。、；：,.;:!?！？「」（）()\[\]-]+", "", text.lower())


def core(text: str) -> str:
    """The habit itself, without the number and source this module adds.

    Args:
        text: An entry as stored, e.g. `**[TF-003]** text` or `text（出處：…）`.

    Returns:
        Normalized text for comparison.
    """
    text = re.sub(r"\*\*\[TF-\d+\]\*\*|（出處：[^）]*）|^（待寫成檢查）|^寫成檢查：", "", text.strip())
    return normalize(text)


def similar(a: str, b: str) -> float:
    """Similarity of two sentences (1.0 when one contains the other).

    Args:
        a: First text.
        b: Second text.

    Returns:
        Ratio between 0 and 1.
    """
    x, y = core(a), core(b)
    if x and y and (x in y or y in x):
        return 1.0
    return SequenceMatcher(None, x, y).ratio()


def numbered_rules(root: Path) -> list[tuple[str, str]]:
    """Every numbered rule in AGENTS.md and docs/standards.

    Args:
        root: Project root.

    Returns:
        `(rule_id, text)` pairs.
    """
    files = [root / "AGENTS.md", *sorted((root / "docs" / "standards").rglob("*.md"))]
    rules = []
    for path in files:
        for line in path.read_text(encoding="utf-8").splitlines() if path.is_file() else []:
            m = RULE_RE.match(line)
            if m:
                rules.append((m.group(1), re.sub(r"\[(檢查|人工)[^\]]*\]", "", m.group(2))))
    return rules


def existing_entries(root: Path, category: str) -> list[str]:
    """Entries already at the destination of a category.

    Args:
        root: Project root.
        category: Habit category.

    Returns:
        Their texts.
    """
    if category == "template":
        path = root / "docs" / "TEMPLATE_FEEDBACK.md"
        rows = [ln.split("|") for ln in path.read_text(encoding="utf-8").splitlines() if ln.startswith("| 2")] if path.is_file() else []
        return [r[2] for r in rows if len(r) > 2]
    if category in ("project", "check"):
        path = root / "docs" / "standards" / "PROJECT_RULES.md"
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        texts = [ln[2:] for ln in lines if ln.startswith("- ")]
        return texts + [r["title"] for r in roadmap.items(root / "docs" / "ROADMAP.md")]
    return []


def triage(root: Path, category: str, text: str) -> tuple[str, str]:
    """Decide whether a habit is new, already there, or for the user to settle.

    Args:
        root: Project root.
        category: Habit category.
        text: Habit text.

    Returns:
        `("write", "")`, `("skip", reason)` or `("user", reason)`.
    """
    if category == "conflict":
        return "user", "分類為和現有規則重複或衝突"
    for entry in existing_entries(root, category):
        if similar(entry, text) >= SAME:
            return "skip", f"已經記錄過：{entry.strip()[:40]}"
    for rule_id, rule in numbered_rules(root):
        if normalize(text) and (normalize(text) in normalize(rule) or similar(rule, text) >= RULE_OVERLAP):
            return "user", f"和 {rule_id} 相近，請使用者決定要不要改那條規則"
    return "write", ""


def _append_project_rule(root: Path, text: str, source: str) -> str:
    """Add a bullet to PROJECT_RULES.md under the habits heading.

    Args:
        root: Project root.
        text: Habit text.
        source: Where it came from.

    Returns:
        Destination path.
    """
    path = root / "docs" / "standards" / "PROJECT_RULES.md"
    body = path.read_text(encoding="utf-8").rstrip("\n") if path.is_file() else "# PROJECT_RULES"
    if HABIT_HEADER not in body:
        body += f"\n\n{HABIT_HEADER}\n\n> 收工時由 `agentctl closeout --habit project:...` 寫入；只適用本專案。"
    path.write_text(f"{body}\n- {text}（出處：{source}）\n", encoding="utf-8")
    return "docs/standards/PROJECT_RULES.md"


def _append_feedback(root: Path, text: str, source: str) -> str:
    """Add a numbered `待決定` row to TEMPLATE_FEEDBACK.md.

    Args:
        root: Project root.
        text: Habit text.
        source: Where it came from.

    Returns:
        Destination path with the new number, e.g. `docs/TEMPLATE_FEEDBACK.md TF-003`.
    """
    path = root / "docs" / "TEMPLATE_FEEDBACK.md"
    lines = path.read_text(encoding="utf-8").splitlines()
    numbers = [int(n) for n in re.findall(r"TF-(\d{3})", "\n".join(lines))]
    tf = f"TF-{max(numbers, default=0) + 1:03d}"
    table = [i for i, ln in enumerate(lines) if ln.startswith("|")]
    at = table[-1] + 1 if table else len(lines)
    clean = text.replace("|", "／")
    lines.insert(at, f"| {date.today().isoformat()} | **[{tf}]** {clean} | {source.replace('|', '／')} | 待決定 |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return f"docs/TEMPLATE_FEEDBACK.md {tf}"


def _write_skill_draft(root: Path, name: str, text: str, source: str) -> str:
    """Create a skill draft outside every skill folder (S51).

    Args:
        root: Project root.
        name: Skill name (kebab-case).
        text: What the procedure is.
        source: Where it came from.

    Returns:
        Destination path.
    """
    folder = root / ".agents" / "skill-drafts" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: >-\n  {text}\n---\n\n# {name}（草稿）\n\n"
        f"> 出處：{source}。這是草稿，不會被載入；使用者同意後執行 `agentctl skill promote {name}`。\n\n"
        "## 何時用\n\nTODO\n\n## 執行\n\nTODO：固定步驟寫成指令（scripts/），這裡只寫何時用、執行什麼、怎麼讀結果。\n",
        encoding="utf-8")
    return f".agents/skill-drafts/{name}/SKILL.md"


def apply_habits(root: Path, raw_habits: list[str], source: str) -> Report:
    """Triage and file every habit.

    Args:
        root: Project root.
        raw_habits: `--habit` values.
        source: Source text written next to each entry (date and summary file).

    Returns:
        What was written, skipped and left to the user.

    Raises:
        ValueError: When a habit is not `category:text`.
    """
    report = Report()
    for raw in raw_habits:
        category, name, text = parse(raw)
        action, reason = triage(root, category, text)
        if action == "skip":
            report.skipped.append((text, reason))
            continue
        if action == "user":
            report.to_user.append((text, reason))
            continue
        if category == "template":
            dest = _append_feedback(root, text, source)
        elif category == "skill":
            dest = _write_skill_draft(root, name, text, source)
        elif category == "check" and (root / roadmap_path()).is_file():
            ids = roadmap.append(root / roadmap_path(), [("規則下沉", f"寫成檢查：{text}")], source)
            dest = f"docs/ROADMAP.md {ids[0] if ids else ''}".strip()
        else:
            dest = _append_project_rule(root, f"（待寫成檢查）{text}" if category == "check" else text, source)
        report.written.append((category, dest, text))
    logger.info("habits written=%d skipped=%d to_user=%d", len(report.written), len(report.skipped), len(report.to_user))
    return report


def roadmap_path() -> str:
    """Repo path of the ROADMAP.

    Returns:
        `docs/ROADMAP.md`.
    """
    return "docs/ROADMAP.md"
