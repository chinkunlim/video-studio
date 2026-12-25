"""Review roles: the professional angles a plan or a review looks from (SPEC-023, ADR-024).

Purpose:
    A project's kickoff plan covers every role; later work covers the ADR-006 baseline for its
    scope plus the roles the change suggests (paths it touches, words in its title or description).
    `agentctl roles`, `agentctl plan` and the `kickoff` gate of `agentctl check` read this catalog.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from fnmatch import fnmatch
from pathlib import Path

logger = logging.getLogger(__name__)

KICKOFF_MARK = "<!-- plan-type: kickoff -->"
CODE_SUFFIXES = (".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".gs", ".kt", ".swift", ".sh")


@dataclass(frozen=True)
class Role:
    """One professional angle.

    Args:
        id: Stable id used on the command line (`--roles privacy`).
        name: Display name (Traditional Chinese, with the ADR-006 role it absorbs).
        focus: Questions this role asks.
        paths: fnmatch patterns of repo-relative paths that call for this role.
        keywords: Lower-case words in a title or description that call for this role.
        standards: Standards worth loading for this role (repo-relative).
    """

    id: str
    name: str
    focus: tuple[str, ...]
    paths: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    standards: tuple[str, ...] = ()


@dataclass
class Suggestion:
    """A role suggested for one piece of work.

    Args:
        role: The role.
        baseline: True when the scope's baseline requires it (ADR-006).
        reasons: Why it was suggested (matched path or word).
    """

    role: Role
    baseline: bool = False
    reasons: list[str] = field(default_factory=list)


ROLES: tuple[Role, ...] = (
    Role("product", "產品範圍（PM）", ("要解決誰的什麼問題？", "做到哪裡就夠？哪些明確不做？"),
         ("docs/ROADMAP.md", "README.md", "docs/architecture/FEATURES.md"), ("新功能", "需求", "feature", "範圍", "使用者")),
    Role("architecture", "軟體架構與後端", ("分層方向對嗎？", "模組責任清楚、沒有循環依賴？", "後端的介面與錯誤處理一致？"),
         ("src/*/services/*", "src/*/adapters/*", "*/project.toml", "src/*/entrypoints/*"),
         ("架構", "分層", "重構", "模組", "後端", "refactor", "layer"), ("docs/standards/architecture/layers.md",)),
    Role("ai-collab", "AI Agent 協作", ("AI 照規則做得到嗎？指令與說法對得上？", "skill 會在對的時候觸發？"),
         ("AGENTS.md", "CLAUDE.md", "GEMINI.md", ".agents/skills/*", ".claude/*", ".mcp.json"),
         ("agent", "skill", "提示", "prompt", "claude", "hook"), ("docs/standards/MULTI_AGENT_COLLABORATION.md",)),
    Role("security", "資訊安全", ("輸入有驗證？秘密不進程式與 log？", "權限最小、預設關閉？"),
         ("*auth*", "*secret*", "*config/*", "*guard*", "*.env*", "*security*"),
         ("密碼", "token", "權限", "登入", "上傳", "秘密", "金鑰", "auth", "secret", "password", "mcp"),
         ("docs/standards/security/owasp_top10.md",)),
    Role("qa", "測試品質（QA）", ("每個需求都有會失敗的測試？", "測試離線、可重複？"),
         ("tests/*",), ("測試", "test", "bug", "修正", "fix")),
    Role("release", "發版與 DevOps", ("CI 會擋下壞掉的版本？", "發版步驟能重來、能回退？"),
         (".github/*", "CHANGELOG.md", "changelog.d/*", "update.sh", "*release*", "Dockerfile*"),
         ("發版", "部署", "ci", "release", "deploy")),
    Role("dx", "開發者體驗（CLI）", ("指令好找、參數一致？", "錯誤訊息說明原因與下一步？"),
         ("scripts/*", ".agents/bin/*", "*cli*"), ("指令", "cli", "參數", "help")),
    Role("docs", "文件與可追溯性", ("文件與程式同步？", "需求、決策、問題、測試互相連得到？"),
         ("docs/*", "*.md"), ("文件", "說明", "readme", "docs", "adr", "規格")),
    Role("governance", "規則治理", ("新規則能自動檢查嗎？", "和既有規則、ADR 衝突嗎？"),
         ("AGENTS.md", "docs/standards/*", "docs/adr/*", "*rule*"), ("規則", "規範", "rule", "標準")),
    Role("privacy", "隱私與個資", ("收集了哪些個資？存哪裡、多久？", "log、紀錄與匯出會不會帶出個資？"),
         ("*transcript*", "*conversation*", "*logs*", "*export*"),
         ("個資", "隱私", "email", "學生", "姓名", "電話", "privacy", "紀錄")),
    Role("reliability", "可靠性", ("外部呼叫有逾時與重試？", "失敗時資料不會壞、能恢復？"),
         ("*jobs*", "*process*", "src/*/adapters/*", "*worker*"), ("逾時", "重試", "失敗", "timeout", "retry", "背景")),
    Role("code-health", "程式碼健康", ("函數夠小、命名清楚？", "沒有重複與死碼？"),
         (), ("重構", "清理", "重複", "refactor", "cleanup", "複雜")),
    Role("supply-chain", "供應鏈", ("新增的套件必要、維護中、版本鎖定？", "CI action 固定到 commit？"),
         ("pyproject.toml", "uv.lock", "package.json", "pnpm-lock.yaml", ".github/workflows/*", ".github/dependabot.yml"),
         ("套件", "依賴", "升級", "dependency", "upgrade")),
    Role("portability", "跨平台", ("Windows、macOS、Linux 都能跑？", "路徑與換行沒有寫死？"),
         ("*.sh", "*.ps1", "*platform*", "Brewfile"), ("windows", "linux", "跨平台", "路徑", "shell")),
    Role("observability", "可觀測性與維運", ("重要流程有開始、結束、例外的 log？", "出事時查得到是哪一次執行？"),
         ("*logging*", "*log*", "*health*", "*status*"), ("log", "監控", "維運", "日誌", "健康")),
    Role("records", "決策紀錄成本", ("這個決定要寫 ADR 嗎？這個 bug 要寫 ISSUE 嗎？", "紀錄的成本與價值相稱？"),
         ("docs/adr/*", "docs/known-issues/*", ".agents/tasks/*"), ("決策", "取捨", "issue", "adr", "紀錄")),
    Role("frontend", "前端、UX 與無障礙", ("鍵盤操作、對比、螢幕閱讀器可用？", "流程步驟少、錯誤說得清楚？"),
         ("*.html", "*.css", "*.tsx", "*.jsx", "*.vue", "*web*", "*static/*"),
         ("網頁", "畫面", "介面", "ui", "ux", "按鈕", "無障礙"), ("docs/standards/web/taste_design.md",)),
    Role("threat-model", "威脅建模", ("攻擊者從哪裡進來（MCP、HTTP、hook、更新通道、檔案內容）？", "被注入的文字能讓 AI 做什麼？"),
         ("*mcp*", "*http*", "*api*", "*guard*", "*update*", "*hook*", "*upload*"),
         ("mcp", "api", "http", "上傳", "webhook", "注入", "外部", "injection")),
    Role("ai-context", "AI 上下文成本", ("每次開工要讀多少 token？", "MCP 工具說明與 skill 描述夠短、不互相打架？"),
         ("AGENTS.md", ".agents/skills/*/SKILL.md", "*mcp*", "docs/standards/*"),
         ("mcp", "skill", "token", "上下文", "context", "說明")),
    Role("onboarding", "新使用者上手", ("第一次照 README 能從零裝好並完成第一個操作？", "預設值合理、不用先讀一堆文件？"),
         ("README.md", "*init*", "*setup*", "*install*", "update.sh"), ("安裝", "第一次", "新手", "上手", "install", "setup")),
    Role("performance", "效能", ("最常用的指令與頁面夠快？", "資料變多時會不會變慢？"),
         ("*cache*", "*query*", "*db*"), ("慢", "效能", "快取", "performance", "cache", "大量")),
    Role("data-upgrade", "資料與升級遷移", ("資料結構改了，舊資料怎麼辦？", "升級不覆蓋使用者設定與資料、能回退？"),
         ("*migration*", "*migrate*", "*schema*", "*models*", "*update_framework*", "*alembic*"),
         ("資料", "欄位", "遷移", "升級", "migration", "schema", "資料庫")),
    Role("concurrency", "並行與狀態一致性", ("兩個工作或兩個 session 同時跑會不會互相覆蓋？", "狀態檔寫到一半中斷會怎樣？"),
         ("*jobs*", "*registry*", "*lock*", "*thread*", "*async*", "*worker*"), ("同時", "並行", "鎖", "thread", "async", "背景")),
    Role("licensing", "授權與法遵", ("專案有授權嗎？引入的程式與素材授權相容？", "第三方內容有標示來源？"),
         ("LICENSE*", "NOTICE*", "*skills.lock*", "pyproject.toml", "package.json"), ("授權", "license", "第三方", "引用")),
    Role("entropy", "長期維護成本", ("這次新增的程式之後誰維護？", "能不能用既有的東西代替新增？"),
         ("*/__init__.py",), ("新增模組", "新檔案", "大改", "長期")),
)

BY_ID = {role.id: role for role in ROLES}

BASELINE: dict[str, tuple[str, ...]] = {
    "feature": (),
    "module": ("product", "qa", "security"),
    # ADR-006's eleven system roles: backend → architecture, UX → frontend, DevOps → release,
    # data → data-upgrade, operations → observability
    "system": ("product", "qa", "security", "architecture", "frontend", "release", "data-upgrade", "docs", "observability"),
}


def _path_reason(role: Role, path: str) -> str:
    """Why a path calls for a role.

    Args:
        role: The role.
        path: Repo-relative POSIX path.

    Returns:
        A reason, or "" when no pattern matches.
    """
    name = Path(path).name
    hit = next((pat for pat in role.paths if fnmatch(path, pat) or fnmatch(name, pat)), "")
    return f"改到 {path}（{hit}）" if hit else ""


def suggest(paths: list[str], text: str, scope: str) -> list[Suggestion]:
    """Roles for one piece of work: the scope's baseline plus roles matched by path or word.

    Args:
        paths: Repo-relative paths the work touches.
        text: Title and description.
        scope: `feature`, `module` or `system`.

    Returns:
        Suggestions, baseline first, then by number of reasons.
    """
    words = text.lower()
    found: dict[str, Suggestion] = {rid: Suggestion(BY_ID[rid], baseline=True) for rid in BASELINE.get(scope, ())}
    for role in ROLES:
        reasons = [r for r in (_path_reason(role, p) for p in paths) if r][:3]
        reasons += [f"提到「{w}」" for w in role.keywords if w in words]
        if reasons:
            found.setdefault(role.id, Suggestion(role)).reasons.extend(reasons)
    if any(p.endswith(CODE_SUFFIXES) for p in paths) and "qa" not in found:
        found["qa"] = Suggestion(BY_ID["qa"], reasons=["改到程式檔"])
    order = sorted(found.values(), key=lambda s: (not s.baseline, 0 if s.baseline else -len(s.reasons), ROLES.index(s.role)))
    logger.info("suggest scope=%s paths=%d roles=%d", scope, len(paths), len(order))
    return order


def role_sections(roles: list[Role], kickoff: bool) -> str:
    """Plan sections, one per role.

    Args:
        roles: Roles in order.
        kickoff: Add the "現況診斷" field (kickoff plans look at the whole project first).

    Returns:
        Markdown text.
    """
    fields = (["現況診斷"] if kickoff else []) + ["要求", "驗收條件", "不做什麼"]
    parts = []
    for role in roles:
        lines = [f"### {role.name}", "", f"> 要看什麼：{' '.join(role.focus)}"]
        if role.standards:
            lines.append(f"> 相關規範：{'、'.join(f'`{s}`' for s in role.standards)}")
        lines += ["", *[f"- **{name}**：" for name in fields]]
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def kickoff_plan(title: str, num: str, today: date | None = None) -> str:
    """A kickoff plan covering every role (SPEC-023 R4).

    Args:
        title: Plan title.
        num: Three-digit plan number.
        today: Plan date (defaults to today).

    Returns:
        Markdown text carrying `KICKOFF_MARK`.
    """
    mindmap = "\n".join(f"    {role.name}" for role in ROLES)
    return f"""# PLAN-{num}：{title}

