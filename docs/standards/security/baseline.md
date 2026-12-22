# 資安底線 (Security Baseline)

> **何時讀**：處理秘密、帳密、個資、設定載入、例外處理、CI 或推送時（由 `code-review-guard` skill 載入）。所有專案規模一律適用；公開 repo 的規則依 `[project] visibility` 啟用，不依規模（SPEC-003 R2.8）。

## 規則

- **RULE-SEC-001**：推送前掃描要送出的每個 commit，含 API key、token、私鑰就擋下；輸出只列 commit、檔案、行號與遮蔽後的值。[檢查：pre-push:secrets]
- **RULE-SEC-002**：要送出的 commit 含電話或身分證字號一律擋下；含 email 時公開 repo 擋下、私人 repo 警告；示範資料用 `user@example.com`。[檢查：pre-push:pii]
- **RULE-SEC-003**：程式、測試、前端與預設值不得寫死帳號、密碼、PIN 或含金鑰的網址；必要設定缺少時用 `require_setting()` 明確報錯，不給預設帳密。[檢查：review_guard:credentials]
- **RULE-SEC-004**：`.gitignore` 排除 `.env` 與憑證檔；`.env` 權限 600、`~/.config/<專案>/` 權限 700，程式啟動時再收緊一次。[檢查：security:files]
- **RULE-SEC-005**：Python 專案的 `tests/__init__.py` 保留測試隔離守衛：暫存 DATA_DIR 與憑證資料夾、不讀真正的 `.env`、擋下非本機連線。[檢查：security:test_guard]
- **RULE-SEC-006**：只有 config 層讀 `.env`；`load_config()` 只在 config 與 entrypoints 呼叫，其他層以參數接收 `AppConfig`；DATA_DIR 子路徑寫成 `AppConfig` 的屬性。[檢查：review_guard:config]
- **RULE-SEC-007**：每個 `except` 都要記 log 或重新 raise；禁止只有 `pass` 的 except。[檢查：review_guard:except]
- **RULE-SEC-008**：log（含 HTTP 存取 log）遮蔽網址中的 token／key 與 `Bearer` 值；新專案的 `logging_setup.RedactFilter` 已處理，不要移除。[人工]
- **RULE-SEC-009**：CI 的權限只有 `contents: read`、GitHub Actions 以 commit SHA 鎖版、執行 `pip-audit`／`pnpm audit` 與授權檢查（`[security] license_deny`，預設禁用 AGPL）。[檢查：security:ci]
- **RULE-SEC-010**：公開 repo 要有 `SECURITY.md`，且 `[project] visibility` 必須與 GitHub 上的可見度一致（`agentctl doctor` 比對）。[檢查：security:public]

---

## 1. 推送前掃描怎麼運作

1. `git push` 先經過 `.agents/hooks/pre-push`：沒有使用者同意（`ALLOW_PUSH=1`）就擋下（RULE-CORE-010）。
2. 同意後執行 `.agents/bin/push_scan.py`，逐一掃描「遠端還沒有的 commit」。某個 commit 加入金鑰、下一個又刪掉，仍會被擋下（金鑰還在歷史裡）。
3. 掃描引擎：
   - **gitleaks**（`brew bundle --file Brewfile` 安裝）：內建規則加 `.agents/lib/gitleaks-base.toml`（email、台灣手機、身分證）；專案自訂規則寫在根目錄 `.gitleaks.toml`（以 `[extend] path` 繼承基本規則）。
   - **沒裝 gitleaks**：改用 `.agents/lib/secret_rules.py` 的內建規則，一樣會擋，並提示安裝。
4. 誤判處理：gitleaks 的發現登記指紋到 `.gitleaksignore`（不登記原文）；或在該行加 `gitleaks:allow`（兩種引擎都認得）。
5. 手動掃描：`python3 .agents/bin/push_scan.py --range origin/main..HEAD`。

## 2. 被擋下時怎麼修

- 真的秘密：**先撤銷那把金鑰**，再改寫還沒推送的歷史（`git rebase -i` 或 `git commit --amend`）把它移除。只刪掉最新版本不夠，舊 commit 仍會被推送。
- 個資：換成假資料（`user@example.com`、`09xx-xxx-xxx`）。

## 3. 檢查在哪裡跑

| 檢查 | 何時執行 |
|---|---|
| `review_guard`（帳密、設定載入、except） | pre-commit、`agentctl check` |
| `security_check.py`（.gitignore、權限、測試守衛、CI、公開 repo） | `agentctl check`（security 關卡）、`agentctl doctor`（另比對 GitHub 可見度，`--fix` 可自動修） |
| `push_scan.py`（秘密、個資） | pre-push（使用者同意推送後） |
