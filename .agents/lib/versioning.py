"""Project version files and the CHANGELOG (split out of project_config.py, SPEC-022 R4).

Purpose:
    Read and bump the version in `pyproject.toml`, `package.json`, `Cargo.toml` or `VERSION`, and keep the
    `## [Unreleased]` section of `CHANGELOG.md` in step. `project_config` re-exports every name.
    Standard library only (framework file).
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)
AUTO_VERSION_FILES = ("pyproject.toml", "package.json", "Cargo.toml", "VERSION")


_TOML_VERSION_RE = re.compile(r'^(version\s*=\s*)"([^"]+)"', re.M)


# Python files: `FRAMEWORK_VERSION = "x"` (the template, ISSUE-003) or `__version__ = "x"`
_PY_VERSION_RE = re.compile(r'^((?:FRAMEWORK_VERSION|__version__)\s*=\s*)"([^"]+)"', re.M)


def version_files(root: Path, config: dict[str, Any]) -> list[Path]:
    """Return the version files to read/write (configured list or auto-detected).

    Args:
        root: Project root directory.
        config: Loaded project configuration.

    Returns:
        Existing version files such as `pyproject.toml` or `package.json`.
    """
    configured = config["release"].get("version_files") or []
    names = configured or [n for n in AUTO_VERSION_FILES if (root / n).exists()]
    return [root / n for n in names if (root / n).exists()]


def read_version(root: Path, config: dict[str, Any]) -> str:
    """Read the current project version from the first version file that has one.

    Args:
        root: Project root directory.
        config: Loaded project configuration.

    Returns:
        A SemVer string; `0.1.0` when no version file exists.
    """
    for path in version_files(root, config):
        found = _read_version_from(path)
        if found:
            return found
    return "0.1.0"


def write_version(root: Path, config: dict[str, Any], new_version: str) -> list[Path]:
    """Write `new_version` into every version file (creates `VERSION` if none exist).

    Args:
        root: Project root directory.
        config: Loaded project configuration.
        new_version: SemVer string to write.

    Returns:
        The files that were written.
    """
    files = version_files(root, config) or [root / "VERSION"]
    for path in files:
        _write_version_to(path, new_version)
    return files


def bump_semver(current: str, bump: str) -> str:
    """Compute the next SemVer version.

    Args:
        current: Current version such as `1.4.2`.
        bump: One of `major`, `minor`, `patch` or `none`.

    Returns:
        The bumped version (unchanged when `bump` is `none`).
    """
    if bump == "none":
        return current
    parts = [int(x) if x.isdigit() else 0 for x in current.split(".")[:3]]
    major, minor, patch = (parts + [0, 0, 0])[:3]
    if bump == "major":
        return f"{major + 1}.0.0"
    if bump == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


UNRELEASED = "## [Unreleased]"


SECTION_ORDER = ("Security", "Added", "Changed", "Fixed", "Removed", "Documentation", "Testing", "Chore")


def _unreleased_span(text: str) -> tuple[int, int]:
    """Locate the body of the `## [Unreleased]` section, inserting the heading if missing.

    Args:
        text: CHANGELOG content (must already contain the heading; see `ensure_unreleased`).

    Returns:
        `(start, end)` offsets of the section body (after the heading line, before the next `## [`).
    """
    start = text.index(UNRELEASED) + len(UNRELEASED)
    nxt = re.search(r"^## \[", text[start:], flags=re.M)
    return start, (start + nxt.start() if nxt else len(text))


def ensure_unreleased(text: str) -> str:
    """Make sure the changelog has an `## [Unreleased]` heading above the first release.

    Args:
        text: CHANGELOG content.

    Returns:
        Content with the heading present.
    """
    if UNRELEASED in text:
        return text
    match = re.search(r"^## \[", text, flags=re.M)
    if match:
        return text[: match.start()] + UNRELEASED + "\n\n" + text[match.start() :]
    return text.rstrip() + "\n\n" + UNRELEASED + "\n"


def unreleased_entries(text: str) -> dict[str, list[str]]:
    """Read the pending entries under `## [Unreleased]`, grouped by `### Section`.

    Args:
        text: CHANGELOG content.

    Returns:
        Mapping of section name -> bullet lines (without the leading `- `); empty when nothing is pending.
    """
    if UNRELEASED not in text:
        return {}
    start, end = _unreleased_span(text)
    grouped: dict[str, list[str]] = {}
    section = "Changed"
    for line in text[start:end].splitlines():
        if line.startswith("### "):
            section = line[4:].strip()
        elif line.startswith("- "):
            grouped.setdefault(section, []).append(line[2:])
    return grouped


def _render_sections(grouped: dict[str, list[str]]) -> str:
    """Render grouped entries as `### Section` blocks in a stable order.

    Args:
        grouped: Mapping of section name -> bullet lines.

    Returns:
        Markdown text (empty when there are no entries).
    """
    names = [s for s in SECTION_ORDER if s in grouped] + [s for s in grouped if s not in SECTION_ORDER]
    return "\n\n".join(f"### {s}\n" + "\n".join(f"- {b}" for b in grouped[s]) for s in names)


def add_unreleased_entry(text: str, section: str, line: str) -> str:
    """Append one bullet under `## [Unreleased]` → `### section` (used by every commit).

    Args:
        text: CHANGELOG content.
        section: Keep-a-Changelog section such as `Added` or `Fixed`.
        line: Bullet text without the leading `- `.

    Returns:
        Updated CHANGELOG content; the version number is not touched.
    """
    text = ensure_unreleased(text)
    grouped = unreleased_entries(text)
    grouped.setdefault(section, []).append(line)
    start, end = _unreleased_span(text)
    return text[:start] + "\n\n" + _render_sections(grouped) + "\n\n" + text[end:].lstrip("\n")


def release_unreleased(text: str, version: str, day: str) -> str:
    """Turn the pending entries into a `## [version] - day` release and leave an empty Unreleased.

    Args:
        text: CHANGELOG content.
        version: New version such as `0.2.0`.
        day: Release date (`YYYY-MM-DD`).

    Returns:
        Updated CHANGELOG content.
    """
    text = ensure_unreleased(text)
    body = _render_sections(unreleased_entries(text)) or "### Changed\n- Maintenance release"
    start, end = _unreleased_span(text)
    return text[:start] + f"\n\n## [{version}] - {day}\n\n{body}\n\n" + text[end:].lstrip("\n")


def release_bump(grouped: dict[str, list[str]]) -> str:
    """Pick the SemVer bump for a release from its pending entries.

    Args:
        grouped: Entries from `unreleased_entries()`.

    Returns:
        `minor` when something was added, otherwise `patch`.
    """
    return "minor" if grouped.get("Added") else "patch"


def _read_version_from(path: Path) -> str | None:
    """Extract the version string from one version file.

    Args:
        path: `package.json`, a `.toml` file, a `.py` file with `FRAMEWORK_VERSION`/`__version__`, or `VERSION`.

    Returns:
        The version string, or None when the file has no version.
    """
    text = path.read_text(encoding="utf-8")
    if path.name == "package.json":
        return str(json.loads(text).get("version") or "") or None
    if path.suffix in (".toml", ".py"):
        match = (_TOML_VERSION_RE if path.suffix == ".toml" else _PY_VERSION_RE).search(text)
        return match.group(2) if match else None
    return text.strip() or None


def _write_version_to(path: Path, new_version: str) -> None:
    """Replace the version inside one version file, preserving the rest of the file.

    Args:
        path: `package.json`, a `.toml` file, or a plain `VERSION` file.
        new_version: SemVer string to write.
    """
    if path.name == "package.json":
        data = json.loads(path.read_text(encoding="utf-8"))
        data["version"] = new_version
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    elif path.suffix in (".toml", ".py"):
        pattern = _TOML_VERSION_RE if path.suffix == ".toml" else _PY_VERSION_RE
        text = path.read_text(encoding="utf-8")
        path.write_text(pattern.sub(rf'\g<1>"{new_version}"', text, count=1), encoding="utf-8")
    else:
        path.write_text(new_version + "\n", encoding="utf-8")
