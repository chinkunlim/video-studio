"""Completion definition (DoD) by project scale, used by `agentctl finish` (SPEC-003 R3.2, S10, S24).

Purpose:
    Eleven categories decide whether a project is really done: three entry points, install and
    update, data, first use, observability, tests and CI, security, documents, handing over,
    interface, and release. Each item has the lowest scale that needs it. What a script can
    check is checked; the rest is printed as a checklist for the user (never a silent pass).
    The scale used is the project's scale, raised to the creation-time scale of task cards that
    were in progress when the project was lowered and have not been released since (R0.6 step 6).
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import logging
from pathlib import Path
import subprocess
from typing import Any, Callable

from project_config import framework_dir
import roadmap
import scale as sc

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Item:
    """One completion item.

    Attributes:
        category: One of the 11 categories.
        text: What must be true.
        scale: Lowest scale that requires it.
        check: Function `(root, config) -> (ok, detail)`; None means a manual checklist item.
    """

    category: str
    text: str
    scale: str
    check: Callable[[Path, dict[str, Any]], tuple[bool, str]] | None = None


def _exists(rel: str) -> Callable[[Path, dict[str, Any]], tuple[bool, str]]:
    """Check factory: a file must exist.

    Args:
        rel: Repo-relative path.

    Returns:
        Check function.
    """
    return lambda root, _cfg: ((root / rel).exists(), f"缺少 {rel}")


def _update_script(root: Path, config: dict[str, Any]) -> tuple[bool, str]:
    """`update.sh` exists and is executable.

    Args:
        root: Project root.
        config: Loaded configuration (unused).

    Returns:
        `(ok, detail)`.
    """
    path = root / "update.sh"
    return path.is_file() and bool(path.stat().st_mode & 0o111), "缺少可執行的 update.sh（agentctl scale set <級別> --yes 補上）"


def _data_dir(root: Path, config: dict[str, Any]) -> tuple[bool, str]:
    """`.env.example` documents `DATA_DIR` (data lives outside the project).

    Args:
        root: Project root.
        config: Loaded configuration (unused).

    Returns:
        `(ok, detail)`.
    """
    example = root / ".env.example"
    return example.is_file() and "DATA_DIR" in example.read_text(encoding="utf-8"), ".env.example 沒有 DATA_DIR"


def _tests(root: Path, config: dict[str, Any]) -> tuple[bool, str]:
    """At least one test file exists.

    Args:
        root: Project root.
        config: Loaded configuration (unused).

    Returns:
        `(ok, detail)`.
    """
    found = any((root / "tests").rglob("test_*.py")) if (root / "tests").is_dir() else False
    found = found or any(root.glob("**/*.test.[jt]s"))
    return found, "沒有任何測試檔"


def _roadmap_core(root: Path, config: dict[str, Any]) -> tuple[bool, str]:
    """No unfinished `核心` ROADMAP items (R0.5 step 4).

    Args:
        root: Project root.
        config: Loaded configuration (unused).

    Returns:
        `(ok, detail)`.
    """
    left = roadmap.open_core_items(root / sc.ROADMAP)
    return not left, "ROADMAP 核心項目未完成：" + ", ".join(f"{r['id']} {r['title']}" for r in left[:5])


def _security(root: Path, config: dict[str, Any]) -> tuple[bool, str]:
    """The security gate has no FAIL.

    Args:
        root: Project root.
        config: Loaded configuration (unused).

    Returns:
        `(ok, detail)`.
    """
    script = framework_dir(root) / "bin" / "security_check.py"  # SPEC-009: the project's copy or the shared one
    if not script.is_file():
        return True, ""
    res = subprocess.run(["python3", str(script)], cwd=root, capture_output=True, text=True, check=False)
    return res.returncode == 0, "agentctl check 的 security 關卡有錯誤"


def _inventory(root: Path, config: dict[str, Any]) -> tuple[bool, str]:
    """`docs/architecture/FEATURES.md` matches the source (pre-release feature review, R3.5).

    Args:
        root: Project root.
        config: Loaded configuration (unused).

    Returns:
        `(ok, detail)`.
    """
    script = framework_dir(root) / "bin" / "feature_inventory.py"  # SPEC-009: the project's copy or the shared one
    if not script.is_file():
        return True, ""
    res = subprocess.run(["python3", str(script), "--check"], cwd=root, capture_output=True, text=True, check=False)
    return res.returncode == 0, "功能盤點不是最新的：agentctl inventory，逐項檢討後 commit"


def _mappings(root: Path, config: dict[str, Any]) -> tuple[bool, str]:
    """OWASP Top 10 and Twelve-Factor mapping filled in `ARCHITECTURE.md` (SPEC-003 R6.2).

    Args:
        root: Project root.
        config: Loaded configuration (unused).

    Returns:
        `(ok, detail)`.
    """
    gaps = sc.mapping_gaps(root)
    return not gaps, "；".join(gaps)


ITEMS: tuple[Item, ...] = (
    Item("資料", "資料放在專案外的 DATA_DIR（.env.example 有說明）", "feature", _data_dir),
    Item("測試與 CI", "有自動化測試", "feature", _tests),
    Item("資安", "資安底線通過（推送掃描、.env 權限、測試隔離）", "feature", _security),
    Item("安裝與更新", "附可重跑的 update.sh（備份、依版本標籤、遷移）", "module", _update_script),
    Item("測試與 CI", "CI workflow 存在", "module", _exists(".github/workflows/ci.yml")),
    Item("文件", "規格索引 docs/specs/SPECS.md", "module", _exists("docs/specs/SPECS.md")),
    Item("可觀察性", "重要流程有 log（開始、結束、外部呼叫、例外），log 在 DATA_DIR/logs/", "module"),
    Item("發版", "CHANGELOG 記錄這次的變更，版號依語意化版本", "module"),
    Item("資安", "SECURITY.md（回報方式與資安底線）", "system", _exists("SECURITY.md")),
    Item("文件", "名詞表 docs/architecture/GLOSSARY.md", "system", _exists("docs/architecture/GLOSSARY.md")),
    Item("文件", "ROADMAP 的核心項目都已結束", "system", _roadmap_core),
    Item("資安", "ARCHITECTURE.md 的 OWASP Top 10 與 Twelve-Factor 對照已填", "system", _mappings),
    Item("發版", "功能盤點 docs/architecture/FEATURES.md 是最新的，發版前逐項檢討過", "system", _inventory),
    Item("三個入口", "HTTP、MCP、網頁共用同一組 services（有對外服務時）", "system"),
    Item("第一次使用", "新使用者照 README 可以從零安裝並完成第一個操作", "system"),
    Item("給別人用", "安裝、更新、備份還原的說明寫給不懂程式的人也看得懂", "system"),
    Item("介面", "錯誤訊息說明原因與下一步；畫面在手機與桌面都可用（有介面時）", "system"),
)


def carried_scale(root: Path, config: dict[str, Any]) -> tuple[str, list[str]]:
    """Scale to check against, including cards still bound to a higher creation-time scale.

    Args:
        root: Project root.
        config: Loaded project configuration.

    Returns:
        `(scale, ["TASK-NNN (system)", ...])`.
    """
    current = sc.project_scale(config)
    downs = [h for h in sc.load_history(root) if h.get("from") in sc.SCALES and h.get("to") in sc.SCALES
             and sc.rank(h["to"]) < sc.rank(h["from"])]
    if not downs:
        return current, []
    last = downs[-1]
    released_after = any(sc.git_out(root, "log", "-1", "--format=%cs", tag) > last["date"] for tag in sc.release_tags(root)[:1])
    if released_after:
        return current, []
    folder, carried, best = root / ".agents" / "tasks", [], current
    for tid in last.get("tasks", []):
        for f in folder.glob(f"{tid}-*.json"):
            card_scale = json.loads(f.read_text(encoding="utf-8")).get("scale_at_create", current)
            if card_scale in sc.SCALES and sc.rank(card_scale) > sc.rank(current):
                carried.append(f"{tid} ({card_scale})")
                best = card_scale if sc.rank(card_scale) > sc.rank(best) else best
    return best, carried


def evaluate(root: Path, config: dict[str, Any]) -> dict[str, Any]:
    """Run every completion item for the effective scale.

    Args:
        root: Project root.
        config: Loaded project configuration.

    Returns:
        `{scale, carried, results: [(ok, category, text)], manual: [(category, text)]}`.
    """
    level, carried = carried_scale(root, config)
    required = sc.required_files(root, config, level)
    results, manual = [], []
    for item in ITEMS:
        needed = sc.rank(item.scale) <= sc.rank(level) or (item.check is _update_script and "update.sh" in required) \
            or (item.text.startswith("SECURITY.md") and "SECURITY.md" in required)
        if not needed:
            continue
        if item.check is None:
            manual.append((item.category, item.text))
            continue
        ok, detail = item.check(root, config)
        results.append((ok, item.category, item.text if ok else f"{item.text}：{detail}"))
    logger.info("dod scale=%s failed=%d", level, sum(1 for ok, *_ in results if not ok))
    return {"scale": level, "carried": carried, "results": results, "manual": manual}


def checklist(scale: str) -> list[str]:
    """Readable completion definition for a scale (printed when a project is created).

    Args:
        scale: Project scale.

    Returns:
        One line per item, auto-checked ones marked `[自動]`.
    """
    return [f"[{'自動' if i.check else '人工'}] {i.category}：{i.text}" for i in ITEMS if sc.rank(i.scale) <= sc.rank(scale)]
