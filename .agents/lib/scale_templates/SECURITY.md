# Security Policy — {name}

## 回報安全問題

請**不要**開公開的 issue。請用 GitHub 的私下回報：repo 頁面 → **Security** → **Report a vulnerability**。
回報內容請附：受影響的版本、重現步驟、可能的影響。收到後會先確認，再告知修正時程。

## 支援的版本

只有最新版本會收到安全修正。

## 本專案的資安底線

- 秘密（API key、token、密碼）只放 `.env`（權限 600）與 `~/.config/{name}/`（權限 700），不進 git。
- 每次 commit 前掃描暫存的變更、每次推送前掃描要送出的所有 commit，兩者用同一套 `gitleaks` 規則，含秘密或個資就擋下。
- 本機服務只綁 `127.0.0.1`。
- CI 會做依賴漏洞稽核與授權檢查，GitHub Actions 以 commit SHA 鎖版，權限只有 `contents: read`。

## 公開 repo

`.agents/project.toml` 的 `[project] visibility = "public"` 時：推送前也會擋下 email，
且必須保留本檔。`agentctl doctor` 會比對 GitHub 上的實際可見度。
