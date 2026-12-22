"""Project scale (`[project] scale`) and its facts, files, baseline and history (SPEC-003 3.0, ADR-006).

Purpose:
    One place that knows what `feature` / `module` / `system` mean for a project:
      - valid values and their order (`rank`), and a readable error for anything else;
      - which template files each scale adds (`SCALE_FILES`, sources in `scale_templates/`);
      - the facts that keep protections on whatever the scale (`active_facts`: public repo,
        released versions);
      - the baseline recorded when a scale is adopted or raised (`.agents/scale-baseline.json`):
        documents that already existed then are only "suggested" fixes, newer ones are "must fix";
      - the history of every change (`.agents/scale-history.json`) and the out-of-date notes put
        on documents no tool maintains any more after a downgrade.
    `agentctl scale` (`.agents/bin/scale_cmd.py`), `check`, `finish` and the task cards use it.
"""
from __future__ import annotations

from datetime import date
import json
import logging
from pathlib import Path
import re
import subprocess
from typing import Any

logger = logging.getLogger(__name__)

SCALES = ("feature", "module", "system")
DEFAULT_SCALE = "system"
TEMPLATE_DIR = Path(__file__).resolve().parent / "scale_templates"
BASELINE_FILE = Path(".agents") / "scale-baseline.json"
HISTORY_FILE = Path(".agents") / "scale-history.json"
ROADMAP = "docs/ROADMAP.md"

# Repo path -> (lowest scale that requires it, template file name, what it is for)
SCALE_FILES: dict[str, tuple[str, str, str]] = {
    "update.sh": ("module", "update.sh", "一鍵更新（可重跑、先備份、依版本標籤）"),
    "SECURITY.md": ("system", "SECURITY.md", "安全問題回報方式與資安底線"),
    "docs/architecture/GLOSSARY.md": ("system", "GLOSSARY.md", "名詞表"),
    ROADMAP: ("system", "ROADMAP.md", "需求與待辦的固定編號清單"),
}
# Documents that get an "out of date" note when the project drops below this scale (R0.6 step 4).
STALE_WHEN_BELOW: dict[str, list[str]] = {
    "system": ["docs/architecture/GLOSSARY.md"],
    "module": ["docs/architecture/ARCHITECTURE.md", "docs/specs/SPECS.md", ROADMAP],
}
STALE_PREFIX = "> ⚠️ 最後一次由 "
# Protections that never depend on the scale (R0.6 table): (name, why it stays on)
ALWAYS_ON = (
    ("資安底線（推送前掃描、帳密、設定層、例外處理）", "一律"),
    ("測試數量只增不減（刪測試檔要寫 Reason 與 Refs）", "一律"),
    ("交接看板與任務卡", "一律"),
    ("已 Accepted 的 ADR", "一律"),
)


class ScaleError(ValueError):
    """Raised when `[project] scale` (or a requested scale) is not one of `SCALES`."""


def validate(value: object) -> str:
    """Check a scale value.

    Args:
        value: Value from `project.toml` or the command line.

    Returns:
        The value when valid.

    Raises:
        ScaleError: When it is not `feature`, `module` or `system`.
    """
    if value not in SCALES:
        raise ScaleError(f"[project] scale = {value!r} 不是可用的值；可用值：{'|'.join(SCALES)}")
    return str(value)


def rank(value: str) -> int:
    """Order of a scale (feature 0, module 1, system 2).

    Args:
        value: A valid scale.

    Returns:
        Its position in `SCALES`.
    """
    return SCALES.index(validate(value))


def project_scale(config: dict[str, Any]) -> str:
    """Read and validate the project's scale.

    Args:
        config: Loaded project configuration.

    Returns:
        The scale (default `system` when the field is missing).
    """
    return validate(config.get("project", {}).get("scale", DEFAULT_SCALE))


def git_out(root: Path, *args: str) -> str:
    """Run git quietly in `root`.

    Args:
        root: Project root.
        *args: Arguments after `git`.

    Returns:
        Standard output, trimmed ("" when git fails).
    """
    res = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)
    return res.stdout.strip() if res.returncode == 0 else ""


def release_tags(root: Path) -> list[str]:
    """Version tags (`v*`) in the repo, newest first.

    Args:
        root: Project root.

    Returns:
        Tag names.
    """
    return [t for t in git_out(root, "tag", "--list", "v*", "--sort=-v:refname").splitlines() if t]


