"""Registry of automated checks and the rule IDs they enforce (SPEC-003 R8.4, R8.17, R8.26).

Purpose:
    Every rule written in `AGENTS.md` or `docs/standards/` carries an ID such as `RULE-CORE-001`
    and a tag naming the check that enforces it (`[檢查：review_guard:docs]`) or `[人工]`.
    This module is the single list of valid check names. `docs_tool.py lint` validates tags
    against it; `review_guard.py` and the git hooks use it to print the rule ID and the fix
    with every finding, and to append rule hits to `DATA_DIR/logs/rule-hits.jsonl`.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

# check name -> (rule ID, how to fix)
CHECKS: dict[str, tuple[str, str]] = {
    "review_guard:docs": ("RULE-CORE-001", "補上檔案開頭用途說明、函式說明與每個參數（Python 用 Args:，JS 用 @param）"),
    "review_guard:security": ("RULE-CORE-005", "把秘密移到 .env，只在 config 層讀取"),
    "review_guard:layer": ("RULE-CORE-007", "改由上層注入依賴，或把讀環境變數移到 config 層"),
    "review_guard:logging": ("RULE-CORE-012", "在檔案開頭加 `logger = logging.getLogger(__name__)`"),
    "review_guard:size": ("RULE-CODE-010", "依職責拆成較小的函式或子模組"),
    "review_guard:params": ("RULE-CODE-011", "把多個參數改成一個資料物件（dataclass）"),
    "review_guard:nesting": ("RULE-CODE-012", "改用 early return 降低巢狀層數"),
    "review_guard:surgical": ("RULE-CODE-013", "不要刪除既有註解；搬移程式時原樣保留註解"),
    "review_guard:project_rule": ("RULE-ARCH-003", "依 .agents/project.toml 的 [project_rules] 修正"),
    "review_guard:syntax": ("RULE-CORE-015", "先修正語法錯誤"),
    "review_guard:strict": ("RULE-CORE-015", "修正 check 列出的每個 ⚠️ 警告；[quality] warnings_fail = true 時警告也不通過"),
    "commit:adr_hints": ("RULE-CORE-003", "看 commit／check --changed 列出的相關 Accepted ADR；改動和它衝突時先停下來問使用者"),
    "commit:record_gate": ("RULE-CORE-004", "修正先 `agentctl issue new`、決策先 `agentctl adr new`，訊息加編號；真的不需要才寫 --no-issue／--no-adr \"原因\""),
    "build_graph:layers": ("RULE-CORE-007", "改由上層注入依賴，下層不可 import 上層"),
    "pre-commit:secrets": ("RULE-CORE-005", "把秘密移到 .env，只在 config 層讀取"),
    "pre-commit:credential_files": ("RULE-CORE-005", "憑證檔放 ~/.config/<專案>/（權限 600），不要加入 git"),
    "pre-commit:data_files": ("RULE-CORE-006", "資料檔放 .env 的 DATA_DIR，不要加入 git"),
    "pre-push:consent": ("RULE-CORE-010", "先列出未推送的 commit 並取得使用者同意"),
    "auto_commit:english": ("RULE-CORE-010", "commit 訊息改用英文"),
    "setup_env:imports": ("RULE-CORE-008", "用 `uv add` / `pnpm add` 宣告依賴"),
    "scan:records": ("RULE-COLLAB-001", "用 `agentctl commit` 與 `agentctl task` 更新看板與任務卡"),
    "scan:iron_laws": ("RULE-CORE-014", "補上一鍵安裝與更新方式"),
    "pre-push:secrets": ("RULE-SEC-001", "移除秘密並撤銷已外洩的金鑰；誤判請登記在 .gitleaksignore（指紋）或該行加 gitleaks:allow"),
    "pre-push:pii": ("RULE-SEC-002", "改用假資料（例：user@example.com）；確認不是個資才在該行加 gitleaks:allow"),
    "review_guard:credentials": ("RULE-SEC-003", "帳密改從 config 讀 .env；設定缺少時直接報錯，不要給預設值"),
    "security:files": ("RULE-SEC-004", "執行 `agentctl doctor --fix`：補 .gitignore 項目並把 .env 權限設為 600、憑證資料夾 700"),
    "security:test_guard": ("RULE-SEC-005", "tests/__init__.py 要有測試隔離守衛（暫存 DATA_DIR、不讀 .env、擋外部連線）"),
    "review_guard:config": ("RULE-SEC-006", "讀 .env 只在 config 層；services 以下改由參數接收 AppConfig；DATA_DIR 子路徑寫成 AppConfig 屬性"),
    "review_guard:except": ("RULE-SEC-007", "在 except 內用 logger.warning/exception 記錄後再處理，或直接 raise"),
    "security:ci": ("RULE-SEC-009", "CI 加上依賴稽核、授權檢查、`permissions: contents: read`，actions 用 commit SHA 鎖版"),
    "security:public": ("RULE-SEC-010", "公開 repo 要有 SECURITY.md；[project] visibility 要與 GitHub 一致"),
    "scale:files": ("RULE-CORE-014", "執行 `agentctl scale set <目前級別> --yes` 補上這個級別需要的範本檔（不覆蓋既有檔案）"),
    "kickoff": ("RULE-CORE-016", "執行 `agentctl plan \"<專案名> 啟動計畫\" --kickoff`，從全部角色寫現況診斷與要求，再請使用者確認（ADR-024）"),
    "scale:scope": ("RULE-CORE-016", "改標工作規模 `agentctl task scope TASK-NNN <規模>`，或加 --reason 寫明為什麼維持較低的規模"),
    "commit-msg:test_removal": ("RULE-TEST-022", "commit 訊息加 `Reason:` 與 `Refs:`（agentctl commit --reason ... --refs ...）"),
    "status:graph": ("RULE-COLLAB-014", "執行 `graphify update .`（只重新解析程式，不花 token）"),
    "sync:mcp": ("RULE-COLLAB-015", "把 MCP 伺服器寫進 .agents/mcp_config.json，再執行 `agentctl sync`"),
    "doctor:peers": ("RULE-COLLAB-016", "把 .env 的 DATA_DIR／CREDENTIALS_DIR 或 [web] port 改成本專案自己的"),
    "spec_trace:scenarios": ("RULE-TEST-023", "在測試加 `@spec SPEC-NNN Sx`，或在規格該場景標 [Superseded by ADR-NNN]"),
    "review_guard:webapp": ("RULE-WEB-002", "把 FastAPI() 移進 create_app(config, ...)"),
    "review_guard:mcp_confirm": ("RULE-WEB-023", "寫入類 MCP 工具加 `confirm: bool = False`，沒確認只回預覽"),
    "review_guard:migration": ("RULE-WEB-034", "還原對舊遷移檔的修改，改成新增一個 alembic revision"),
    "review_guard:transaction": ("RULE-WEB-032", "改用 `with session_scope() as session:`；外部呼叫與長運算移到交易外"),
    "review_guard:path_traversal": ("RULE-WEB-010", "檔案路徑先經過 `safe_resolve_under(root, rel)` 再回傳或開啟"),
    "review_guard:log_secret": ("RULE-CODE-006", "log 不記金鑰、token、密碼；只記是否存在或末四碼"),
    "review_guard:untrusted_html": ("RULE-SEC-040", "文字用 textContent；必須放 HTML 時用 safe.js 的 escHtml／renderUntrusted"),
    "review_guard:unsafe_exec": ("RULE-SEC-042", "不 eval 動態內容；subprocess 用參數串列不用 shell；SQL 用參數化查詢"),
    "review_guard:prompt_mix": ("RULE-SEC-044", "system prompt 只放固定指令；外部內容放 user 訊息並用 <document> 之類的標記包住"),
    "doctor:secrets_in_env": ("RULE-CORE-005", "執行 `python3 scripts/agentctl.py secrets move` 預覽，經使用者同意後 --yes 把秘密搬到 ~/.config/<專案>/secrets.env"),
    "sync:deny": ("RULE-CORE-017", "執行 `python3 scripts/agentctl.py sync` 補上 .claude/settings.json 的框架 deny 清單"),
    "guard:bash": ("RULE-CORE-017", "執行 `python3 scripts/agentctl.py sync` 補上 Bash 守門 hook；被擋下的指令照訊息改寫或問使用者（SPEC-021）"),
    "guard:edit": ("RULE-CORE-017", "執行 `python3 scripts/agentctl.py sync` 補上 Edit 守門 hook（matcher Edit|Write|MultiEdit|NotebookEdit）；修改守門檔案時跳出的確認框由使用者按"),
    "review_guard:timeout": ("RULE-CODE-071", "HTTP 呼叫加 timeout=…，重試與輪詢加次數與總時間上限"),
    "review_guard:offline_test": ("RULE-TEST-001", "單元測試改讀 tests/fixtures/ 的樣本；需要網路的測試移到 tests/e2e/"),
    "review_guard:raises": ("RULE-CODE-003", "在 docstring 加 Raises:，寫明例外型別與觸發條件"),
    "review_guard:inheritance": ("RULE-CODE-027", "改用組合：把父類別的行為注入成協作者或策略函式，繼承最多 2 層"),
    "review_guard:mcp_stdout": ("RULE-WEB-024", "stdio MCP 不寫 stdout；改用 logger（stderr 與 DATA_DIR/logs/）"),
    "review_guard:lock_network": ("RULE-CODE-030", "先在鎖外完成網路呼叫，鎖只包住本地的讀改寫，並在 finally 釋放"),
    "review_guard:orm_import": ("RULE-WEB-030", "經過 adapters/db 的 repository 取得 domain 物件，不直接 import ORM 模型"),
    "review_guard:web_in_services": ("RULE-WEB-003", "request／response 留在 entrypoints，用 pydantic 驗證後轉成 domain 物件再交給 services"),
    "review_guard:static_cache": ("RULE-WEB-009", "改用 NoCacheStaticFiles（Cache-Control: no-cache）提供靜態檔"),
    "review_guard:frozen": ("RULE-CODE-026", "domain 的 dataclass 加 frozen=True；要改值就產生新物件（dataclasses.replace）"),
    "review_guard:elif_chain": ("RULE-CODE-021", "把分派改成註冊表（dict：值 → 函式）或介面擴充，新增選項不必改主流程"),
    "review_guard:localhost": ("RULE-ENV-033", "網址改寫 http://127.0.0.1:<port>"),
    "review_guard:cdn_asset": ("RULE-UI-004", "用 pnpm 鎖版安裝字型與 JS 函式庫，複製到 web/vendor/ 後改用本機路徑"),
    "review_guard:graph_ignore": ("RULE-ARCH-013", "在 .graphifyignore 加上 vendor/（或 web/vendor/）、node_modules/、site-packages/、.venv/"),
    "check:typecheck": ("RULE-CODE-002", "補上參數與回傳值的型別註記，執行 [commands] typecheck（mypy --strict）"),
    "ruff:except": ("RULE-CODE-032", "捕捉具體的例外，記 WARNING／ERROR 後上拋或回傳明確失敗，不要 except: pass"),
    "ruff:log_format": ("RULE-CODE-005", "log 用參數格式：logger.info(\"user=%s\", uid)，不要 f-string（G004）"),
    "commit:left_out": ("RULE-CODE-031", "範圍外還有改動時，確認是否屬於同一個改動，是的話一起提交（--paths 加上它們）"),
    "guard:mcp": ("RULE-SEC-041", "執行 python3 scripts/agentctl.py sync 補上 MCP confirm hook；confirm=true 由使用者在確認框按下（ADR-017）"),
    "ruff:print": ("RULE-CODE-004", "改用模組 logger；只有 entrypoints 可以 print"),
    "ruff:private": ("RULE-CODE-028", "改呼叫公開介面，或把需要的函式改成公開並寫說明"),
    "ruff:injection": ("RULE-SEC-024", "SQL 用參數化或 ORM，識別字無法參數化時先跳脫並寫明原因；不要 shell=True"),
    "docs_check:links": ("RULE-DOCS-010", "依 `agentctl docs check` 的訊息補連結、補索引、改編號或狀態"),
    "tests:web_rules": ("RULE-WEB-043", "照 tests/test_web_rules.py 的訊息改：動作用 data-on-*、樣式用 class、不可信內容用 safe.js"),
    "ci:e2e": ("RULE-WEB-044", "執行 [commands] e2e，修到 CSP 違規與主控台錯誤都是 0"),
    "review_guard:atomic_write": ("RULE-CODE-035", "改用 adapters/storage/fileio 的 atomic_write；讀取到寫回之間要防別的程序就包 file_lock"),
    "review_guard:debt": ("RULE-CODE-037", "改用組合、具體的例外類型或補型別；數量下降時把 [quality.ceilings] 一起調低"),
    "scan:owasp_twelve_factor": ("RULE-ARCH-020", "在 docs/architecture/ARCHITECTURE.md 填 OWASP Top 10 與 Twelve-Factor 對照表"),
    "check:extra": ("RULE-TEST-030", "在 [testing.optional] 打開需要的項目，執行 agentctl check --extra"),
    "docs_lint": ("RULE-DOCS-001", "依 `agentctl docs lint` 的訊息修正規範文件"),
}

# Prefix of a review_guard message -> check name
PREFIX_TO_CHECK: dict[str, str] = {
    "[Docs]": "review_guard:docs", "[Security]": "review_guard:security", "[Layer]": "review_guard:layer",
    "[Logging]": "review_guard:logging", "[Size]": "review_guard:size", "[Params]": "review_guard:params",
    "[Nesting]": "review_guard:nesting", "[Surgical]": "review_guard:surgical",
    "[Project Rule]": "review_guard:project_rule", "[Credential]": "review_guard:credentials",
    "[Config]": "review_guard:config", "[Except]": "review_guard:except", "[Debt]": "review_guard:debt", "[AtomicWrite]": "review_guard:atomic_write", "語法錯誤": "review_guard:syntax",
    "[WebApp]": "review_guard:webapp", "[McpConfirm]": "review_guard:mcp_confirm", "[Migration]": "review_guard:migration",
    "[Transaction]": "review_guard:transaction", "[PathTraversal]": "review_guard:path_traversal", "[LogSecret]": "review_guard:log_secret",
    "[Timeout]": "review_guard:timeout", "[OfflineTest]": "review_guard:offline_test", "[Raises]": "review_guard:raises",
    "[Inherit]": "review_guard:inheritance", "[McpStdout]": "review_guard:mcp_stdout", "[LockNetwork]": "review_guard:lock_network",
    "[OrmImport]": "review_guard:orm_import", "[WebInServices]": "review_guard:web_in_services", "[StaticCache]": "review_guard:static_cache",
    "[Frozen]": "review_guard:frozen", "[ElifChain]": "review_guard:elif_chain",
    "[Localhost]": "review_guard:localhost", "[CdnAsset]": "review_guard:cdn_asset", "[GraphIgnore]": "review_guard:graph_ignore",
    "[UntrustedHtml]": "review_guard:untrusted_html", "[UnsafeExec]": "review_guard:unsafe_exec", "[PromptMix]": "review_guard:prompt_mix",
}


# ruff codes the new-project config enables -> check names above (SPEC-010 R2)
RUFF_CODE_TO_CHECK = {"BLE001": "ruff:except", "S110": "ruff:except", "S112": "ruff:except", "E722": "ruff:except",
                      "T201": "ruff:print", "T203": "ruff:print", "SLF001": "ruff:private",
                      "S608": "ruff:injection", "S602": "ruff:injection", "G004": "ruff:log_format"}


def ruff_rule_lines(output: str) -> list[str]:
    """Name the project rule behind each ruff code in a lint report (SPEC-010 R2).

    Args:
        output: ruff output.

    Returns:
        One line per rule found, e.g. `📏 RULE-CODE-032（BLE001）：<fix>`; empty when none applies.
    """
    found: dict[str, list[str]] = {}
    for code, check in RUFF_CODE_TO_CHECK.items():
        if re.search(rf"\b{code}\b", output):
            found.setdefault(check, []).append(code)
    return [f"📏 {CHECKS[check][0]}（{'、'.join(codes)}）：{CHECKS[check][1]}" for check, codes in found.items()]


def check_for_message(msg: str) -> str:
    """Find the check name a review_guard message belongs to.

    Args:
        msg: Finding message such as `[Docs] 檔案開頭缺少...`.

    Returns:
        Check name, or `""` when the prefix is unknown.
    """
    return next((check for prefix, check in PREFIX_TO_CHECK.items() if msg.startswith(prefix)), "")


def describe(check: str) -> tuple[str, str]:
    """Return the rule ID and fix hint of a check.

    Args:
        check: Check name from `CHECKS`.

    Returns:
        `(rule_id, fix)`; empty strings for unknown checks.
    """
    return CHECKS.get(check, ("", ""))


def hits_file(root: Path) -> Path | None:
    """Locate `DATA_DIR/logs/rule-hits.jsonl`.

    Args:
        root: Project root directory.

    Returns:
        Path of the hits log, or None when DATA_DIR is not configured.
    """
    base = data_dir(root)
    return base / "logs" / "rule-hits.jsonl" if base else None


def data_dir(root: Path) -> Path | None:
    """Resolve DATA_DIR for framework scripts (kept for callers; `fw_log.data_dir` is the one reader).

    Args:
        root: Project root directory.

    Returns:
        Absolute DATA_DIR, or None when it is not configured.
    """
    import fw_log  # noqa: E402  (same folder)

    return fw_log.data_dir(root)


def log_rule_hits(root: Path, rule_ids: list[str], source: str) -> int:
    """Append one line per blocked rule (rule ID, source, time only; never code or paths).

    Args:
        root: Project root directory.
        rule_ids: Rule IDs that were hit.
        source: Which tool blocked (e.g. `review_guard`, `pre-commit`).

    Returns:
        Number of lines written (0 when DATA_DIR is not configured).
    """
    target = hits_file(root)
    ids = [r for r in rule_ids if r]
    if target is None or not ids:
        return 0
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        with target.open("a", encoding="utf-8") as fh:
            for rule in ids:
                fh.write(json.dumps({"rule": rule, "source": source, "time": now}, ensure_ascii=False) + "\n")
    except OSError as exc:
        logger.warning("could not record rule hits: %s", exc)
        return 0
    return len(ids)


def main(argv: list[str]) -> int:
    """Record one rule hit from a shell hook: `python3 .agents/lib/rule_registry.py hit <check> [root]`.

    Args:
        argv: Command-line arguments (without the program name).

    Returns:
        Process exit code (always 0: logging never blocks a hook).
    """
    if len(argv) >= 2 and argv[0] == "hit":
        root = Path(argv[2]) if len(argv) > 2 else Path.cwd()
        rule, _fix = describe(argv[1])
        log_rule_hits(root, [rule], argv[1].split(":", 1)[0])
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
