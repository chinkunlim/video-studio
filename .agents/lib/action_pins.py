"""Move the template's GitHub actions in a project's workflows to the versions the template pins (TASK-030).

Purpose:
    A project's `.github/workflows/*.yml` is written once, when the project is created, so a framework
    update never changed it: old projects kept actions that run on Node 20 after the template moved
    to Node 24 releases. `refresh()` replaces only the actions listed in the template's `ACTION_PINS`
    (`src/project_template/packs/stack_files.py`) with `<action>@<sha>  # <tag>`, keeps the rest of
    each line's comment, and lists the project's own actions without touching them.
    Standard library only (framework file).
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)
PINS_FILE = Path("src/project_template/packs/stack_files.py")
PIN_RE = re.compile(r'"([\w.-]+/[\w.-]+)":\s*\("([0-9a-f]{40})",\s*"([^"]+)"\)')
USES_RE = re.compile(r"^(?P<lead>\s*-?\s*uses:\s*)(?P<action>[\w.-]+/[\w.-]+)@(?P<ref>[\w.-]+)(?P<rest>.*)$")
LEADING_VERSION_RE = re.compile(r"^\s*#\s*(?:v\d[\w.]*|stable)?\s*(?:[—;-]\s*)?")


def template_pins(template_dir: Path) -> dict[str, tuple[str, str]]:
    """Read `ACTION_PINS` from the template without importing it.

    Args:
        template_dir: The template folder.

    Returns:
        Action name -> (commit SHA, release tag); empty when the file is missing.
    """
    path = template_dir / PINS_FILE
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    return {m.group(1): (m.group(2), m.group(3)) for m in PIN_RE.finditer(text)}


def pinned_line(match: re.Match[str], sha: str, tag: str) -> str:
    """Rewrite one `uses:` line to the pinned version, keeping its comment text.

    Args:
        match: `USES_RE` match of the line.
        sha: Pinned commit SHA.
        tag: Release tag for the comment.

    Returns:
        The new line, e.g. `      - uses: actions/checkout@<sha>  # v7.0.1; note`.
    """
    rest = match.group("rest")
    note = LEADING_VERSION_RE.sub("", rest, count=1).strip() if rest.strip().startswith("#") else ""
    return f"{match.group('lead')}{match.group('action')}@{sha}  # {tag}" + (f"; {note}" if note else "")


def refresh(root: Path, template_dir: Path, dry_run: bool) -> list[str]:
    """Pin the template's actions in every workflow of the project.

    Args:
        root: Project root.
        template_dir: The template folder (source of the pins).
        dry_run: Only report what would change.

    Returns:
        One message per changed line, and one per action of the project's own that is left as is.
    """
    pins = template_pins(template_dir)
    folder = root / ".github" / "workflows"
    if not pins or not folder.is_dir():
        return []
    messages: list[str] = []
    others: set[str] = set()
    for path in sorted([*folder.glob("*.yml"), *folder.glob("*.yaml")]):
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        changed = False
        for i, line in enumerate(lines):
            match = USES_RE.match(line.rstrip("\n"))
            if not match:
                continue
            action, ref = match.group("action"), match.group("ref")
            if action not in pins:
                others.add(action)
                continue
            sha, tag = pins[action]
            if ref == sha:
                continue
            lines[i] = pinned_line(match, sha, tag) + "\n"
            changed = True
            messages.append(f"🔧 {path.relative_to(root).as_posix()}：{action}@{ref[:12]} → {tag}")
        if changed and not dry_run:
            path.write_text("".join(lines), encoding="utf-8")
            logger.info("workflow action pins refreshed file=%s", path.name)
    if others:
        messages.append(f"ℹ️ 專案自己加的 action 沒有更動（要升級請自行改）：{', '.join(sorted(others))}")
    return messages
