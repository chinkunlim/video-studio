"""Secrets live in `~/.config/<project>/secrets.env`, not in the project's `.env` (ADR-018, RULE-CORE-005).

Purpose:
    A `.env` inside the project folder is read by every recursive search an agent runs (`grep -r`), and
    the deny list cannot stop that. This module finds the lines of `.env` that hold secrets (by name, or by
    a value matching a known token format) and moves them to the project's credentials folder, which the
    deny list already protects. Values are never printed or logged: only key names are.
    Standard library only (framework file).
"""
from __future__ import annotations

import logging
import re
import time
from pathlib import Path

from project_config import SECRET_PATTERNS

logger = logging.getLogger(__name__)

SECRET_NAME_RE = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|PRIVATE|AUTH)", re.I)
SAFE_NAMES = {"DATA_DIR", "CREDENTIALS_DIR", "LOG_LEVEL", "APP_ENV"}
# bundled into the front end on purpose, so they are public and must stay in .env for the build (ISSUE-064)
PUBLIC_PREFIXES = ("VITE_", "NEXT_PUBLIC_", "EXPO_PUBLIC_", "PUBLIC_", "REACT_APP_")
PATH_VALUE_RE = re.compile(r"^(~|\.{0,2}/|[A-Za-z]:\\)\S*$|\.(json|pem|p12|key)$")  # a path to a file, not the secret
SECRETS_FILE = "secrets.env"


def slug(project: str) -> str:
    """The credentials folder name of a project (same rule as the generated config layer).

    Args:
        project: `[project] name`.

    Returns:
        Lower case, other characters turned into `-` (`"svc demo"` → `"svc-demo"`).
    """
    return re.sub(r"[^a-z0-9-]+", "-", project.lower()).strip("-") or "app"


def credentials_dir(project: str, home: Path | None = None) -> Path:
    """The project's credentials folder.

    Args:
        project: `[project] name`.
        home: Home folder (tests pass a temporary one).

    Returns:
        `~/.config/<slug>/`.
    """
    return (home or Path.home()) / ".config" / slug(project)


def secret_keys(env_text: str) -> list[str]:
    """Keys of `.env` lines that hold a secret.

    A line counts when its value is not empty and either its name looks like a secret
    (`…_KEY`, `…TOKEN…`, `PASSWORD`…) or its value matches a known token format. Paths to credential
    files and front-end variables that are public by design (`VITE_…`, `NEXT_PUBLIC_…`) do not count.

    Args:
        env_text: Content of a `.env` file.

    Returns:
        The keys, in file order.
    """
    found = []
    for line in env_text.splitlines():
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        key = key.removeprefix("export ").strip()
        value = value.strip('"').strip("'")
        if not value or key in SAFE_NAMES or key.startswith(PUBLIC_PREFIXES) or PATH_VALUE_RE.search(value):
            continue
        if SECRET_NAME_RE.search(key) or any(re.search(pattern, value) for pattern, _ in SECRET_PATTERNS):
            found.append(key)
    return found


def move(root: Path, project: str, home: Path | None = None) -> tuple[list[str], Path, Path | None]:
    """Move the secret lines of `root/.env` into `secrets.env` of the credentials folder.

    The original `.env` is first copied, with permission 600, into the credentials folder (not into the
    project, where a backup would be searchable again); lines already in `secrets.env` are replaced.

    Args:
        root: Project root directory.
        project: `[project] name`.
        home: Home folder (tests pass a temporary one).

    Returns:
        `(moved keys, secrets file, backup file or None when nothing moved)`.
    """
    env_file = root / ".env"
    folder = credentials_dir(project, home)
    target = folder / SECRETS_FILE
    text = env_file.read_text(encoding="utf-8") if env_file.is_file() else ""
    keys = secret_keys(text)
    if not keys:
        return [], target, None
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    backup = folder / f"env-backup-{time.strftime('%Y%m%d-%H%M%S')}"
    backup.write_text(text, encoding="utf-8")
    backup.chmod(0o600)
    moving = {k: line for line in text.splitlines() if "=" in line
              for k in [line.split("=", 1)[0].removeprefix("export ").strip()] if k in keys}
    existing = target.read_text(encoding="utf-8").splitlines() if target.is_file() else []
    kept = [line for line in existing if line.split("=", 1)[0].strip() not in moving]
    target.write_text("\n".join([*kept, *moving.values()]) + "\n", encoding="utf-8")
    target.chmod(0o600)
    left = [line for line in text.splitlines() if line not in moving.values()]
    env_file.write_text("\n".join(left) + "\n", encoding="utf-8")
    logger.info("moved %d secret keys to %s", len(keys), target)
    return keys, target, backup
