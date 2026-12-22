# 規範索引 (Standards Index)

> 這是 `docs/standards/` 的唯一索引：每份規範一列，寫「類別、何時讀、由誰載入」。Agent 不需要一次讀完所有規範：常駐規則在 `AGENTS.md`，其餘由 skill 的觸發條件或 `[context.paths]` 在需要時載入。讀單一規則：`agentctl docs show RULE-…`。

## 規則

- **RULE-DOCS-001**：每條規則寫成一行斷言 `- **RULE-<領域>-<NNN>**：必須／禁止／當…就…。[檢查：<名稱>]`（或結尾標 `[人工]`）；理由只留一句，細節用 ADR／ISSUE 編號連結。[檢查：docs_lint]
- **RULE-DOCS-002**：同一條規則的完整內容只寫在一個檔案，其他文件（含 skill）只引用編號；新增規範檔要在本索引加一列。[檢查：docs_lint]
- **RULE-DOCS-003**：能用工具檢查的規則交給工具（`.agents/lib/rule_registry.py` 登記檢查名稱），規範檔只留一行；`[人工]` 規則不因為沒有命中紀錄就刪除或縮減（`rules.lock.json` 記錄）。[檢查：docs_lint]
- **RULE-DOCS-004**：規則衝突時的優先順序寫在 `AGENTS.md` 開頭；skill 不得訂出和上層相反的規則，需要例外時寫進 `PROJECT_RULES.md` 並附依據。[人工]
- **RULE-DOCS-010**：ADR、ISSUE、SPEC 互相引用時兩邊都要有連結，每份紀錄都列在索引、編號不重複、狀態和索引一致；標「已根治」的 ISSUE，防回歸寫的測試必須真的存在；ADR 的「相關程式」必須指向存在的檔案；`agentctl docs check` 有「必須修」時 `closeout` 不執行。`module` 級只檢查三者之間的連結，`system` 級另檢查 ROADMAP、計畫與架構文件。[檢查：docs_check:links]

## 索引

類別：`常駐`（每次對話都要知道）、`依任務`（做某類工作時由 skill 載入）、`依路徑`（動到某些資料夾時載入，設定在 `[context.paths]`）、`工具檢查`（由工具強制，文件只供查閱）。

| 規範 | 類別 | 何時讀 | 由誰載入 |
|---|---|---|---|
| [`PROJECT_RULES.md`](PROJECT_RULES.md) | 常駐 | 每次開工；本專案特有規則與例外 | `AGENTS.md` |
| [`coding/comments.md`](coding/comments.md) | 依任務 | 寫、改、重構程式碼；加註解與 log | `code-review-guard` |
| [`coding/principles.md`](coding/principles.md) | 依任務 | 設計模組、重構、拆函式 | `code-review-guard` |
| [`coding/code_review_zero_tolerance.md`](coding/code_review_zero_tolerance.md) | 依任務 | 檢查回報問題、需要重構 | `code-review-guard` |
| [`security/baseline.md`](security/baseline.md) | 依任務 | 處理秘密、帳密、個資、設定載入、例外、CI、推送 | `code-review-guard` |
| [`coding/data_guard.md`](coding/data_guard.md) | 依任務 | 修改或寫入資料、文件正文、設定檔 | `tdd-bugfix` |
| [`architecture/layers.md`](architecture/layers.md) | 依任務 | 新增模組、調整分層、串接外部 API、改儲存層 | `code-review-guard` |
| [`architecture/workflow_parity.md`](architecture/workflow_parity.md) | 依任務 | 討論架構流程、設定 graphify | `multi-role-plan` |
| [`web/fastapi_mcp.md`](web/fastapi_mcp.md) | 依任務 | 做網頁、API、MCP、資料庫 | `api-adapter-scaffold` |
| [`LOCAL_AI_ENVIRONMENT.md`](LOCAL_AI_ENVIRONMENT.md) | 依任務 | 要網頁或接 Open WebUI／Ollama／其他 Agent | `api-adapter-scaffold` |
| [`web/taste_design.md`](web/taste_design.md) | 依任務 | 設計或修改網頁介面 | `frontend-design` |
| [`web/modern_web_guidance.md`](web/modern_web_guidance.md) | 依任務 | 撰寫 HTML／CSS／JS | `frontend-design` |
| [`security/owasp_top10.md`](security/owasp_top10.md) | 依任務 | 設計對外介面、填 OWASP 對照 | `code-review-guard` |
| [`security/day_one.md`](security/day_one.md) | 依任務 | 建立新專案、準備公開 repo | `code-review-guard` |
| [`security/prompt_injection.md`](security/prompt_injection.md) | 依任務 | AI 讀外部內容或顯示 AI 產出 | `code-review-guard` |
| [`coding/patterns.md`](coding/patterns.md) | 依任務 | 設計模組、加背景工作、拆大檔 | `code-review-guard` |
| [`coding/observability.md`](coding/observability.md) | 依任務 | 長工作、外部呼叫、重試迴圈、log | `code-review-guard` |
| [`architecture/twelve_factor.md`](architecture/twelve_factor.md) | 依任務 | 部署、設定、日誌、填 Twelve-Factor 對照 | `multi-role-plan` |
| [`architecture/access_modes.md`](architecture/access_modes.md) | 依任務 | 給其他裝置或其他人用 | `api-adapter-scaffold` |
| [`coding/crud.md`](coding/crud.md) | 依任務 | 新增或修改一種資料的 CRUD | `api-adapter-scaffold` |
| [`coding/external_services.md`](coding/external_services.md) | 依任務 | 串接外部 API、非官方套件 | `api-adapter-scaffold` |
| [`coding/browser_automation.md`](coding/browser_automation.md) | 依任務 | 瀏覽器自動化、需要登入的網站 | `api-adapter-scaffold` |
| [`testing/optional_tests.md`](testing/optional_tests.md) | 依任務 | 負載、資安掃描、無障礙、視覺回歸 | `tdd-bugfix` |
| [`testing/sdd_bdd_tdd.md`](testing/sdd_bdd_tdd.md) | 依任務 | 新功能、修 bug、寫規格 | `tdd-bugfix` |
| [`testing/virtual_testing.md`](testing/virtual_testing.md) | 依任務 | 寫測試、設計測試資料 | `tdd-bugfix` |
| [`testing/empirical_evidence.md`](testing/empirical_evidence.md) | 依任務 | 回報完成、交叉查證、commit 前 | `tdd-bugfix` |
| [`env/data_dir_layout.md`](env/data_dir_layout.md) | 依任務 | 規劃資料路徑與產出目錄 | `tdd-bugfix` |
| [`ENVIRONMENT_AND_DEPENDENCIES.md`](ENVIRONMENT_AND_DEPENDENCIES.md) | 依任務 | 安裝或升級套件、執行工具、設定本機服務 | `tdd-bugfix` |
| [`env/install_and_update.md`](env/install_and_update.md) | 依任務 | 設計安裝、更新、資料遷移 | `session-closeout` |
| [`env/icloud_rules.md`](env/icloud_rules.md) | 依任務 | 使用者要求同步到 iCloud | `session-closeout` |
| [`GIT_AND_VERSIONING.md`](GIT_AND_VERSIONING.md) | 依任務 | commit、發版、推送、收工 | `session-closeout` |
| [`MULTI_AGENT_COLLABORATION.md`](MULTI_AGENT_COLLABORATION.md) | 依任務 | 開工、交接、收工、省 token 的工作方式 | `session-closeout` |
