#!/usr/bin/env python3
"""Deterministic and semantic checks of the rule documents (SPEC-003 R8.1–R8.4, R8.14, R8.16, R8.26).

Usage (through agentctl):
    python3 scripts/agentctl.py docs lint [--json] [--update-lock] [--semantic]

Rule format (in `AGENTS.md`, `docs/standards/**/*.md`, `.agents/skills/*/SKILL.md`):
    - **RULE-<AREA>-<NNN>**：<必須／禁止…的一行斷言>。[檢查：<check>] or [人工]

Errors (exit 1): duplicate rule IDs, missing or unknown check tags, standards missing from the
`STANDARDS.md` index, task standards no SKILL.md references, broken relative links, SKILL.md naming an
agentctl command that does not exist, size budgets exceeded, volatile content in entry files, and
`[人工]` rules recorded in `docs/standards/rules.lock.json` that were deleted or cut by more than half.
`--semantic` only writes a candidate report to `DATA_DIR/reports/` for a model to review; it never edits.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

FW = Path(__file__).resolve().parents[1]  # the framework's .agents folder: the project's own, or a shared copy (SPEC-009)
ROOT = FW.parent if (FW / "project.toml").is_file() else Path(os.environ.get("AGENTCTL_PROJECT_ROOT") or FW.parent).resolve()  # SPEC-009 R1.1
sys.path.insert(0, str(FW / "lib"))
from messages import t  # noqa: E402
sys.path.insert(0, str(FW / "bin"))

import rule_registry  # noqa: E402
from project_config import load_config  # noqa: E402

logger = logging.getLogger(__name__)
RULE_DEF = re.compile(r"^\s*[-*]\s+\*\*(RULE-[A-Z]+-\d{3})\*\*(.*)$")
TAG = re.compile(r"\[(?:檢查：([^\]]+)|(人工))\]")
INDEX_ROW = re.compile(r"^\|\s*\[`([^`]+)`\]\([^)]*\)\s*\|\s*([^|]+?)\s*\|[^|]*\|([^|]*)\|?")
LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")
AGENTCTL_CMD = re.compile(r"agentctl(?:\.py)?\s+([a-z][a-z-]*)")
CATEGORIES = {"常駐", "依路徑", "依任務", "工具檢查"}
LOCK_REL = "docs/standards/rules.lock.json"
LOCAL_COMMANDS = {"status", "sync", "check", "pause", "docs", "context", "help"}


@dataclass
class Rule:
    """One rule definition.

    Attributes:
        rule_id: ID such as `RULE-CORE-001`.
        file: Repo-relative path.
        line: 1-based line number.
        text: Rule text after the ID.
        checks: Check names from `[檢查：…]` (comma separated).
        manual: True for `[人工]`.
    """

    rule_id: str
    file: str
    line: int
    text: str
    checks: list[str] = field(default_factory=list)
    manual: bool = False


def rule_files(root: Path) -> list[Path]:
    """Files that may define rules.

    Args:
        root: Project root directory.

    Returns:
        `AGENTS.md`, every standards Markdown file and every SKILL.md / skill reference.
    """
    files = [root / "AGENTS.md"] if (root / "AGENTS.md").exists() else []
    files += sorted((root / "docs" / "standards").rglob("*.md"))
    skills = root / ".agents" / "skills"
    files += sorted(skills.glob("*/SKILL.md")) + sorted(skills.glob("*/references/*.md"))
    return files


def collect_rules(root: Path) -> list[Rule]:
    """Parse every rule definition.

    Args:
        root: Project root directory.

    Returns:
        Rules in file order.
    """
    rules = []
    for path in rule_files(root):
        rel = path.relative_to(root).as_posix()
        for idx, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            match = RULE_DEF.match(line)
            if not match:
                continue
            rule = Rule(match.group(1), rel, idx, match.group(2).strip())
            for tag in TAG.finditer(re.sub(r"`[^`]*`", "", line)):  # examples inside code spans are not tags
                rule.manual = rule.manual or bool(tag.group(2))
                rule.checks += [c.strip() for c in (tag.group(1) or "").split(",") if c.strip()]
            rules.append(rule)
    return rules


def rule_issues(rules: list[Rule]) -> list[str]:
    """Duplicate IDs, missing tags and unknown check names.

    Args:
        rules: Parsed rules.

    Returns:
        Error messages.
    """
    errors, seen = [], {}
    for rule in rules:
        where = f"{rule.file}:L{rule.line}"
        if rule.rule_id in seen:
            errors.append(f"{rule.rule_id} 重複定義：{seen[rule.rule_id]} 與 {where}（完整內容只能寫在一個地方，其他地方只引用編號）")
        seen.setdefault(rule.rule_id, where)
        if not rule.checks and not rule.manual:
            errors.append(f"{rule.rule_id}（{where}）缺少 [檢查：<名稱>] 或 [人工] 標記")
        errors += [f"{rule.rule_id}（{where}）標註的檢查不存在：{c}" for c in rule.checks if c not in rule_registry.CHECKS]
    return errors


def index_issues(root: Path) -> tuple[list[str], list[str]]:
    """Check that every standards file is in the `STANDARDS.md` index and task standards are loadable.

    Args:
        root: Project root directory.

    Returns:
        `(errors, task_standards)`: messages, and the paths classified `依任務`.
    """
    std = root / "docs" / "standards"
    index = std / "STANDARDS.md"
    if not index.exists():
        return ["缺少 docs/standards/STANDARDS.md 索引"], []
    matches = [m for ln in index.read_text(encoding="utf-8").splitlines() if (m := INDEX_ROW.match(ln))]
    rows = {m.group(1): m.group(2) for m in matches}
    loaders = {m.group(1): re.findall(r"`([a-z0-9-]+)`", m.group(3)) for m in matches}
    errors = [f"{rel} 的類別「{cat}」不是 {sorted(CATEGORIES)} 之一" for rel, cat in rows.items() if cat not in CATEGORIES]
    errors += [f"STANDARDS.md 列出的 {rel} 不存在" for rel in rows if not (std / rel).exists()]
    files = {p.relative_to(std).as_posix() for p in std.rglob("*.md") if p.name != "STANDARDS.md"}
    errors += [f"{rel} 沒有登記在 STANDARDS.md 索引（請加一列：名稱、類別、觸發條件、負責的 skill／檢查）" for rel in sorted(files - set(rows))]
    task = [rel for rel, cat in rows.items() if cat == "依任務"]
    errors += [msg for rel in task if (msg := _loader_issue(root, rel, loaders.get(rel, [])))]
    errors += skill_length_issues(root) + entry_file_issues(root)
    return errors, task


SKILL_MAX_LINES = 60  # SPEC-004 R4.3: every skill's description and body is read often; details live in references/


def skill_length_issues(root: Path) -> list[str]:
    """SKILL.md files longer than the limit (SPEC-004 R4.3).

    Args:
        root: Project root directory.

    Returns:
        One error per long SKILL.md.
    """
    errors = []
    for path in sorted((root / ".agents" / "skills").glob("*/SKILL.md")):
        count = len(path.read_text(encoding="utf-8").splitlines())
        if count > SKILL_MAX_LINES:
            rel = path.relative_to(root).as_posix()
            errors.append(f"{rel} 有 {count} 行（上限 {SKILL_MAX_LINES}）：把細節整段移到同一個 skill 的 references/，SKILL.md 留一行說明何時讀")
    return errors


ENTRY_FILES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md")
# Content that changes from day to day; in an entry file it breaks the prompt cache of every session
VOLATILE_PATTERNS = (
    (re.compile(r"\b\d{4}-\d{2}-\d{2}\b"), "日期"),
    (re.compile(r"\bv\d+\.\d+\.\d+\b"), "版本號"),
    (re.compile(r"\b\d+\s*(?:個測試|個檔案|條規則|tests?\b|files?\b|rules?\b)"), "數量"),
    (re.compile(r"`[0-9a-f]{7,40}`"), "commit"),
)


def entry_file_issues(root: Path) -> list[str]:
    """Day-to-day facts in the files every session loads first (SPEC-004 R4.4).

    Args:
        root: Project root directory.

    Returns:
        One error per finding, with the line.
    """
    errors = []
    for name in ENTRY_FILES:
        path = root / name
        if not path.is_file():
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for pattern, kind in VOLATILE_PATTERNS:
                found = pattern.search(line)
                if found:
                    errors.append(f"{name}:{number} 有會變動的{kind}「{found.group(0)}」：入口檔每次對話都會載入，"
                                  "內容一變 prompt cache 就失效；改由 SessionStart hook（agentctl status --brief）提供")
    return errors


def _loader_issue(root: Path, rel: str, skills: list[str]) -> str:
    """Check that a task standard is referenced by the skill(s) the index says load it.

    A standard whose listed skills are not installed in this project (e.g. web rules in a CLI
    project) is not applicable and passes.

    Args:
        root: Project root directory.
        rel: Path under `docs/standards/`.
        skills: Skill names from the index row's "由誰載入" column.

    Returns:
        An error message, or `""` when fine.
    """
    folder = root / ".agents" / "skills"
    catalog_file = folder / "catalog.json"
    if catalog_file.is_file():  # a loader the template no longer ships (retired skill) is an error, not "not applicable"
        data = json.loads(catalog_file.read_text(encoding="utf-8"))
        known = set(data.get("skills", data))
        gone = [s for s in skills if s not in known and not (folder / s / "SKILL.md").exists()]
        if gone:
            return f"依任務的規範 {rel} 由已不存在的 skill 載入：{', '.join(gone)}；在 STANDARDS.md 改成現有的 skill 並在它的 SKILL.md 引用"
    installed = [s for s in skills if (folder / s / "SKILL.md").exists()]
    if skills and not installed:
        return ""
    candidates = installed or [p.parent.name for p in folder.glob("*/SKILL.md")]
    if any(f"docs/standards/{rel}" in (folder / s / "SKILL.md").read_text(encoding="utf-8") for s in candidates):
        return ""
    return f"依任務的規範 {rel} 沒有被 {', '.join(candidates) or '任何 skill'} 的 SKILL.md 引用（`docs/standards/{rel}`），Agent 無法載入它"


def link_issues(root: Path) -> list[str]:
    """Broken relative links in rule documents.

    Args:
        root: Project root directory.

    Returns:
        Error messages.
    """
    errors = []
    for path in rule_files(root):
        for target in LINK.findall(path.read_text(encoding="utf-8")):
            if re.match(r"[a-z]+:", target) or target.startswith("<"):
                continue
            if not (path.parent / target).exists():
                errors.append(f"{path.relative_to(root).as_posix()} 的連結指向不存在的檔案：{target}")
    return errors


def command_issues(root: Path) -> list[str]:
    """SKILL.md files naming agentctl sub-commands that do not exist.

    Args:
        root: Project root directory.

    Returns:
        Error messages.
    """
    try:
        import agentctl  # noqa: E402

        known = set(agentctl.FORWARDED) | LOCAL_COMMANDS | set(getattr(agentctl, "STATE_NOUNS", ()))
    except ImportError:
        return []
    errors = []
    for path in sorted((root / ".agents" / "skills").glob("*/SKILL.md")):
        for cmd in sorted(set(AGENTCTL_CMD.findall(path.read_text(encoding="utf-8"))) - known):
            errors.append(f"{path.relative_to(root).as_posix()} 提到不存在的指令 `agentctl {cmd}`")
    return errors


def budget_issues(root: Path) -> list[str]:
    """Size budgets and volatile content of always-loaded files.

    Args:
        root: Project root directory.

    Returns:
        Error messages.
    """
    limits = load_config(root).get("context", {})
    errors = []
    agents = root / "AGENTS.md"
    if agents.exists() and len(agents.read_text(encoding="utf-8")) > int(limits.get("agents_md_max_chars", 4000)):
        errors.append(f"AGENTS.md 超過 {limits.get('agents_md_max_chars', 4000)} 字（只放核心規則、優先順序與索引）")
    for skill in sorted((root / ".agents" / "skills").glob("*/SKILL.md")):
        if len(skill.read_text(encoding="utf-8").splitlines()) > int(limits.get("skill_md_max_lines", 500)):
            errors.append(f"{skill.relative_to(root).as_posix()} 超過 {limits.get('skill_md_max_lines', 500)} 行（細節移到 references/）")
    return errors


def volatile_hits(root: Path) -> list[tuple[str, str]]:
    """Find dates, versions, counts and commit hashes in the always-loaded entry files (for `context report`).

    Args:
        root: Project root directory.

    Returns:
        `(file, matched text)` pairs.
    """
    hits = []
    for rel in ENTRY_FILES:
        path = root / rel
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        hits += [(rel, m.group(0)) for pattern, _kind in VOLATILE_PATTERNS for m in pattern.finditer(text)]
    return hits


def lock_issues(root: Path, rules: list[Rule]) -> tuple[list[str], list[str]]:
    """Compare `[人工]` rules with the rules lock (they may not vanish or shrink by more than half).

    Args:
        root: Project root directory.
        rules: Parsed rules.

    Returns:
        `(errors, warnings)`.
    """
    lock_path = root / LOCK_REL
    if not lock_path.exists():
        return [], ["尚未建立 rules.lock.json（執行 agentctl docs lint --update-lock）"]
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    current = {r.rule_id: r for r in rules}
    errors = []
    for rule_id, info in lock.items():
        if not info.get("manual"):
            continue
        if rule_id not in current:
            errors.append(f"{rule_id} 是 [人工] 規則，不能因為沒有命中紀錄就刪除（{info.get('file')}）")
        elif len(current[rule_id].text) < int(info.get("len", 0)) * 0.5:
            errors.append(f"{rule_id} 是 [人工] 規則，內容被縮減超過一半（{current[rule_id].file}）")
    warnings = [f"{r.rule_id} 尚未登記在 rules.lock.json（確認後執行 agentctl docs lint --update-lock）"
                for r in rules if r.rule_id not in lock and r.file.startswith("docs/standards/")]
    return errors, warnings


def write_lock(root: Path, rules: list[Rule]) -> Path:
    """Record the current framework rules (standards and AGENTS.md) in the rules lock.

    Args:
        root: Project root directory.
        rules: Parsed rules.

    Returns:
        Lock file path.
    """
    data = {r.rule_id: {"file": r.file, "manual": r.manual, "len": len(r.text)}
            for r in rules if r.file.startswith("docs/standards/") or r.file == "AGENTS.md"}
    path = root / LOCK_REL
    path.write_text(json.dumps(dict(sorted(data.items())), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def tokens(text: str) -> set[str]:
    """Split a rule text into Latin words and CJK bigrams (for the similarity pre-filter).

    Args:
        text: Rule text.

    Returns:
        Token set.
    """
    cjk = re.findall(r"[\u4e00-\u9fff]", text)
    return set(re.findall(r"[A-Za-z_]{3,}", text.lower())) | {a + b for a, b in zip(cjk, cjk[1:], strict=False)}


def semantic_report(root: Path, rules: list[Rule]) -> Path | None:
    """Write candidate pairs of similar rules from different files for a model to judge (never edits).

    Args:
        root: Project root directory.
        rules: Parsed rules.

    Returns:
        Report path, or None when DATA_DIR is not configured.
    """
    base = rule_registry.data_dir(root)
    if base is None:
        return None
    pairs = []
    for i, a in enumerate(rules):
        for b in rules[i + 1:]:
            ta, tb = tokens(a.text), tokens(b.text)
            score = len(ta & tb) / max(1, len(ta | tb))
            if a.file != b.file and score >= 0.3:
                pairs.append((score, a, b))
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    path = base / "reports" / f"docs-semantic-{stamp}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# 規範語意體檢候選清單", "", "> 請由推理能力較強的模型逐對判斷：是否矛盾、重複或過時。只給建議，不要直接修改文件，由使用者決定。", ""]
    for score, a, b in sorted(pairs, key=lambda p: -p[0]):
        lines += [f"## {a.rule_id} ↔ {b.rule_id}（相似度 {score:.2f}）", f"- {a.file}:L{a.line} {a.text}", f"- {b.file}:L{b.line} {b.text}", ""]
    path.write_text("\n".join(lines + ([] if pairs else ["沒有找到相似的規則。"])) + "\n", encoding="utf-8")
    return path


FEEDBACK_OPEN_LIMIT = 30


def feedback_issues(root: Path) -> list[str]:
    """TEMPLATE_FEEDBACK hygiene (SPEC-003 R4.9 step 6): every row has a source; not too many open rows.

    Args:
        root: Project root directory.

    Returns:
        Warning messages.
    """
    path = root / "docs" / "TEMPLATE_FEEDBACK.md"
    if not path.is_file():
        return []
    rows = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in path.read_text(encoding="utf-8").splitlines()
            if re.match(r"^\|\s*\d{4}-\d{2}-\d{2}", ln)]
    warnings = [f"TEMPLATE_FEEDBACK.md：{r[0]} 的「{r[1][:30]}」沒有寫出處（來源欄）" for r in rows if len(r) < 4 or not r[2]]
    open_rows = sum(1 for r in rows if len(r) >= 4 and (not r[3] or r[3].startswith("待決定")))
    if open_rows > FEEDBACK_OPEN_LIMIT:
        warnings.append(f"TEMPLATE_FEEDBACK.md 有 {open_rows} 條待決定（超過 {FEEDBACK_OPEN_LIMIT}）：到母版執行 python3 scripts/hub.py feedback-consolidate 整合")
    return warnings


def lint(root: Path) -> tuple[list[str], list[str]]:
    """Run every deterministic check.

    Args:
        root: Project root directory.

    Returns:
        `(errors, warnings)`.
    """
    rules = collect_rules(root)
    errors = rule_issues(rules) + index_issues(root)[0] + link_issues(root) + command_issues(root) + budget_issues(root)
    lock_errors, warnings = lock_issues(root, rules)
    return errors + lock_errors, warnings + feedback_issues(root)


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        1 when errors exist, otherwise 0.
    """
    parser = argparse.ArgumentParser(description="規範文件體檢")
    parser.add_argument("--json", action="store_true", help="輸出 JSON")
    parser.add_argument("--update-lock", action="store_true", help="把目前的規則記錄到 rules.lock.json")
    parser.add_argument("--semantic", action="store_true", help="產生語意體檢候選清單（只給建議）")
    args = parser.parse_args(argv)
    rules = collect_rules(ROOT)
    if args.update_lock:
        print(t('docs_lint.lock_updated', ROOT, path=write_lock(ROOT, rules).relative_to(ROOT), rules_count=len(rules)))
    if args.semantic:
        report = semantic_report(ROOT, rules)
        print(t("docs_lint.semantic_report", ROOT, report=report) if report else t("docs_lint.no_data_dir", ROOT))
    errors, warnings = lint(ROOT)
    if args.json:
        print(json.dumps({"errors": errors, "warnings": warnings, "rules": len(rules)}, ensure_ascii=False, indent=2))
    else:
        print("\n".join([*(f"❌ {e}" for e in errors), *(f"⚠️ {w}" for w in warnings)]))
        print(t('docs_lint.summary', ROOT, mark='✅' if not errors else '❌', rules_count=len(rules), errors_count=len(errors), warnings_count=len(warnings)))
    if errors:
        rule_registry.log_rule_hits(ROOT, ["RULE-DOCS-001"], "docs_lint")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
