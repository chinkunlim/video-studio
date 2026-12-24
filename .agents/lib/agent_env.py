"""What the AI agents load on this computer, for `agentctl doctor --agents` and `context report` (SPEC-004 R4.1, R4.5).

Every conversation loads the entry file, every skill description (project and global), the
SessionStart hook output and the MCP tool list before any work starts. Duplicates there cost tokens
in every session: v3.7.1 found 13 copies of the same hook. This module lists them with the fix.

Global skills and user settings differ per computer, so they are reported but never decide whether
`check` passes (that must give the same answer locally and on CI).

Standard library only (framework file copied into every project).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import agent_permissions
from messages import t
from project_config import load_config

logger = logging.getLogger(__name__)

GLOBAL_SKILL_DIRS = (".claude/skills", ".gemini/config/skills")


def skill_front_matter(path: Path) -> tuple[str, int]:
    """Name and front-matter size of a SKILL.md (the part every session loads).

    Args:
        path: A `SKILL.md` file.

    Returns:
        `(name, characters)`; the folder name when the front matter has no name.
    """
    try:
        parts = path.read_text(encoding="utf-8").split("---")
    except OSError:
        return path.parent.name, 0
    front = parts[1] if len(parts) > 2 else ""
    name = next((ln.split(":", 1)[1].strip() for ln in front.splitlines() if ln.startswith("name:")), path.parent.name)
    return name, len(front)


def project_skills(root: Path) -> dict[str, dict[str, Any]]:
    """Skills installed in the project.

    Args:
        root: Project root directory.

    Returns:
        Name -> `{"chars", "path"}`.
    """
    found = {}
    for path in sorted((root / ".agents" / "skills").glob("*/SKILL.md")):
        name, chars = skill_front_matter(path)
        found[name] = {"chars": chars, "path": path.resolve().parent}
    return found


def global_skills(home: Path) -> list[dict[str, Any]]:
    """Skills installed for every project on this computer (Claude Code and Antigravity folders).

    Args:
        home: The user's home folder.

    Returns:
        `{"name", "chars", "dir", "target"}` per skill; a skill linked into both folders counts once.
    """
    found, seen = [], set()
    for rel in GLOBAL_SKILL_DIRS:
        folder = home / rel
        for path in sorted(folder.glob("*/SKILL.md")) if folder.is_dir() else []:
            target = path.resolve().parent
            if target in seen:
                continue
            seen.add(target)
            name, chars = skill_front_matter(path)
            found.append({"name": name, "chars": chars, "dir": rel, "target": target})
    return found


def broken_skill_links(home: Path) -> list[Path]:
    """Global skill links whose target is gone (e.g. a skill the template retired).

    Args:
        home: The user's home folder.

    Returns:
        The broken links.
    """
    found = []
    for rel in GLOBAL_SKILL_DIRS:
        folder = home / rel
        found += [p for p in sorted(folder.iterdir()) if p.is_symlink() and not p.exists()] if folder.is_dir() else []
    return found


def duplicate_hooks(settings_files: list[Path]) -> list[str]:
    """Hook commands registered more than once for the same event.

    Args:
        settings_files: `settings.json` files to read (project and user).

    Returns:
        One line per duplicate: file, event, command and how many copies.
    """
    found = []
    for path in settings_files:
        try:
            hooks = json.loads(path.read_text(encoding="utf-8")).get("hooks", {})
        except (OSError, ValueError):
            continue
        for event, entries in hooks.items():
            counts: dict[str, int] = {}
            for entry in entries if isinstance(entries, list) else []:
                for hook in entry.get("hooks", []) if isinstance(entry, dict) else []:
                    command = hook.get("command", "") if isinstance(hook, dict) else ""
                    counts[command] = counts.get(command, 0) + 1
            found += [f"{path}：{event} 的 `{cmd}` 重複 {n} 份" for cmd, n in counts.items() if cmd and n > 1]
    return found


def mcp_servers(root: Path, home: Path) -> list[str]:
    """MCP servers the project and the user have enabled (each adds its tool list to every session).

    Args:
        root: Project root directory.
        home: The user's home folder.

    Returns:
        Server names.
    """
    names: list[str] = []
    for path in (root / ".mcp.json", home / ".claude.json"):
        try:
            names += list((json.loads(path.read_text(encoding="utf-8")).get("mcpServers") or {}).keys())
        except (OSError, ValueError):
            continue
    return names


def missing_deny_items(root: Path) -> list[str]:
    """Framework deny items the project's `.claude/settings.json` lacks (SPEC-019 R4).

    Args:
        root: Project root directory.

    Returns:
        The missing items; empty when complete or when the file cannot be read as JSON
        (`sync` leaves such a file alone too).
    """
    path = root / ".claude" / "settings.json"
    try:
        settings = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except ValueError:
        logger.warning("settings.json is not valid JSON; deny check skipped")
        return []
    if not isinstance(settings, dict):
        return []
    try:
        name = load_config(root)["project"].get("name") or root.name
    except (OSError, ValueError, KeyError):
        name = root.name
    return agent_permissions.missing_deny(settings, name)


def agent_report(root: Path, home: Path) -> dict[str, Any]:
    """Everything `doctor --agents` shows.

    Args:
        root: Project root directory.
        home: The user's home folder.

    Returns:
        Sizes, duplicates, same-name skills, MCP servers and the commands that fix them.
    """
    agents_md = root / "AGENTS.md"
    agents_chars = len(agents_md.read_text(encoding="utf-8")) if agents_md.is_file() else 0
    mine = project_skills(root)
    others = global_skills(home)
    same_name = [g for g in others if g["name"] in mine and g["target"] != mine[g["name"]]["path"]]
    linked = [g for g in others if g["name"] in mine and g["target"] == mine[g["name"]]["path"]]
    hooks = duplicate_hooks([root / ".claude" / "settings.json", home / ".claude" / "settings.json"])
    project_chars = sum(s["chars"] for s in mine.values())
    global_chars = sum(g["chars"] for g in others if g["name"] not in mine)
    broken = broken_skill_links(home)
    missing = missing_deny_items(root)
    fixes = []
    if missing:
        fixes.append(t("doctor.missing_deny", root, items="、".join(missing)))
    if broken:
        fixes.append("失效的全域 skill 連結（指向已移除的 skill）：rm " + " ".join(f"'{p}'" for p in broken))
    if hooks:
        fixes.append("重複的 hook：專案的執行 `python3 scripts/agentctl.py sync`；使用者層的手動刪掉多餘的（~/.claude/settings.json）")
    if same_name:
        fixes.append("和專案同名的全域 skill：刪掉或改名全域那份（" + "、".join(f"~/{g['dir']}/{g['name']}" for g in same_name)
                     + "），否則兩份描述都會載入且內容不同")
    servers = mcp_servers(root, home)
    report = {
        "agents_md_chars": agents_chars,
        "project_skill_chars": project_chars,
        "project_loaded_chars": agents_chars + project_chars,
        "global_skill_chars": global_chars,
        "global_skill_count": len(others),
        "always_loaded_chars": agents_chars + project_chars + global_chars,
        "duplicate_hooks": hooks,
        "same_name_skills": [{"name": g["name"], "dir": g["dir"]} for g in same_name],
        "linked_skills": [g["name"] for g in linked],
        "broken_links": [str(p) for p in broken],
        "mcp_servers": servers,
        "missing_deny": missing,
        "fixes": fixes,
    }
    logger.info("agent report hooks=%d same_name=%d mcp=%d", len(hooks), len(same_name), len(servers))
    return report
