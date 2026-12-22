# 設計模式規範 (Design Patterns)

> **何時讀**：設計新模組、串接外部服務、加背景工作、拆大檔時（由 `code-review-guard` skill 載入）。來源：回饋 C19、C4。

範本已經用了下面這些模式；新功能照同樣的方式寫，不要另起爐灶。

| 模式 | 何時用 | 範本的做法 | 反模式 |
|---|---|---|---|
| 轉接器（Adapter） | 所有外部世界：API、資料庫、瀏覽器、本機模型、檔案格式 | 放 `adapters/`，外部錯誤在這層轉成自己的錯誤類型 | services 直接呼叫第三方套件 |
| 儲存庫（Repository） | 讀寫資料 | 介面用 `typing.Protocol` 定義在 `domain/`，實作在 `adapters/db/`；測試可換成假物件 | services 直接用 session 查詢 |
| 依賴注入＋組合根 | 組裝服務 | 只有 `entrypoints/composition.py` 組裝，三個入口共用；不用 DI 框架 | 模組自己 `load_config()` 或自己 new 外部 client |
| 組合優於繼承 | 拆大檔、共用行為 | 把服務物件放在屬性上 | 用 Mixin 或多重繼承拆檔 |
| 工作佇列 | 超過幾秒、會被限流、可能要重試的工作 | `adapters/db/jobs.py` + 單一排程器 | 在請求裡同步跑長工作 |
| 冪等鍵 | 會建立資料、花錢或額度、可能重送的請求 | `Idempotency-Key` 中介層 | 靠前端防連點 |
| 原子寫入＋鎖 | 寫檔 | 暫存檔換名；多程序加檔案鎖（`principles.md`） | 直接覆寫正本 |
| 分層（Ports and Adapters） | 整個程式 | `[architecture] layers` 單向依賴，config 是唯一讀環境變數的地方 | 下層 import 上層 |

## 規則

- **RULE-CODE-060**：新功能用組合（服務物件放在屬性上），不用 Mixin 或多重繼承拆檔；Mixin 數量上限為 0（`[quality.ceilings] mixins`）。[檢查：review_guard:debt]
- **RULE-CODE-061**：外部世界一律經 adapter；外部錯誤在 adapter 轉成 `domain/errors.py` 的類型，外部服務改版只改這一層。[人工]
- **RULE-CODE-062**：檔案接近 `[quality] max_file_lines`（500 行，使用者決定維持）就依職責拆成子模組，不等到硬上限；名稱說明職責（不用 `_part2`、`_extras`），原模組保留對外 import 路徑。[人工]
- **RULE-CODE-063**：分層（Ports and Adapters）是參考六角形與整潔架構調整而成的做法，不是正式標準；文件提到時要寫明，不要宣稱「符合 Clean Architecture」。[人工]