{KICKOFF_MARK}
- **類型**：啟動計畫（全部 {len(ROLES)} 個角色；角色目錄：`agentctl roles`）
- **日期**：{(today or date.today()).isoformat()}
- **狀態**：草稿 <!-- 草稿 | 使用者確認 | 實作中 | 完成 -->

> 開工前從每個角色看一次整個專案：先寫「現況診斷」（看到的事實），再寫要求、驗收條件、不做什麼。
> 之後的開發不再全部角色都看：`agentctl roles suggest` 依改動建議角色，由使用者決定。

## 心智圖

```mermaid
mindmap
  root(({title}))
{mindmap}
```

## 各角色的計畫

{role_sections(list(ROLES), kickoff=True)}

## 角色衝突（由使用者決定）

| 衝突 | 角色 A 的主張 | 角色 B 的主張 | 使用者的決定 |
|---|---|---|---|
|  |  |  |  |

## 整合後的優先順序

1. [ ]
"""


def has_kickoff(root: Path) -> bool:
    """Whether the project has a kickoff plan.

    Args:
        root: Project root.

    Returns:
        True when a `docs/plans/NNN-*.md` file carries `KICKOFF_MARK`.
    """
    folder = root / "docs" / "plans"
    return any(KICKOFF_MARK in p.read_text(encoding="utf-8", errors="replace")
               for p in folder.glob("[0-9][0-9][0-9]-*.md")) if folder.is_dir() else False
