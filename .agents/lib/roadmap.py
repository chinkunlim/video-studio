"""Read and append `docs/ROADMAP.md` items (`R-NN`), shared by `agentctl scale` and `finish`.

Purpose:
    ROADMAP rows are `| R-NN | 類別 | 項目 | 狀態 | 來源 | 備註 |`. Numbers are never reused and rows
    are never deleted, only their status changes. Rows in category `核心` that are not finished
    keep `agentctl finish` from passing (SPEC-003 R0.5 step 4). Phase 4 (R4.3) builds on this.
"""
from __future__ import annotations

import logging
from pathlib import Path
import re
from typing import Any

logger = logging.getLogger(__name__)

ROW_RE = re.compile(r"^\|\s*(R-\d+)\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|")
CLOSED = {"完成", "放棄", "被取代"}


def items(path: Path) -> list[dict[str, Any]]:
    """Parse the `R-NN` rows of a ROADMAP.

    Args:
        path: ROADMAP file.

    Returns:
        Dicts with `id`, `category`, `title`, `status`.
    """
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        m = ROW_RE.match(line)
        if m:
            rows.append({"id": m.group(1), "category": m.group(2), "title": m.group(3), "status": m.group(4)})
    return rows


def open_core_items(path: Path) -> list[dict[str, Any]]:
    """Unfinished `核心` rows (they block `finish`).

    Args:
        path: ROADMAP file.

    Returns:
        Rows whose category is `核心` and whose status is not closed.
    """
    return [r for r in items(path) if r["category"] == "核心" and r["status"] not in CLOSED]


def _requirements_table_end(lines: list[str]) -> int:
    """Index of the last row of the first table (the `R-NN` table), not of the last table in the file.

    Appending after the file's last row put requirements into the `#NN` table (ISSUE-017).

    Args:
        lines: ROADMAP lines.

    Returns:
        Line index of the first table's last row (its separator when it has no rows yet).
    """
    start = next((i for i, ln in enumerate(lines) if ln.startswith("|")), None)
    if start is None:
        return len(lines) - 1
    end = start
    while end + 1 < len(lines) and lines[end + 1].startswith("|"):
        end += 1
    return end


def append(path: Path, entries: list[tuple[str, str]], source: str) -> list[str]:
    """Append new `待辦` rows at the end of the requirements (`R-NN`) table.

    Args:
        path: ROADMAP file (must exist).
        entries: `(category, title)` pairs.
        source: Text for the 來源 column.

    Returns:
        The new `R-NN` ids.
    """
    existing = items(path)
    known = {r["title"] for r in existing if r["status"] not in CLOSED}
    next_no = max((int(r["id"][2:]) for r in existing), default=0) + 1
    lines = path.read_text(encoding="utf-8").splitlines()
    last_row = _requirements_table_end(lines)
    new_ids, new_rows = [], []
    for category, title in entries:
        if title in known:
            continue
        rid = f"R-{next_no:02d}"
        next_no += 1
        new_ids.append(rid)
        new_rows.append(f"| {rid} | {category} | {title} | 待辦 | {source} | |")
    lines[last_row + 1:last_row + 1] = new_rows
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    logger.info("roadmap items added: %s", new_ids)
    return new_ids
