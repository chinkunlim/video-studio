"""Resources this project must not share with other registered projects (SPEC-003 R3.6, RULE-COLLAB-016).

Purpose:
    Projects created from the template are listed in the template's `.local/projects.json`. A
    copied or migrated project can silently keep another project's `DATA_DIR`, credential
    folder or HTTP port, and then two programs write the same data. `agentctl doctor` calls
    `collisions()` to compare this project with every other registered one that still exists.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import re

logger = logging.getLogger(__name__)


def registry_file(root: Path) -> Path | None:
    """Find the template's project registry.

    Args:
        root: This project's root.

    Returns:
        `.local/projects.json` of `$TEMPLATE_ROOT` or the sibling `01 project_template`, if any.
    """
    candidates = [Path(os.environ["TEMPLATE_ROOT"])] if os.environ.get("TEMPLATE_ROOT") else []
    candidates += [root, root.parent / "01 project_template"]
    for base in candidates:
        path = base / ".local" / "projects.json"
        if path.is_file():
            return path
    return None


def env_setting(project: Path, key: str) -> str:
    """Read one `KEY=value` from a project's `.env` (falling back to `.env.example`).

    Args:
        project: Project root.
        key: Variable name.

    Returns:
        The value without quotes ("" when missing).
    """
    for name in (".env", ".env.example"):
        path = project / name
        if path.is_file():
            match = re.search(rf"(?m)^{re.escape(key)}=(.*)$", path.read_text(encoding="utf-8", errors="ignore"))
            if match and match.group(1).strip().strip("\"'"):
                return match.group(1).strip().strip("\"'")
    return ""


def resources(project: Path) -> dict[str, str]:
    """The data folder, credential folder and HTTP port a project uses.

    Args:
        project: Project root.

    Returns:
        `{"DATA_DIR": abs path, "憑證資料夾": abs path, "HTTP 埠號": port}` (missing ones omitted).
    """
    found: dict[str, str] = {}
    data = env_setting(project, "DATA_DIR")
    if data:
        path = Path(data).expanduser()
        found["DATA_DIR"] = str((path if path.is_absolute() else project / path).resolve())
    creds = env_setting(project, "CREDENTIALS_DIR")
    found["憑證資料夾"] = str(Path(creds).expanduser().resolve()) if creds else str(Path.home() / ".config" / project.name)
    port = env_setting(project, "HTTP_PORT") or env_setting(project, "PORT")
    toml = project / ".agents" / "project.toml"
    web = re.search(r"(?ms)^\[web\].*?^port\s*=\s*(\d+)", toml.read_text(encoding="utf-8")) if toml.is_file() else None
    port = port or (web.group(1) if web else "")
    if port:
        found["HTTP 埠號"] = port
    return found


def collisions(root: Path) -> list[str]:
    """Resources this project shares with another registered project.

    Args:
        root: This project's root.

    Returns:
        Messages such as `DATA_DIR 和 other_app 相同：/x/y` (empty when none or no registry).
    """
    registry = registry_file(root)
    if not registry:
        return []
    base = registry.parent.parent.parent  # registry paths are relative to the template's parent
    mine = resources(root)
    problems = []
    for row in json.loads(registry.read_text(encoding="utf-8")):
        other = Path(row.get("path", ""))
        other = (other if other.is_absolute() else base / other).resolve()
        if other == root.resolve() or not other.is_dir():
            continue
        theirs = resources(other)
        problems += [f"{key} 和 {other.name} 相同：{value}" for key, value in mine.items() if theirs.get(key) == value]
    logger.info("peer collisions: %d", len(problems))
    return problems
