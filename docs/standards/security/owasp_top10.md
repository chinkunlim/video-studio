# OWASP Top 10:2025 對照規範 (OWASP Top 10)

> **何時讀**：設計或審查有對外介面（HTTP、MCP、網頁、匯入檔）的功能；寫多角色計畫的資安角色；填 `ARCHITECTURE.md` 的 OWASP 對照（由 `code-review-guard` skill 載入）。來源：回饋 E8。

OWASP Top 10 是十個「風險類別」，不是十條規則；每類底下有很多具體弱點。`system` 級專案在 `docs/architecture/ARCHITECTURE.md` 的「OWASP Top 10 對照」逐類寫：本專案的做法、相關 ISSUE、還沒做的缺口（`agentctl scan` 檢查有沒有填）。

## 規則

- **RULE-SEC-020**：A01 存取控制：預設拒絕；每個讀寫檔案的地方用 `safe_resolve_under`；識別碼不含路徑符號；伺服器替使用者抓外部網址時限制網域並檢查跳轉後的主機；多使用者時每個查詢都帶「目前使用者」條件。[人工]
- **RULE-SEC-021**：A02 安全設定：只綁 127.0.0.1、除錯關閉、嚴格 CSP 與安全標頭、500 不洩漏內部訊息、私人檔案 600／700、設定只來自 `.env` 並附不含真值的 `.env.example`。[人工]
- **RULE-SEC-022**：A03 供應鏈：依賴一律鎖定並用 `--locked`／`--frozen-lockfile` 安裝；CI 掃漏洞與授權；GitHub Actions 用 commit SHA 鎖版、權限唯讀；不執行來路不明的 `curl | sh`。[人工]
- **RULE-SEC-023**：A04 加密：本機以外一律 HTTPS；cookie 一律 `HttpOnly`、`SameSite`，https 時加 `Secure`；密碼用慢雜湊加鹽並以 `hmac.compare_digest` 比對；token 用 `secrets.token_urlsafe(32)`，資料庫只存雜湊；離開這台電腦的備份要加密。[人工]
- **RULE-SEC-024**：A05 注入：資料庫一律參數化或 ORM，識別字不得來自輸入；不用 `shell=True`；外部與 AI 內容顯示前跳脫，連結只允許 http(s)；嚴格 CSP 是第二道防線。[檢查：ruff:injection]
- **RULE-SEC-025**：A06 不安全的設計：規格寫「不做什麼」與威脅；會改資料的流程先預覽、要確認、只封存不刪除；請求大小、次數、檔案數、解壓縮總量都有上限；重要取捨寫 ADR 並記下考慮過的攻擊方式。[人工]
- **RULE-SEC-026**：A07 身分驗證：失敗次數限制（同一來源 10 分鐘 10 次後回 429）；憑證不放網址；每台裝置自己的 session，可撤銷、會過期；log 遮蔽 token（存取模式見 `architecture/access_modes.md`）。[人工]
- **RULE-SEC-027**：A08 完整性：寫檔用原子寫入加跨程序鎖；匯入檔先驗證再寫入；會花錢或額度的請求用冪等鍵；更新前備份，還原用備份 API；只從自己的發布標籤更新。[人工]
- **RULE-SEC-028**：A09 日誌與警示：安全事件（登入失敗、429、跨站請求被擋、路徑檢查失敗、裝置撤銷）一定記 log；重要失敗要主動通知人（頁面提示、CI 紅燈），不能只寫進檔案（細節見 `coding/observability.md`）。[人工]
- **RULE-SEC-029**：A10 例外處理：驗證、權限、路徑檢查出錯一律當成不通過（fail closed）；錯誤類型決定狀態碼；外部服務回傳的失敗狀態也要檢查；籠統的 `except Exception` 數量只減不增（`[quality.ceilings]`）。[人工]

## 驗證方式（每類至少一種）

| 類別 | 驗證 |
|---|---|
| A01 | 路徑穿越測試（`../`、`..` 當 id、前綴相同的資料夾）；未登入呼叫每個 API 應得 401 |
| A02 | 測試檢查回應標頭；e2e 監聽 CSP 違規；空 Host、未知 Host 回 400 |
| A03 | CI 的 `pip-audit`／`pnpm audit`／授權檢查；`security_check` 檢查 actions 鎖 SHA |
| A04 | 掃描禁止用 `random` 產生 token、禁止 `md5`／`sha1` 處理密碼；資料庫裡找不到 token 原文 |
| A05 | XSS 測試字串（含 `"`、`'`、`javascript:`）；`bandit` 掃 `shell=True` 與字串 SQL |
| A06 | 規格中資安角色的要求都有驗收場景與測試（`spec_trace`） |
| A07 | 錯 10 次回 429、撤銷後回登入、cookie 不含 token |
| A08 | 兩個程序同時寫的測試；竄改過的匯入檔被拒絕；同一冪等鍵重送不重做 |
| A09 | 事件有 log 且不含 token；CI 結果推送後自動查（`agentctl ci --wait`） |
| A10 | 送壞掉的 JSON、超大請求、外部服務回 failed 的測試；技術債上限 |
