# Twelve-Factor 對照規範 (The Twelve-Factor App)

> **何時讀**：設計部署、設定、背景工作、日誌或管理指令；填 `ARCHITECTURE.md` 的 Twelve-Factor 對照（由 `multi-role-plan` skill 載入）。來源：回饋 E9。

Twelve-Factor（12factor.net）是寫網路服務的十二條原則。本機工具不一定每條都適用，但逐條判斷能確保最重要的幾條不漏。`system` 級專案在 `ARCHITECTURE.md` 的「Twelve-Factor 對照」每條寫「照做／調整／不適用」與理由；範本預設已照做的不必再寫理由。

## 規則

- **RULE-ARCH-020**：`system` 級專案的 `ARCHITECTURE.md` 有 Twelve-Factor 對照表，十二條都有結論；「調整」與「不適用」要寫理由。[檢查：scan:owasp_twelve_factor]
- **RULE-ARCH-021**：III 設定是最重要的一條：會隨環境改變的設定（網址、金鑰、路徑）只放 `.env`，程式裡沒有寫死的值；判斷方法是「repo 現在公開，會不會洩漏任何憑證」。[人工]
- **RULE-ARCH-022**：XII 管理工作：資料遷移、修資料、維護都是用同一份程式碼與設定執行的一次性指令，先預覽再執行，不手動改資料庫或資料檔。[人工]

## 十二條與範本預設

| 條目 | 規則 | 檢查清單 | 範本預設 |
|---|---|---|---|
| I 程式碼庫 | 一個 app 一個 repo，部署多次 | 只有一個 repo；不同環境同一份程式、不同設定 | 照做 |
| II 依賴 | 明確宣告並隔離 | `pyproject.toml`／`package.json` 加 lock 檔；只用 uv／pnpm（RULE-CORE-008）；外部工具在 `doctor` 檢查 | 照做 |
| III 設定 | 設定放環境變數 | `.env` 只由 config 層讀；`.env.example` 列出所有鍵、不放真值 | 照做 |
| IV 外部服務 | 資料庫、API 當成可替換的附加資源 | 位址都在設定；外部服務經 adapter，可換成假物件 | 照做 |
| V 建置、發布、執行 | 三階段分開 | 每個發布有版本標籤與 CHANGELOG；`update.sh` 只更新到標籤 | 調整（沒有建置步驟） |
| VI 程序 | 程序無狀態，狀態放外部 | 狀態不只放在記憶體；多個程序寫同一檔案要加鎖 | 調整（狀態在資料庫與 DATA_DIR） |
| VII 綁定埠 | 程式自己開埠 | uvicorn 由程式啟動；埠號在設定；只綁 127.0.0.1 | 照做 |
| VIII 並行 | 靠增加程序擴充 | 網頁與背景工作分開；背景工作用佇列 | 視專案（單人工具多為不適用） |
| IX 可隨時丟棄 | 快速啟動、優雅結束、當掉不留壞狀態 | 啟動時救回卡住的工作；原子寫入；外部程序有逾時 | 照做 |
| X 開發與正式一致 | 環境盡量相同 | 測試與正式同一種資料庫；驗收伺服器用真程式加假資料；CI 是乾淨環境 | 照做 |
| XI 日誌 | 日誌是事件流 | 每個模組有 logger、run id 串接、不記秘密 | 調整（本機寫到 `DATA_DIR/logs/`） |
| XII 管理工作 | 一次性指令 | `agentctl`、`data_cli`、`alembic` 都是指令，先預覽 | 照做 |