def active_facts(root: Path, config: dict[str, Any]) -> list[tuple[str, str]]:
    """Protections switched on by facts, not by the scale (R0.6).

    Args:
        root: Project root.
        config: Loaded project configuration.

    Returns:
        `(protection, reason)` pairs, the always-on ones included.
    """
    facts = list(ALWAYS_ON)
    if config.get("project", {}).get("visibility") == "public":
        facts.append(("公開 repo 規則（推送擋 email、必須有 SECURITY.md）", 'visibility = "public"'))
    tags = release_tags(root)
    if tags:
        facts.append(("已發布版本的更新與資料遷移（update.sh 必須存在）", f"有版本標籤 {tags[0]}"))
    return facts


def required_files(root: Path, config: dict[str, Any], scale: str) -> dict[str, str]:
    """Files this project must have at `scale`, plus those its facts require.

    Args:
        root: Project root.
        config: Loaded project configuration.
        scale: Scale to evaluate.

    Returns:
        Repo path -> reason (`scale` or the fact that requires it).
    """
    need = {p: f"{lvl} 級" for p, (lvl, _t, _d) in SCALE_FILES.items() if rank(lvl) <= rank(scale)}
    if config.get("project", {}).get("visibility") == "public":
        need.setdefault("SECURITY.md", "公開 repo")
    if release_tags(root):
        need.setdefault("update.sh", "已有版本標籤")
    return need


def render_template(rel: str, project_name: str) -> str:
    """Text of the template for a scale file.

    Args:
        rel: Repo path from `SCALE_FILES`.
        project_name: Name substituted for `{name}`.

    Returns:
        File content.
    """
    return (TEMPLATE_DIR / SCALE_FILES[rel][1]).read_text(encoding="utf-8").replace("{name}", project_name)


def add_missing_files(root: Path, paths: list[str], project_name: str) -> list[str]:
    """Write the templates for `paths` that do not exist yet (never overwrites).

    Args:
        root: Project root.
        paths: Repo paths from `SCALE_FILES`.
        project_name: Project name for the templates.

    Returns:
        Paths that were written.
    """
    written = []
    for rel in paths:
        target = root / rel
        if target.exists() or rel not in SCALE_FILES:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render_template(rel, project_name), encoding="utf-8")
        if rel.endswith(".sh"):
            target.chmod(0o755)
        written.append(rel)
    logger.info("added scale files: %s", written)
    return written


def tracked_docs(root: Path) -> list[str]:
    """Markdown documents in the project (git-tracked, else on disk).

    Args:
        root: Project root.

    Returns:
        Sorted repo-relative paths.
    """
    listed = git_out(root, "ls-files", "*.md")
    if listed:
        return sorted(p for p in listed.splitlines() if (root / p).is_file())
    return sorted(p.relative_to(root).as_posix() for p in root.glob("**/*.md") if ".git" not in p.parts)


def record_baseline(root: Path, config: dict[str, Any], scale: str, origin: str) -> dict[str, Any]:
    """Record which documents exist when a scale is adopted or raised (R0.5 step 3).

    Args:
        root: Project root.
        config: Loaded project configuration (its facts count too).
        scale: The scale now in effect.
        origin: `update` (field added by `agentctl update`), `upgrade`, `downgrade` or `new`.

    Returns:
        The baseline written to `.agents/scale-baseline.json`.
    """
    need = required_files(root, config, scale)
    data = {
        "scale": scale, "origin": origin, "recorded_at": date.today().isoformat(), "commit": git_out(root, "rev-parse", "HEAD"),
        "docs": tracked_docs(root), "missing": sorted(p for p in need if not (root / p).exists()),
    }
    path = root / BASELINE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data


def load_baseline(root: Path) -> dict[str, Any]:
    """Read the recorded baseline.

    Args:
        root: Project root.

    Returns:
        Baseline dict, or {} when none was recorded.
    """
    path = root / BASELINE_FILE
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except json.JSONDecodeError:
        logger.warning("unreadable %s; treated as no baseline", path)
        return {}


def is_pre_baseline(root: Path, rel: str) -> bool:
    """Whether a document existed (unchanged) before the baseline, so its gaps are only suggestions.

    Args:
        root: Project root.
        rel: Repo-relative document path.

    Returns:
        True when listed in the baseline and not modified since it was recorded.
    """
    base = load_baseline(root)
    if rel not in base.get("docs", []):
        return False
    if base.get("commit"):  # changed since the baseline commit (committed or not)?
        changed = subprocess.run(["git", "diff", "--quiet", base["commit"], "--", rel], cwd=root, check=False).returncode != 0
        return not changed
    since = git_out(root, "log", "--since", base.get("recorded_at", "1970-01-01") + " 23:59:59", "--format=%H", "--", rel)
    dirty = git_out(root, "status", "--porcelain", "--", rel)
    return not since and not dirty


