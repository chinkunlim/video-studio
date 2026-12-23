# Web API、FastAPI、MCP 與資料庫規範 (Web API, FastAPI, MCP & Database)

> **何時讀**：開發網頁、HTTP 路由、FastAPI 服務、MCP 工具或資料庫時（由 `api-adapter-scaffold` skill 載入）。動手前先依 [`LOCAL_AI_ENVIRONMENT.md`](../LOCAL_AI_ENVIRONMENT.md) §2 確認需求；「網頁要能給 AI 工具用」是核心規則 `RULE-CORE-013`。

## 規則：FastAPI

- **RULE-WEB-001**：新專案的 HTTP 伺服器一律用 FastAPI（`--with api`）；`[project_rules] forbidden_imports` 預設禁止 `flask`，只有維護模式的舊專案可保留。[檢查：review_guard:project_rule]
- **RULE-WEB-002**：路由放 `src/<pkg>/entrypoints/http/`，由 `create_app(config, ...)` 工廠組合 `APIRouter`；禁止在模組頂層建立 `app = FastAPI()`。[檢查：review_guard:webapp]
- **RULE-WEB-003**：請求先由 pydantic 模型（`entrypoints/schemas.py`）驗證，轉成 domain 物件才交給 services；services 不碰 request／response。[檢查：review_guard:web_in_services]
- **RULE-WEB-004**：路由只做「驗證 → 呼叫 service → 轉成輸出」；超過 5 條路由時依領域拆成 `entrypoints/http/<domain>.py`。[人工]
- **RULE-WEB-005**：設定與資料庫 session factory 經 `create_app(...)` 參數或 `Depends` 注入；測試用 `TestClient(create_app(test_config, ...))`，不啟動真的伺服器。[人工]
- **RULE-WEB-006**：services 丟 `domain/errors.py` 的錯誤類型（`InvalidInput`、`NotFound`、`Conflict`…），HTTP 層統一轉成狀態碼與 `{"detail", "code", "hint"}`；500 只回一般訊息，不把例外訊息或堆疊回給使用者或 AI 模型。[人工]
- **RULE-WEB-007**：`HTTP_HOST` 預設 `127.0.0.1`；啟動前用 `port_is_free` 檢查埠號（`SO_REUSEADDR`，被占用時用 `lsof` 顯示程式並指向 `PORTS.md`）；掛 `HostValidationMiddleware` 與依設定載入的 `CORSMiddleware`。[檢查：scan:iron_laws]
- **RULE-WEB-008**：Host 只接受 127.0.0.1／localhost（加上 `HTTP_ALLOWED_HOSTS`）；修改資料的請求只接受本專案與 `HTTP_ALLOWED_ORIGINS`（預設 Open WebUI `http://127.0.0.1:8080`）。[人工]
- **RULE-WEB-009**：靜態檔放 `src/<pkg>/entrypoints/static/`，用 `NoCacheStaticFiles`（`Cache-Control: no-cache`）避免瀏覽器用到舊的 JS／CSS。[檢查：review_guard:static_cache]
- **RULE-WEB-010**：下載與檔案輸出路由一律用 `safe_resolve_under(root, rel)`（`Path.resolve()` + `is_relative_to()`）阻擋 `../` 路徑穿越。[檢查：review_guard:path_traversal]
- **RULE-WEB-011**：有資料庫的 Web App 用 Request-Scoped Session（`ContextVar` 中介層或 `Depends`），請求結束就歸還連線；背景工作、CLI 與 MCP stdio 用各自的 `session_scope(factory)`。[人工]

## 規則：三個入口與 MCP

- **RULE-WEB-020**：功能只寫在 `services`，由 HTTP 路由、MCP 工具（`entrypoints/mcp_server.py`）、網頁三個入口呼叫；新增功能時三個入口一起接。[人工]
- **RULE-WEB-021**：OpenAPI 三重記錄：路由函式名稱即 operationId、docstring 寫用途與參數、每個路由宣告 `response_model` 與 `tags`、欄位有 `Field(description=...)`；網頁導覽列放 `/docs` 連結；`README.md` 與 `ARCHITECTURE.md` 登記 `/docs`。[人工]
- **RULE-WEB-022**：MCP 同時提供 Streamable HTTP（`app.mount("/mcp", ...)`）與 stdio（`uv run <name>-mcp`）；`.mcp.json`（Claude Code）與 `.agents/mcp_config.json`（Antigravity）讓工具打開專案就找得到。[人工]
- **RULE-WEB-023**：唯讀 MCP 工具可直接呼叫；寫入、刪除、提交、部署的工具要有 `confirm: bool = False`，沒有確認就拒絕並說明會做什麼。[檢查：review_guard:mcp_confirm]
- **RULE-WEB-024**：stdio 模式的 MCP 禁止 `print` 到 stdout（那是 JSON-RPC 通道），log 一律走 logger（stderr 與 `DATA_DIR/logs/`）。[檢查：review_guard:mcp_stdout]

