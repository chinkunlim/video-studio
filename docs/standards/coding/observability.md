# 可觀察性：log、心跳、進度、卡住與迴圈偵測 (Observability)

> **何時讀**：寫會跑很久的工作、背景工作、外部呼叫、重試迴圈，或設計 log 與狀態畫面時（由 `code-review-guard` skill 載入）。來源：回饋 C17、C16，依據 OWASP Logging Cheat Sheet 與 Logging Vocabulary。

使用者要能分辨程式是「在處理」、「在等待」、「卡住了」、「在無窮迴圈」還是「失敗了」，不用自己開 log 檔猜。

## 規則

- **RULE-CODE-070**：每個長工作記錄 `phase`（步驟）、`progress`（n／total）、`message`（給人看的一句話）、`heartbeat_at` 與 `expected_seconds`，每 5～15 秒更新一次；**等外部服務時也要更新**（等待本身就是進度）。[人工]
- **RULE-CODE-071**：每個外部呼叫（HTTP、子程序、瀏覽器、檔案鎖）都有逾時；每個重試或輪詢迴圈都有次數上限、總時間上限與退避；同一輸入連續得到同一錯誤 N 次就停止並標 failed。[檢查：review_guard:timeout]
- **RULE-CODE-072**：看門狗由單一排程器執行：超過 `max(3 × 更新間隔, 2 × expected_seconds)` 沒有心跳標 `stalled`；心跳在跳但進度與階段長時間不動、且相同訊息或錯誤一再重複時標 `looping`；判斷結果與理由記 WARNING。[人工]
- **RULE-CODE-073**：log 每行帶時間（UTC）、等級、`run_id`、模組與函式；同時能串起 `request_id`、`job_id` 與業務 id；每個階段的開始與結束記 INFO（含經過時間與筆數），長等待每 30 秒記一行 `still waiting for <對象> (elapsed 90s, timeout 600s)`，重試記 `attempt=3/9`。[人工]
- **RULE-CODE-074**：安全事件用固定名稱記錄（OWASP Logging Vocabulary：`authn_login_fail`、`authz_fail`、`input_validation_fail`、`excess_rate_limit_exceeded`、`sys_startup`…）；資料新增、修改、刪除、匯入匯出、還原、`confirm` 的 MCP 動作另外寫進只附加的稽核紀錄。[人工]
- **RULE-CODE-075**：log 不記密碼、token、session、cookie、API key、連線字串（需要比對時記雜湊前 8 碼）與完整個資；遮蔽由中央過濾器統一處理（範本的 `RedactFilter`）；外部來的字串轉義換行與控制字元，避免假造 log 行（log injection）。[人工]
- **RULE-CODE-076**：例外一律記類型與完整 traceback（`str(exc)` 為空時記 `repr(exc)`）；給使用者看的錯誤附錯誤代碼與 run id，能直接找到那筆 log；log 自己寫入失敗時退回 stderr 並提示，不能默默停止記錄。[人工]

## 在哪裡看（建議做法）

- 網頁：「執行狀態」區塊顯示目前工作的階段、進度、經過時間、最後心跳幾秒前；有 API 時用 Server-Sent Events（`connect-src 'self'` 允許）即時更新，連不上時每 2～5 秒輪詢。
- HTTP／MCP：唯讀的 `activity` 與 `logs` 查詢（MCP 用 `since` 游標回傳新內容）；只在本機或已登入時可看。
- CLI：長工作在終端機顯示目前階段與進度；`logs -f` 持續輸出。
- Agent 跑可能超過 2 分鐘的指令時，先說預估時間、放背景執行並回報看到的 log。
