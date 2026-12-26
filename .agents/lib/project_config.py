"""Project configuration loader and shared helpers for every framework script.

Purpose:
    Every framework tool reads per-project settings from `.agents/project.toml`
    through this module, so each project decides its own layers, quality
    thresholds, commands and business rules without editing framework code.

Main features:
    - `load_config()`            : DEFAULT_CONFIG deep-merged with `.agents/project.toml`.
    - Layer helpers              : `layer_rank()`, `source_dirs()`, `detect_layer()`.
    - Version helpers            : `read_version()`, `write_version()`, `bump_semver()`.
    - `resolve_agent_identity()` : who is the active AI agent (CLI > env vars > task card).
    - `git_changed_files()`      : robust `git status` parser (handles spaces, CJK names, renames).
    - `md_cell()`                : escape text so it is safe inside a Markdown table cell.

Compatibility:
    Python 3.9+. Uses `tomllib` (3.11+) or `tomli` when available, otherwise a small
    built-in parser supporting the TOML subset used by `project.toml`.
"""
from __future__ import annotations

import copy
import subprocess
from pathlib import Path
from typing import Any

CONFIG_RELATIVE_PATH = Path(".agents") / "project.toml"
FRAMEWORK_VERSION = "3.26.3"
# ruff rules new projects enable so the tool, not the agent's memory, enforces them (SPEC-010 R1)
RUFF_RULES = ("E", "F", "W", "I", "B", "BLE001", "S110", "S112", "E722", "DTZ", "T20", "SLF001",
              "S105", "S106", "S107", "S301", "S506", "S602", "S608", "G004")

DEFAULT_CONFIG: dict[str, Any] = {
    "framework": {"version": FRAMEWORK_VERSION},
    # visibility: "private" | "public" — public repos also block emails on push (SPEC-003 R2.8)
    # scale: "feature" | "module" | "system" — the project's baseline (ADR-006, SPEC-003 R0.1)
    "project": {"name": "", "languages": [], "workspaces": [], "visibility": "private", "scale": "system", "language": "zh-TW"},
    # Licenses CI refuses (pip-licenses --partial-match); SPEC-003 R2.7
    "security": {"license_deny": ["AGPL"]},
    "architecture": {
        "source_roots": ["src"],
        # Top -> bottom. A nested list means "same rank" (may not import each other upward).
        "layers": ["entrypoints", "core", ["adapters", "store"], "config", "shared"],
        "env_access_layers": ["config"],
    },
    "quality": {
        "max_function_lines": 30,
        "hard_max_function_lines": 50,
        "max_params": 4,
        "max_nesting": 3,
        "block_on_critical": True,
        # Every source file needs a header docstring/comment and every function a
        # description plus an `Args:` (Python) or `@param` (JS/TS) entry per parameter.
        "require_docstrings": True,
        "max_file_lines": 500,
        "hard_max_file_lines": 800,
        "max_commit_file_mb": 10,
        "block_data_files": True,
        # Third-party/minified assets excluded from code-review-guard scans
        "exclude_paths": ["vendor", "*.min.js", "*.min.mjs", "*.min.css"],
        # Only these layers may `print` (a CLI's real output); every other layer logs.
        "print_allowed_layers": ["entrypoints"],
        # Every source file in a layer that defines functions must create a module logger
        # (off when absent so older projects are not blocked; new projects turn it on).
        "require_logger": False,
        "logger_exempt_layers": [],
    },
    # test_quick: fast subset for `agentctl check --tests --quick`; e2e: CI's parallel end-to-end job (SPEC-003 R3.4)
    "commands": {"test": "", "test_quick": "", "e2e": "", "lint": "", "typecheck": "", "dbcheck": "", "evals": ""},
    # coverage_min: whole-project percent CI requires (0 = report only); coverage_modules: {"src/x/services": 90}
    # parallel_jobs: processes for `agentctl test --parallel` (0 = CPU count minus two, ROADMAP R-19)
    "testing": {"coverage_min": 0, "coverage_modules": {}, "parallel_jobs": 0,
                # Slow or tool-heavy tests run only by `agentctl check --extra` (SPEC-003 R6.4)
                "optional": {"crud": False, "load": False, "security": False, "a11y": False, "visual": False, "commands": {}}},
    "skills": {"enabled": []},  # empty list = every skill installed in .agents/skills
    "agents": {
        # Only Claude Code and Antigravity (GEMINI.md) are supported (ADR-007, SPEC-003 R8.27)
        "adapters": ["claude", "gemini"],
        "skill_link_dirs": [".claude/skills"],
        "require_agent_attribution": True,
    },
    # Commits add a line under CHANGELOG `## [Unreleased]`; `agentctl finish --tag` releases.
    "git": {"push_reminder_threshold": 5},
    "release": {"version_files": []},  # empty list = auto-detect
    "tree": {"agents_md_depth": 2, "annotations": {}},
    # Size budgets for what every conversation loads, and path-scoped standards (SPEC-003 R8.8, R8.15)
    "context": {
        "agents_md_max_chars": 4000,
        "board_max_lines": 40,
        "skill_md_max_lines": 500,
        "always_loaded_max_chars": 12000,
        "mcp_max_chars": 8000,  # MCP tool descriptions + input schemas an agent loads (SPEC-010 R13)
        "mcp_measure": "",  # command printing that number, e.g. the template's `... template_mcp --measure`
        "paths": {},
    },
    # Extra "user says -> command" rows for `agentctl help` (framework rows live in docs_tool.py)
    "help": {"intents": []},
    "project_rules": {"paired_calls": [], "forbidden_imports": []},
}


