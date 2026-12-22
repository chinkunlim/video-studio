# 實證檢驗鐵律與提交前完成定義 (Empirical Verification & Definition of Done)

> **何時讀**：準備回報完成、交叉查證或 commit 前（由 `tdd-bugfix` skill 載入）。

## 規則

- **RULE-TEST-010**：宣稱完成或修好時，附上三種實證之一：前後比對（Diff、字元數、雜湊）、實際執行輸出（含結束碼）、或實際畫面截圖（核心規則 RULE-CORE-002 的細節）。[人工]
- **RULE-TEST-011**：回報驗證結果時分成「已證實（附實證）／推測（不可宣稱已修好）／錯誤（附現象）」三類；接手查證者要獨立驗證，不只複述前一位的說法。[人工]
- **RULE-TEST-012**：`agentctl commit` 前確認：code-review-guard 通過、離線測試全過、失敗時有降級或補償且不洩漏堆疊、已貼出實證、ADR／ISSUE／任務卡已更新。[人工]

---

## 1. 實證檢驗鐵律 (Empirical Verification Iron Law)

**核心鐵律：嚴禁口頭斷言！Agent 絕不可在未出示客觀執行證據前宣稱「已完成」或「已修復」**。

所有任務的交付，必須出示以下三種實證之一或組合：

1. **客觀比對快照 (Snapshot Diff)**：
   - 針對資料轉換、排版輸出或檔案產出，出示變更前 vs. 變更後之清晰 Diff。
   - 包含字元數、行數或雜湊比對結果。
2. **真實運行日誌片斷 (Execution Log Evidence)**：
   - 貼出實際執行指令的輸出日誌，包含真實耗時、退出碼（Exit code 0）與成功關鍵指標。
3. **走測截圖或 Pilot 驗證 (Pilot Result)**：
   - 針對網頁前端或產出檔案，出示實際渲染產物、端對端流程截圖或抽樣截圖結果。
4. **三分類誠實回報格式（交叉審查規範）**：
   - 回報驗證結果與接力查證時，明確區分「**已證實 (Verified)**（附實證輸出）」、「**推測 (Inferred)**（未實測者不可宣稱已修復）」與「**錯誤 (Failed)**（附完整現象）」，配合 `.agents/tasks/TASK-NNN-checklist.md` 追蹤跨會話實機驗收。

---

## 2. 提交前完成定義 (Definition of Done, DoD)

每次修改完成並執行 `python3 scripts/agentctl.py commit` 前，必須逐項確認：

- [ ] **Coding 原則檢核**：執行 `code-review-guard`，確保無缺漏註解、無跨層依賴、無硬編碼金鑰、函式指標合格。
- [ ] **離線測試 100% 通過**：執行 `[commands] test`，確保測試套件無報錯。
- [ ] **錯誤處理與防禦**：外部失敗具備適當降級或狀態回滾，且不洩漏 Stack Trace。
- [ ] **出示實證記錄**：已貼出測試或指令的實際執行結果證據。
- [ ] **同步知識庫**：重大架構調整已建 ADR，已知問題與踩坑已建 Known Issue，任務狀態已更新。
