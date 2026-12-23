# 開工第一天資安清單 (Security on Day One)

> **何時讀**：建立新專案、第一次接上外部服務或帳號、準備公開 repo 時（由 `code-review-guard` skill 載入）。來源：回饋 E11、E12。

資安防線最好在第一天就做好，事後補的往往已經外洩過。能自動做的，範本已經做了；其餘照清單逐項確認。

## 規則

- **RULE-SEC-030**：新專案建立後逐項確認下面的清單；標「範本已做」的項目若被關掉或改掉，要寫 ADR 說明理由。[人工]
- **RULE-SEC-031**：帳號密碼、token 不貼進 AI 對話（對話紀錄會被保存）；寫進 `.env` 後請 Agent 從 config 讀。[人工]
- **RULE-SEC-033**：專案自己的個資格式（例：學號、員工編號）寫成 `.gitleaks.toml` 的規則，推送前一起掃描；種子資料與測試資料一律用假名單與 `example.edu`、`example.com` 網域，不只搜尋「已知的真實名單」（會漏掉新加入的人）。[人工]
- **RULE-SEC-032**：要公開的 repo：範例只用 `example.com` 與中性名稱，不放真人、真課程、真帳號；開啟 GitHub 的漏洞警示、自動安全修補、私下回報漏洞與 main 分支保護（用 `gh api` 指令設定）。[人工]

## 清單

| # | 項目 | 範本已做 |
|---|---|---|
| 1 | 秘密只放 `.env`；commit 與推送前自動掃描（pre-commit、pre-push + gitleaks） | ✅ |
| 2 | `.env`、資料庫、憑證資料夾只有自己能讀（600／700） | ✅（`doctor --fix`） |
| 3 | 伺服器只聽 127.0.0.1，並檢查 Host | ✅（`--with api`） |
| 4 | 其他裝置連線要驗證；token 不放網址、不寫進 log | ✅（`ACCESS_MODE`、log 遮蔽） |
| 5 | AI 產出與外部內容當成不可信資料（`prompt_injection.md`） | 部分（CSP、`safe.js`、MCP `confirm`；code-review-guard 的 `[UntrustedHtml]`、`[UnsafeExec]`、`[PromptMix]`；助手的 RULE-CORE-017 與 deny 清單） |
| 6 | 路徑鎖在資料夾內；匯入的壓縮檔先檢查再解開 | 部分（`safe_resolve_under`） |
| 7 | 會改資料的動作要確認，並擋跨站請求 | ✅（MCP `confirm`、Origin 檢查） |
| 8 | 測試不碰真帳號、真網路、真資料 | ✅（測試隔離守衛） |
| 9 | 定期掃套件漏洞與授權 | ✅（CI） |
| 10 | 公開前檢查個資；公開 repo 附 `SECURITY.md` | ✅（推送掃描、`SECURITY.md`） |

## 加入專案自己的個資規則（例：學號）

在專案根目錄的 `.gitleaks.toml`（繼承框架規則，`agentctl update` 不會覆蓋）加：

```toml
[[rules]]
id = "pii-student-id"
description = "本校學號（例：B10901234）"
regex = '''\b[A-Z]\d{8}\b'''
keywords = ["B1", "R1", "D1"]
tags = ["pii"]
```

改完後執行 `python3 .agents/bin/push_scan.py --range HEAD` 確認規則有效；格式依學校調整。

