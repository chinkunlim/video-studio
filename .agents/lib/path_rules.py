"""Manual rules that apply to the files being changed (SPEC-010 R5–R7).

Purpose:
    Rules only an agent can judge (`[人工]`) are easy to forget in a long conversation. The
    `[context.paths]` table of `.agents/project.toml` maps a path pattern to rule IDs (or whole
    standards files); this module turns that into the few rule lines that matter for the files at
    hand, for the nested `CLAUDE.md` files written by `sync` and for `commit` / `check --changed`.

Values in `[context.paths]`:
    `RULE-WEB-002`          one rule (its one-line text is shown)
    `web/fastapi_mcp.md`    a standards file (linked; its rules are not all listed)
"""

from __future__ import annotations

import fnmatch
import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)
RULE_RE = re.compile(r"^- \*\*(RULE-[A-Z]+-\d+)\*\*：(.*?)\s*\[(檢查|人工)[^\]]*\]\s*$", re.M)
RULE_ID_RE = re.compile(r"^RULE-[A-Z]+-\d+$")
MAX_LINES = 8
TEXT_LIMIT = 110


# Judgment rules no tool can check, shown when work starts (SPEC-010 R8)
JUDGMENT_REMINDER = ("🧭 動手前：需求模糊先列出假設並問（RULE-CODE-007）；只寫解決問題所需的最少程式（RULE-CODE-008）；"
                     "先寫下怎樣算完成（測試或指令，RULE-CODE-009）")


def manual_rules(root: Path) -> dict[str, str]:
    """Read every `[人工]` rule of the project's standards and AGENTS.md.

    Args:
        root: Project root.

    Returns:
        Rule ID -> its sentence, shortened to `TEXT_LIMIT` characters.
    """
    found: dict[str, str] = {}
    sources = [root / "AGENTS.md", *sorted((root / "docs" / "standards").rglob("*.md"))]
    for path in sources:
        if not path.is_file():
            continue
        for rule_id, text, kind in RULE_RE.findall(path.read_text(encoding="utf-8")):
            if kind == "人工":
                found[rule_id] = text if len(text) <= TEXT_LIMIT else text[: TEXT_LIMIT - 1] + "…"
    return found


def path_table(config: dict) -> dict[str, list[str]]:
    """Read `[context.paths]` as pattern -> values.

    Args:
        config: Loaded project configuration.

    Returns:
        Mapping; empty without the table.
    """
    raw = config.get("context", {}).get("paths", {}) or {}
    return {str(k): [str(v) for v in (vals if isinstance(vals, list) else [vals])] for k, vals in raw.items()}


def matches(pattern: str, path: str) -> bool:
    """Tell whether a repo-relative path falls under a `[context.paths]` pattern.

    Args:
        pattern: Glob such as `src/app/entrypoints/**`.
        path: Repo-relative file path.

    Returns:
        True when it matches (a pattern's folder prefix also counts).
    """
    folder = re.split(r"[*?\[]", pattern, maxsplit=1)[0]
    return fnmatch.fnmatch(path, pattern) or bool(folder) and folder.endswith("/") and path.startswith(folder)


def rules_for(root: Path, config: dict, paths: list[str]) -> list[tuple[str, str]]:
    """Manual rules that apply to the given files, in table order, without repeats.

    Args:
        root: Project root.
        config: Loaded project configuration.
        paths: Repo-relative changed files.

    Returns:
        `(rule_id, sentence)` pairs; rule IDs that are not manual rules are skipped.
    """
    texts = manual_rules(root)
    seen: list[str] = []
    for pattern, values in path_table(config).items():
        if any(matches(pattern, p) for p in paths):
            seen += [v for v in values if RULE_ID_RE.match(v) and v in texts and v not in seen]
    return [(rule_id, texts[rule_id]) for rule_id in seen]


def rule_block(pairs: list[tuple[str, str]]) -> list[str]:
    """Render rule pairs as Markdown bullet lines.

    Args:
        pairs: Output of `rules_for` (or the rules of one folder).

    Returns:
        `- **RULE-…**：sentence` lines.
    """
    return [f"- **{rule_id}**：{text}" for rule_id, text in pairs]


def hint_lines(root: Path, config: dict, paths: list[str]) -> list[str]:
    """Terminal lines for `commit` and `check --changed`: a heading and at most `MAX_LINES` rules.

    Args:
        root: Project root.
        config: Loaded project configuration.
        paths: Repo-relative changed files.

    Returns:
        Lines to print; empty when no manual rule applies.
    """
    pairs = rules_for(root, config, paths)
    if not pairs:
        return []
    lines = ["📏 改到的檔案適用這些人工規則（工具不檢查，請自己確認）："]
    lines += [f"   {rule_id} {text}" for rule_id, text in pairs[:MAX_LINES]]
    if len(pairs) > MAX_LINES:
        lines.append(f"   …還有 {len(pairs) - MAX_LINES} 條：agentctl docs show <編號>")
    return lines


def folder_rules(root: Path, values: list[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """Split one `[context.paths]` entry into inline rules and linked standards files.

    Args:
        root: Project root.
        values: The entry's values.

    Returns:
        `(rule pairs, standards files)`.
    """
    texts = manual_rules(root)
    pairs = [(v, texts[v]) for v in values if RULE_ID_RE.match(v) and v in texts]
    files = [v for v in values if not RULE_ID_RE.match(v)]
    return pairs, files