## 規則：資料庫（SQLAlchemy 2.0 + Alembic + SQLite）

- **RULE-WEB-030**：ORM 模型、engine／session、repository 放 `src/<pkg>/adapters/db/`；其他層只拿到 domain 物件，不 import ORM 模型。[檢查：review_guard:orm_import]
- **RULE-WEB-031**：`DATABASE_URL` 只在 config 層讀取（留空 = `<DATA_DIR>/db/app.db`）；換 PostgreSQL 只改 `.env`。[人工]
- **RULE-WEB-032**：交易一律用 `session_scope()`（成功 commit、錯誤 rollback）；交易中不呼叫外部 API、不做長時間運算；HTTP 路由用框架的 `request_session()` 時由請求中介層收尾，可在路由結尾 commit。[檢查：review_guard:transaction]
- **RULE-WEB-033**：改 `models.py` 後執行 `uv run alembic revision --autogenerate -m "..."` 並補上說明；`[commands] dbcheck`（`alembic upgrade head && alembic check`）在模型與遷移不一致時失敗。[人工]
- **RULE-WEB-034**：不手動改資料庫結構，也不修改已 commit 的遷移檔；要改就新增 revision。[檢查：review_guard:migration]
- **RULE-WEB-035**：資料庫測試用記憶體資料庫（`create_db_engine("sqlite://")` + `Base.metadata.create_all`），不讀寫 `DATA_DIR` 的真實資料庫。[人工]
- **RULE-WEB-036**：SQLite 連線一律開 WAL、`busy_timeout`、外鍵；時間欄位用 `UTCDateTime`（只收帶時區的值）；網頁與工具送出會改資料的請求時帶 `Idempotency-Key`。[人工]
- **RULE-WEB-037**：備份用 `data_cli backup`（SQLite 線上備份 API，並立刻做還原演練）；還原用 `data_cli restore`（先演練再用備份 API 寫回）；備份與異地副本不可放 iCloud 等雲端同步資料夾，異地副本一律加密。[人工]
- **RULE-WEB-038**：背景工作只經過單一排程器（`entrypoints/scheduler.py`）：planner 只排工作、handler 才執行；失敗依冷卻時間重試並有次數上限；啟動時把卡住的工作放回佇列；過期資料依 `RETENTION_DAYS` 清除。[人工]
- **RULE-WEB-039**：測試用的假物件放 `tests/fakes.py`，每個都有契約測試（同一組步驟比對假物件與真實 adapter 的結果）。[人工]

## 規則：API 平台與網頁（SPEC-003 階段 5）

- **RULE-WEB-040**：HTTP、MCP、網頁三個入口從 `entrypoints/composition.py` 拿同一個 `Container`；新增資源先執行 `python3 scripts/agentctl.py resource new <名稱>`（一次產生服務、路由、MCP 工具、網頁呼叫與測試），Agent 只寫 `services/` 的業務規則。[人工]
- **RULE-WEB-041**：會改資料的 MCP 工具沒有 `confirm=true` 時回 `needs_confirm` 與預覽，確認後回 `done`（`entrypoints/mcp_confirm.py`）；給 Open WebUI 用 `/openapi.tools.json`（只列標 `tools` 的操作）。[人工]
- **RULE-WEB-042**：其他裝置（手機、平板）連線依 `ACCESS_MODE`（`open`／`token`／`login`），`token` 與 `login` 必須設定 `ACCESS_TOKEN`；請求大小上限 `MAX_REQUEST_BYTES`；沒有 Host 的請求回 400；相機、麥克風、定位等周邊預設由 `Permissions-Policy` 關閉。[人工]
- **RULE-WEB-043**：網頁在嚴格 CSP（`script-src 'self'`、`style-src 'self'`）下運作：不寫 inline `<script>`、`style=`、`on*=`，動作用 `data-on-*`；不用 `alert`／`confirm`／`prompt`；不可信內容用 `safe.js`；路徑欄位用 `pickers.js` 選，不讓使用者打字。[檢查：tests:web_rules]
- **RULE-WEB-044**：有 API 與網頁的專案，CI 的 `e2e` job 用瀏覽器載入頁面，CSP 違規與主控台錯誤都必須是 0；改版面前後用 `ui_snapshots` 拍 3 種寬度 × 淺深色比較。[檢查：ci:e2e]

## 入口拆分

`app.py`／`mcp_server.py` 接近 400–500 行時，主檔只留組裝根與 `lifespan`，見 `architecture/layers.md` 的 RULE-ARCH-009。
