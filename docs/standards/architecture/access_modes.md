# 系統存取模式 (Access Modes)

> **何時讀**：網頁或 API 要給這台電腦以外的裝置或其他人用時（由 `api-adapter-scaffold` skill 載入）。來源：回饋 E14、E2、E5。

`--with api` 專案用一個設定 `ACCESS_MODE` 明確決定誰能用；HTTP、MCP（Streamable HTTP）、網頁三個入口都依它判斷。這台電腦本身的請求不受限制。

| 模式 | 適用 | 行為 |
|---|---|---|
| `open` | 只有自己、只在這台電腦用 | 不需登入；伺服器只綁 127.0.0.1、只接受本機 Host |
| `token` | 自己的手機平板（例：經 Tailscale），或少數信任的人 | 第一次輸入存取碼，之後每台裝置有自己的 session |
| `login` | 多人，各自有帳號或權限 | 帳號密碼登入；至少分 `admin` 與 `user` |

## 規則

- **RULE-ARCH-030**：任何模式都不關的防線：只綁 127.0.0.1（遠端經 Tailscale 等轉發）、Host 白名單、跨站請求檢查、MCP `confirm`、路徑檢查、嚴格 CSP。「本機」不等於「安全」：任何網頁都能對 127.0.0.1 送請求。[人工]
- **RULE-ARCH-031**：存取碼不可是範本內建、每個安裝都一樣的預設值；第一次安裝時用 `secrets.token_urlsafe(32)` 產生並寫進 `.env`，`token` 或 `login` 模式沒有設定就拒絕啟動（fail closed）。[人工]
- **RULE-ARCH-032**：存取碼與 session 不放網址、不寫進 log；每台裝置一個 session，可撤銷、會過期；同一來源錯太多次回 429；更換存取碼時所有 session 失效。[人工]
- **RULE-ARCH-033**：`login` 模式的密碼用慢雜湊加鹽（`hashlib.scrypt` 或 argon2）存在資料庫，不放 `.env` 明文；第一個管理員由 CLI 建立，不提供預設帳密；登入欄位加 `autocomplete="username"`／`"current-password"`。[人工]
- **RULE-ARCH-034**：前端的 PIN 或畫面鎖只能擋誤觸；凡是能讀寫資料的動作一定在伺服器端驗證。程式不輸入、不保存使用者的主要帳號（例：Google）密碼，登入由使用者在瀏覽器親自完成。[人工]

## 之後擴充：Google 帳號登入（`ACCESS_MODE=google`）

用 Google 的 OpenID Connect：回呼網址是固定的 HTTPS 網址（Tailscale serve 可提供），登入後只取 email 與名稱，比對 `.env` 的允許清單才建立 session；client secret 只放 `.env` 或 `~/.config/<專案>/`。這和「代表使用者存取 Google API 的 OAuth」不同，兩者不要混用。需要時另開規格實作。