def append_history(root: Path, entry: dict[str, Any]) -> None:
    """Add one scale change to `.agents/scale-history.json`.

    Args:
        root: Project root.
        entry: `{date, from, to, reason, agent}`.
    """
    path = root / HISTORY_FILE
    history = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    history.append(entry)
    path.write_text(json.dumps(history, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_history(root: Path) -> list[dict[str, Any]]:
    """Read every recorded scale change.

    Args:
        root: Project root.

    Returns:
        History entries, oldest first.
    """
    path = root / HISTORY_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


def set_project_scale(text: str, scale: str) -> str:
    """Write `scale = "<scale>"` into the `[project]` table of `project.toml` text.

    Args:
        text: Current `project.toml` content.
        scale: Valid scale.

    Returns:
        Updated text (comments and other keys kept).
    """
    line = f'scale = "{validate(scale)}"'
    if re.search(r"(?m)^scale\s*=", text):
        return re.sub(r'(?m)^scale\s*=.*$', line, text, count=1)
    comment = "# Project scale: feature | module | system (ADR-006; `agentctl scale set` changes it)\n"
    match = re.search(r"(?m)^\[project\]\s*$", text)
    if not match:
        return text.rstrip("\n") + f"\n\n[project]\n{comment}{line}\n"
    nxt = re.search(r"(?m)^\[", text[match.end():])
    end = match.end() + nxt.start() if nxt else len(text)
    body = text[:end].rstrip("\n")
    return f"{body}\n{comment}{line}\n" + ("\n" + text[end:] if nxt else "")


def mark_stale(root: Path, rel: str, scale: str) -> bool:
    """Put (or refresh) the "last checked at <scale> level" note under a document's title.

    Args:
        root: Project root.
        rel: Repo-relative document path.
        scale: The scale that last maintained it.

    Returns:
        True when the file exists and was updated.
    """
    path = root / rel
    if not path.is_file():
        return False
    note = f"{STALE_PREFIX}{scale} 級檢查：{date.today().isoformat()}（降級後不再由工具維護，重新升級時會再檢查）"
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if not ln.startswith(STALE_PREFIX)]
    at = 1 if lines and lines[0].startswith("#") else 0
    lines[at:at] = ["", note] if at else [note, ""]
    path.write_text("\n".join(lines).replace("\n\n\n", "\n\n") + "\n", encoding="utf-8")
    return True


def clear_stale(root: Path, rel: str) -> bool:
    """Remove the out-of-date note after the project is raised again.

    Args:
        root: Project root.
        rel: Repo-relative document path.

    Returns:
        True when a note was removed.
    """
    path = root / rel
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8")
    kept = "\n".join(ln for ln in text.splitlines() if not ln.startswith(STALE_PREFIX)).replace("\n\n\n", "\n\n") + "\n"
    if kept == text:
        return False
    path.write_text(kept, encoding="utf-8")
    return True


def file_findings(root: Path, config: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Required files the project is missing at its scale (R0.3, R0.5).

    A file that was already missing when `agentctl update` first recorded the scale is only a
    suggestion (S2); `agentctl finish` still lists it until it exists (R0.5 step 4).

    Args:
        root: Project root.
        config: Loaded project configuration.

    Returns:
        `(errors, suggestions)` message lists.
    """
    scale = project_scale(config)
    base = load_baseline(root)
    grandfathered = set(base.get("missing", [])) if base.get("origin") == "update" else set()
    errors, suggestions = [], []
    for rel, why in sorted(required_files(root, config, scale).items()):
        if (root / rel).exists():
            continue
        fix = f"agentctl scale set {scale} --yes 補上範本"
        if rel in grandfathered:
            suggestions.append(f"ℹ️ 建議補：{rel}（{why}；更新前就缺，發版前 finish 會要求）。{fix}")
        else:
            errors.append(f"❌ [RULE-CORE-014] 缺少 {rel}（{why}）。修正：{fix}")
    higher = [p for p, (lvl, _t, _d) in SCALE_FILES.items() if rank(lvl) > rank(scale) and not (root / p).exists()]
    if higher:
        suggestions.append(f"ℹ️ 更高級別才需要：{', '.join(higher)}（目前 {scale} 級，不是錯誤）")
    return errors, suggestions


OWASP_ROWS = (
    ("A01 存取控制", "只綁 127.0.0.1、Host 白名單、`safe_resolve_under`、MCP `confirm`、`ACCESS_MODE`"),
    ("A02 安全設定", "嚴格 CSP 與安全標頭、500 不洩漏、`.env` 600、`.env.example` 不放真值"),
    ("A03 供應鏈", "uv.lock／pnpm-lock、CI 的 pip-audit／pnpm audit／授權檢查、actions 鎖 SHA"),
    ("A04 加密", "session cookie HttpOnly＋SameSite、HMAC 簽章、異地備份加密"),
    ("A05 注入", "ORM 參數化、不用 shell=True、`safe.js` 跳脫、嚴格 CSP"),
    ("A06 不安全的設計", "規格寫「不做什麼」、多角色計畫、預覽與確認、請求大小上限"),
    ("A07 身分驗證", "`token`／`login` 模式、存取碼不放網址、log 遮蔽"),
    ("A08 完整性", "原子寫入、冪等鍵、備份 API 與還原演練、只更新到發布標籤"),
    ("A09 日誌與警示", "模組 logger、run id、遮蔽秘密、CI 結果用 `agentctl ci --wait` 確認"),
    ("A10 例外處理", "錯誤類型決定狀態碼、禁止空的 except、技術債上限"),
)
TWELVE_ROWS = (
    ("I 程式碼庫", "照做"), ("II 依賴", "照做"), ("III 設定", "照做"), ("IV 外部服務", "照做"),
    ("V 建置、發布、執行", "調整：沒有建置步驟，發布用版本標籤"), ("VI 程序", "調整：狀態在資料庫與 DATA_DIR"),
    ("VII 綁定埠", "照做"), ("VIII 並行", "待填"), ("IX 可隨時丟棄", "照做"), ("X 開發與正式一致", "照做"),
    ("XI 日誌", "調整：寫到 DATA_DIR/logs/"), ("XII 管理工作", "照做"),
)
OWASP_HEADING = "## OWASP Top 10 對照"
TWELVE_HEADING = "## Twelve-Factor 對照"
PENDING = "待填"


def mapping_sections() -> str:
    """The OWASP Top 10 and Twelve-Factor mapping sections for `ARCHITECTURE.md` (SPEC-003 R6.2).

    Returns:
        Markdown with the template's defaults filled in and `待填` where the project must decide.
    """
    owasp = "\n".join(f"| {name} | 範本：{done} | | {PENDING} |" for name, done in OWASP_ROWS)
    twelve = "\n".join(f"| {name} | {verdict} |" for name, verdict in TWELVE_ROWS)
    return (f"\n{OWASP_HEADING}\n\n> 規則見 `docs/standards/security/owasp_top10.md`。確認每類的做法，"
            f"在「缺口」寫還沒做的事（沒有就寫「無」）；`{PENDING}` 都換掉後 `agentctl scan` 與 `finish` 才通過。\n\n"
            "| 類別 | 本專案的做法 | 相關紀錄 | 缺口 |\n|---|---|---|---|\n" + owasp +
            f"\n\n{TWELVE_HEADING}\n\n> 規則見 `docs/standards/architecture/twelve_factor.md`。每條寫照做、調整或不適用；"
            "調整與不適用要寫理由。\n\n| 條目 | 結論與理由 |\n|---|---|\n" + twelve + "\n")


def mapping_gaps(root: Path) -> list[str]:
    """What is missing from the OWASP and Twelve-Factor mapping in `ARCHITECTURE.md`.

    Args:
        root: Project root.

    Returns:
        Problem messages (empty when both sections exist and nothing is `待填`).
    """
    path = root / "docs" / "architecture" / "ARCHITECTURE.md"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    gaps = [f"ARCHITECTURE.md 沒有「{h[3:]}」一節" for h in (OWASP_HEADING, TWELVE_HEADING) if h not in text]
    for heading in (OWASP_HEADING, TWELVE_HEADING):
        if heading in text:
            section = text.split(heading, 1)[1].split("\n## ", 1)[0]
            pending = section.count(f"| {PENDING} |")
            if pending:
                gaps.append(f"ARCHITECTURE.md 的「{heading[3:]}」還有 {pending} 格待填")
    return gaps


def add_mapping_sections(root: Path) -> bool:
    """Append the mapping sections to `ARCHITECTURE.md` when they are missing (never overwrites).

    Args:
        root: Project root.

    Returns:
        True when they were added.
    """
    path = root / "docs" / "architecture" / "ARCHITECTURE.md"
    if not path.is_file() or OWASP_HEADING in path.read_text(encoding="utf-8"):
        return False
    path.write_text(path.read_text(encoding="utf-8").rstrip("\n") + "\n" + mapping_sections(), encoding="utf-8")
    return True