# (regex, label) pairs shared by auto_commit.py and review_guard.py; keep in sync with .agents/hooks/pre-commit
SECRET_PATTERNS = [
    (r"AIza[0-9A-Za-z_-]{20,}", "Google / Gemini API Key"),
    (r"[0-9]{8,10}:AA[0-9A-Za-z_-]{30,}", "Telegram Bot Token"),
    (r"gh[opsu]_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,}", "GitHub Token"),
    (r"(?<![A-Za-z0-9])sk-ant-[0-9A-Za-z_-]{20,}", "Anthropic API Key"),
    # the look-behind keeps words such as `Risk-Task-…` from matching (Refs: ISSUE-005)
    (r"(?<![A-Za-z0-9])sk-(?:proj-)?[0-9A-Za-z_-]{20,}", "OpenAI / Generic Secret Key"),
    (r"(?:AKIA|ASIA)[0-9A-Z]{16}", "AWS Access Key ID"),
    (r"xox[abposr]-[0-9A-Za-z-]{10,}", "Slack Token"),
    (r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY", "Private Key"),
    (r"(?<![A-Za-z0-9])[sr]k_live_[0-9A-Za-z]{16,}", "Stripe Live Key"),  # ISSUE-076
    (r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}", "JSON Web Token"),
]


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------



# Split out in SPEC-022 R4; re-exported (`X as X`) so every `from project_config import …` keeps working
from agent_identity import AGENT_ENV_MARKERS as AGENT_ENV_MARKERS  # noqa: E402
from agent_identity import _agent_from_tasks as _agent_from_tasks
from agent_identity import detect_agent_from_env as detect_agent_from_env
from agent_identity import resolve_agent_identity as resolve_agent_identity
from toml_mini import _MiniToml as _MiniToml  # noqa: E402
from toml_mini import _scalar as _scalar
from toml_mini import _split_key as _split_key
from toml_mini import _strip_comment as _strip_comment
from toml_mini import _ValueParser as _ValueParser
from toml_mini import parse_toml as parse_toml
from versioning import AUTO_VERSION_FILES as AUTO_VERSION_FILES  # noqa: E402
from versioning import SECTION_ORDER as SECTION_ORDER
from versioning import UNRELEASED as UNRELEASED
from versioning import _read_version_from as _read_version_from
from versioning import _write_version_to as _write_version_to
from versioning import add_unreleased_entry as add_unreleased_entry
from versioning import bump_semver as bump_semver
from versioning import ensure_unreleased as ensure_unreleased
from versioning import read_version as read_version
from versioning import release_bump as release_bump
from versioning import release_unreleased as release_unreleased
from versioning import unreleased_entries as unreleased_entries
from versioning import version_files as version_files
from versioning import write_version as write_version


def framework_dir(root: Path) -> Path:
    """The framework's `.agents` folder serving `root`: the project's own copy, or the shared one (SPEC-009).

    Args:
        root: Project root.

    Returns:
        `root/.agents` when the project carries `.agents/bin`, else the folder this library was loaded from.
    """
    own = root / ".agents"
    return own if (own / "bin").is_dir() else Path(__file__).resolve().parents[1]


def find_project_root(start: Path | None = None) -> Path:
    """Walk upward until a directory containing `.agents/project.toml` or `.git` is found.

    Args:
        start: Directory to start searching from. Defaults to the current working directory.

    Returns:
        The first ancestor (including `start`) that looks like a project root, or
        `start` itself when nothing matches.
    """
    current = (start or Path.cwd()).resolve()
    for candidate in (current, *current.parents):
        if (candidate / CONFIG_RELATIVE_PATH).exists() or (candidate / ".git").exists():
            return candidate
    return current


def load_config(root: Path | None = None) -> dict[str, Any]:
    """Return DEFAULT_CONFIG deep-merged with the project's `.agents/project.toml`.

    Args:
        root: Project root directory. Auto-detected with `find_project_root()` when omitted.

    Returns:
        A new configuration dictionary; callers may mutate it freely.
    """
    project_root = root or find_project_root()
    config_path = project_root / CONFIG_RELATIVE_PATH
    user_config: dict[str, Any] = {}
    if config_path.exists():
        user_config = parse_toml(config_path.read_text(encoding="utf-8"))
    return _deep_merge(copy.deepcopy(DEFAULT_CONFIG), user_config)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge `override` into `base` (dict values merge, other values replace).

    Args:
        base: Dictionary that receives the merged values (mutated in place).
        override: Dictionary whose values take precedence.

    Returns:
        The mutated `base` dictionary.
    """
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            base[key] = _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


# ---------------------------------------------------------------------------
# Architecture helpers (layers / source roots)
# ---------------------------------------------------------------------------


def layer_rank(config: dict[str, Any]) -> dict[str, int]:
    """Map each layer name to its rank (0 = top layer). Nested lists share one rank.

    Args:
        config: Loaded project configuration.

    Returns:
        Dictionary of `layer name -> rank`.
    """
    ranks: dict[str, int] = {}
    for idx, entry in enumerate(config["architecture"]["layers"]):
        for name in entry if isinstance(entry, list) else [entry]:
            ranks[str(name)] = idx
    return ranks


def layer_names_top_down(config: dict[str, Any]) -> list[str]:
    """List layer names ordered from the top layer to the bottom layer.

    Args:
        config: Loaded project configuration.

    Returns:
        Layer names in rank order.
    """
    return list(layer_rank(config).keys())


def source_root_prefixes(config: dict[str, Any]) -> list[str]:
    """Return relative source roots, expanded for monorepo workspaces.

    Args:
        config: Loaded project configuration.

    Returns:
        Relative paths such as `src/my_app` or `packages/api/src`.
    """
    roots = [r.strip("/") for r in config["architecture"]["source_roots"]]
    workspaces = [w.strip("/") for w in config["project"].get("workspaces", []) if w.strip("/") not in ("", ".")]
    expanded = [f"{ws}/{r}" for ws in workspaces for r in roots]
    return expanded or roots


def source_dirs(root: Path, config: dict[str, Any]) -> list[Path]:
    """Return the source directories that actually exist on disk.

    Args:
        root: Project root directory.
        config: Loaded project configuration.

    Returns:
        Absolute paths of existing source roots.
    """
    return [root / p for p in source_root_prefixes(config) if (root / p).is_dir()]


def detect_layer(rel_path: str, config: dict[str, Any]) -> str | None:
    """Return the architectural layer that a repo-relative path belongs to.

    Args:
        rel_path: POSIX-style path relative to the project root, e.g. `src/app/services/x.py`.
        config: Loaded project configuration.

    Returns:
        The layer name, or None when the path is outside every configured layer.
    """
    ranks = layer_rank(config)
    for prefix in source_root_prefixes(config):
        if rel_path.startswith(prefix + "/"):
            first = rel_path[len(prefix) + 1 :].split("/", 1)[0]
            stem = Path(first).stem
            for cand in (first, stem, stem.lower()):
                if cand in ranks:
                    return cand
    return None


# ---------------------------------------------------------------------------
# Version helpers (language agnostic)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Agent identity
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Git & Markdown helpers
# ---------------------------------------------------------------------------


def venv_moved(root: Path) -> bool:
    """Tell whether the project `.venv` was created in another folder (the project was moved or copied).

    Virtual environments store absolute paths in their launcher scripts (`.venv/bin/mypy`, ...),
    so after moving a project those tools fail with "No such file or directory" even though
    `uv run python` still works. The fix is to rebuild `.venv` from `uv.lock`.

    Args:
        root: Project root directory.

    Returns:
        True when a launcher in `.venv/bin` points to a different `.venv`.
    """
    bin_dir = root / ".venv" / "bin"
    if not bin_dir.is_dir():
        return False
    here = {str(root / ".venv"), str((root / ".venv").resolve())}
    for script in sorted(bin_dir.iterdir()):
        if script.is_symlink() or not script.is_file():
            continue
        try:
            head = script.read_bytes()[:600].decode("utf-8", errors="ignore")
        except OSError:
            continue
        if head.startswith("#!") and "/.venv/bin/python" in head:
            return not any(f"{h}/bin/python" in head for h in here)
    return False


def git_changed_files(root: Path) -> list[tuple[str, str]]:
    """List uncommitted changes as `(status, path)` pairs.

    Uses `git status --porcelain -z` so paths with spaces or CJK characters are
    returned verbatim (no quoting) and the first line is never mangled by stripping.
    Untracked directories are expanded into individual files.

    Args:
        root: Repository root directory.

    Returns:
        List of `(two-letter status with spaces removed, repo-relative path)`; empty
        when `root` is not a git repository.
    """
    res = subprocess.run(
        ["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        return []
    entries = res.stdout.split("\0")
    items: list[tuple[str, str]] = []
    idx = 0
    while idx < len(entries):
        entry = entries[idx]
        idx += 1
        if len(entry) < 4:
            continue
        status, path = entry[:2], entry[3:]
        if status[0] in "RC":
            idx += 1  # the next entry is the original path of a rename/copy
        items.append((status.replace(" ", "") or "M", path))
    return items


def md_cell(text: object) -> str:
    """Escape arbitrary text so it renders inside a single Markdown table cell.

    Args:
        text: Any value; converted with `str()`.

    Returns:
        Text with `|` escaped and line breaks converted to `<br/>`.
    """
    value = str(text).replace("\r\n", "\n").replace("\r", "\n")
    return value.replace("|", "\\|").replace("\n", "<br/>")


# ---------------------------------------------------------------------------
# Minimal TOML parser (fallback for Python < 3.11 without tomli)
# ---------------------------------------------------------------------------


