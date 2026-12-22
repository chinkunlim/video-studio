# 系統分層架構與工程守則 (Architecture Layers & Guardrails)

> **何時讀**：新增模組、調整 import、規劃系統邊界、修改 `[architecture] layers`、串接外部 API 或修改儲存層時（由 `code-review-guard` skill 載入）。單向分層本身是核心規則 `RULE-CORE-007`。

## 規則

- **RULE-ARCH-001**：`entrypoints` 建立 adapter 再交給 service；service 只透過參數拿到 adapter 或函式，不自己連網、讀檔或讀環境變數，讓正式環境與離線測試跑同一份流程。[人工]
- **RULE-ARCH-002**：`adapters` 把第三方原始格式轉成內部 DTO，並把 HTTP 429／5xx 等底層錯誤轉成領域錯誤，不讓第三方格式滲進核心層（防腐層）。[人工]
- **RULE-ARCH-003**：遵守 `.agents/project.toml` 的 `[project_rules]`（成對呼叫 `paired_calls`、禁用模組 `forbidden_imports`）。[檢查：review_guard:project_rule]
- **RULE-ARCH-004**：接收 Webhook、訊息佇列或重試請求的入口要有冪等去重，防止副作用重複執行。[人工]
- **RULE-ARCH-005**：寫入儲存層前限制單筆大小；新增欄位或遷移結構保持向下相容，資料模型記在 `docs/architecture/ARCHITECTURE.md`，資料庫結構以遷移檔為準。[人工]
- **RULE-ARCH-006**：重要取捨寫 ADR、踩坑寫 ISSUE，並在程式碼註解（`Refs: ADR-NNN`）、測試與 commit 訊息互相引用。[人工]
- **RULE-ARCH-007**：CLI、HTTP、MCP 共用的設定讀取、session factory 與路徑安全解析集中在 `entrypoints/wiring.py`，不在各入口重複組裝。[人工]
- **RULE-ARCH-008**：`services` 需要多種 repository 或外部用戶端時，在 `domain/protocols.py` 用 `typing.Protocol` 定義契約，`services` 不 import `adapters`。[人工]
- **RULE-ARCH-009**：`app.py`／`mcp_server.py` 接近 400–500 行時，主檔只留組裝根與 `lifespan`，端點依領域拆到 `entrypoints/http/<domain>.py` 與 `entrypoints/mcp_<domain>.py`。[人工]
- **RULE-ARCH-010**：檔案增刪或規則調整後執行 `agentctl tree` 與 `agentctl sync`，讓目錄樹與入口檔同步。[人工]

## 預設分層（`[architecture] layers`，由上而下）

```mermaid
flowchart TD
    Entry["entrypoints<br/>(CLI、HTTP 路由、MCP 伺服器、排程：驗證輸入、組裝依賴)"]
    Adapters["adapters<br/>(外部 API、資料庫 ORM、檔案 I/O、硬體：轉成內部 DTO)"]
    Services["services<br/>(核心業務流程與邏輯，可測純邏輯為主)"]
    Domain["domain<br/>(資料模型、型別定義、領域錯誤，零 I/O)"]
    Config["config<br/>(唯一讀取 .env 與環境變數之處、Logging 初始化)"]

    Entry --> Adapters --> Services --> Domain --> Config
```

- 上層可以引用下層，下層不可引用上層；`agentctl check` 與 `agentctl graph` 依 `layers` 順序檢查。
- 自訂分層範例（可改名稱、`source_roots` 與 `workspaces`）：
  - DDD／Clean Architecture：`layers = ["presentation", "application", "infrastructure", "domain"]`
  - Web MVC：`layers = ["routes", "controllers", "services", "repositories", "models", "utils"]`
  - 同一層多個資料夾：`layers = ["entrypoints", ["adapters", "store"], "services", "domain", "config"]`
- 外部依賴失敗時的降級與補償見 `coding/principles.md` 的 RULE-CODE-029、RULE-CODE-030。
