"""Project-wide rules for code-review-guard that used to be checked by hand (ROADMAP R-26).

Purpose:
    - RULE-UI-004: web pages load fonts and JS libraries from `web/vendor/`, not from a CDN, so they work offline.
    - RULE-ARCH-013: `.graphifyignore` keeps third-party code (`vendor/`, `node_modules/`, `site-packages/`,
      `.venv/`) out of the knowledge graph.
    Each check returns `(severity, line, message)` with the file in the message; review_guard adds the rule info.
    Standard library only.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)
Finding = tuple[str, int, str]
WEB_FOLDERS = ("web", "static", "templates")
SKIP_PARTS = {"vendor", "node_modules", ".venv", "venv", "dist", "build", "legacy", ".git"}
EXTERNAL_ASSET = re.compile(r"""<(?:script\b[^>]*\bsrc|link\b[^>]*\bhref)\s*=\s*["'](https?://[^"']+)["']""", re.I)
GRAPH_IGNORES = ("vendor/", "node_modules/", "site-packages/", ".venv/")


def web_pages(root: Path) -> list[Path]:
    """HTML files under a `web/`, `static/` or `templates/` folder, without third-party and build folders.

    Args:
        root: Project root.

    Returns:
        The pages, sorted.
    """
    pages = []
    for path in root.rglob("*.html"):
        parts = set(path.relative_to(root).parts[:-1])
        if parts & SKIP_PARTS or not parts & set(WEB_FOLDERS):
            continue
        pages.append(path)
    return sorted(pages)


def cdn_asset_issues(root: Path) -> list[Finding]:
    """Find `<script src>` and `<link href>` that load from another site (RULE-UI-004).

    Args:
        root: Project root.

    Returns:
        One finding per external asset, naming the page and the URL.
    """
    found: list[Finding] = []
    for page in web_pages(root):
        rel = page.relative_to(root).as_posix()
        for number, line in enumerate(page.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for url in EXTERNAL_ASSET.findall(line):
                found.append(("IMPORTANT", number, f"[CdnAsset] `{rel}` 從外部載入 {url}；用 pnpm 鎖版安裝後複製到 web/vendor/，斷網也能用。"))
    return found


def graphify_ignore_issues(root: Path) -> list[Finding]:
    """Find third-party folders missing from `.graphifyignore` (RULE-ARCH-013).

    Args:
        root: Project root.

    Returns:
        One finding listing what is missing (a line ending in `vendor/`, such as `web/vendor/`, counts as vendor).
    """
    path = root / ".graphifyignore"
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []
    missing = [p for p in GRAPH_IGNORES if not any(ln == p or ln.endswith("/" + p) for ln in lines)]
    if not missing:
        return []
    return [("IMPORTANT", 1, f"[GraphIgnore] `.graphifyignore` 沒有排除 {', '.join(missing)}；第三方程式會灌進知識圖譜。")]
