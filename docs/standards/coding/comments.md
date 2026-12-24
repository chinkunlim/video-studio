# 程式碼註解、Log 與 Karpathy 原則 (Code Comments, Logging & Karpathy Guardrails)

> **何時讀**：撰寫、修改或重構任何程式碼前（由 `code-review-guard` skill 載入）。核心規則 `RULE-CORE-001`（完整註解）與 `RULE-CORE-012`（Log 追蹤）定義在 `AGENTS.md`，本檔只寫細節。

## 規則

- **RULE-CODE-001**：行內註解只寫「為什麼這樣做」（非直覺的取捨、外部限制、相關 ADR／ISSUE 編號），禁止逐行翻譯程式碼。[人工]
- **RULE-CODE-002**：Python 每個函數的參數與回傳值都要有型別註記，`src/` 以 `mypy --strict`（`[commands] typecheck`）檢查。[檢查：check:typecheck]
- **RULE-CODE-003**：會主動拋出的例外要寫 `Raises:`／`@throws`（型別與觸發條件）。[檢查：review_guard:raises]
- **RULE-CODE-004**：只有 `entrypoints` 可以 `print`（給使用者看的結果），其他層一律用模組 logger（`[quality] print_allowed_layers` 可調整）。[檢查：ruff:print]
- **RULE-CODE-005**：log 用參數格式（`logger.info("user=%s", uid)`），訊息寫「發生什麼＋關鍵 id＋結果」；例外在處理處用 `logger.exception(...)`，不可吞掉。[檢查：ruff:log_format]
- **RULE-CODE-006**：log 禁止記錄 API key、token、密碼與完整個資；檔案內容只記檔名與大小。[檢查：review_guard:log_secret]
- **RULE-CODE-007**：需求模糊時先列出假設與取捨並詢問，不默默猜（Think Before Coding）。[人工]
- **RULE-CODE-008**：只寫解決問題所需的最少程式碼，不寫「未來可能用到」的抽象與設定（Simplicity First）。[人工]
- **RULE-CODE-013**：只改必須改的地方，不順手重排、改名或刪除無關程式碼與既有註解；自己產生的廢棄程式碼要清乾淨（Surgical Changes）。[檢查：review_guard:surgical]
- **RULE-CODE-009**：先定義可驗證的成功標準（測試或指令），反覆修正直到通過才回報完成（Goal-Driven Execution）。[人工]

## 註解格式

| 項目 | 規範標準 |
|---|---|
| **檔案開頭** | 說明此檔案的核心**用途**；較大模組補充「主要功能」與「用法範例」。 |
| **函數／方法／類別** | 一句話說明**做什麼**（目的與成果，不是逐行翻譯）。 |
| **每個參數** | 名稱＋語意（必要時標明型別、單位、允許值與預設行為），格式含 `name:` 或 `@param`。 |
| **回傳值** | 說明回傳物件的語意與結構；無回傳值可省略。 |

### 多語言標準範例

#### Python（Google style docstring）
```python
"""Order pricing service.

Calculates order totals including tax and discounts. Used by the checkout API.
"""


def calculate_total(items: list[Item], tax_rate: float, coupon: str | None = None) -> Decimal:
    """Calculate the payable total of an order.

    Args:
        items: Line items in the cart; must not be empty.
        tax_rate: Tax rate as a fraction, e.g. 0.05 for 5%.
        coupon: Optional coupon code; unknown codes are ignored.

    Returns:
        Total amount rounded to 2 decimals.

    Raises:
        ValueError: When `items` is empty.
    """
```

#### JavaScript / TypeScript（JSDoc）
```javascript
/**
 * @file Order pricing service used by the checkout API.
 */

/**
 * Calculate the payable total of an order.
 * @param {Item[]} items Line items in the cart; must not be empty.
 * @param {number} taxRate Tax rate as a fraction, e.g. 0.05 for 5%.
 * @param {string} [coupon] Optional coupon code.
 * @returns {number} Total amount rounded to 2 decimals.
 * @throws {Error} When items is empty.
 */
export function calculateTotal(items, taxRate, coupon) { ... }
```

#### HTML / CSS
```html
<!DOCTYPE html>
<!--
  Order page: lists cart items and submits the checkout form to /api/orders.
-->
<html lang="zh-Hant">
```

```css
/*
 * Checkout page styles: layout, form controls, error states.
 */
```

#### Go / Rust
- **Go**：檔案開頭 `// Package xxx ...`；每個函數上方 `// FuncName does ...`，參數寫在同一段註解中。
- **Rust**：檔案開頭 `//! ...`；每個函數上方 `/// ...`，參數用 `/// * \`name\` - 說明`。

### 自動檢查內容（`code-review-guard`）

- Python：模組 docstring、每個函數／類別 docstring、每個參數在 docstring 中以 `name:` 出現。
- JS／TS：檔案開頭註解、每個函數上方 `/** */`，且 `@param` 數量不少於參數數量。
- Go／Rust：檔案開頭註解、每個函數上方 `//`／`///` 註解。
- HTML：`<!DOCTYPE>` 之後第一個內容是 `<!-- 用途 -->`；CSS／SCSS：開頭是 `/* 用途 */`。
- 測試檔（`test_*.py`、`*.test.js`、`*_test.go`、`tests/` 內）不強制，但建議每個測試寫一句「驗證什麼」。
- 可用 `[quality] require_docstrings = false` 暫時關閉（不建議）。

## Log 紀錄細節

Python 專案的 `config/logging_setup.py` 已設定好格式與檔案；每個語言的寫法：

程式出問題時，第一個看的是 log。Python 專案的 `config/logging_setup.py` 已經設定好格式與檔案，**寫程式時只要照下面做**：

1. **每個模組一個 logger**：在 `[architecture] layers` 任一層、有定義函式的程式檔，**開頭一定要建立模組 logger**（新專案預設開啟 `[quality] require_logger = true`，`code-review-guard` 以 CRITICAL `[Logging]` 擋下，pre-commit 不讓 commit；純函式的層可列入 `logger_exempt_layers`）。測試檔與沒有函式的檔案（純資料、型別）不需要。只有 `entrypoints` 可以 `print`（CLI 給使用者看的結果），其他層一律用 logger（可用 `[quality] print_allowed_layers` 調整）。

   | 語言 | 每個檔案開頭 | 中央設定（run id、檔案） |
   |---|---|---|
   | Python | `logger = logging.getLogger(__name__)` | `config/logging_setup.py` 的 `setup_logging()`，entrypoint 呼叫 |
   | Node | `const logger = createLogger("services/x")` | `src/config/logger.js` 的 `setupLogging(config)`，寫 `DATA_DIR/logs` |
   | 網頁 | `const logger = createLogger("app")` | `web/logger.js`（瀏覽器 console；要留存的錯誤送 API） |
   | GAS | 函式內 `var log = createLogger("Main")`（所有檔案共用全域） | `src/Log.js`（Apps Script「執行作業」紀錄） |
   | 手機 (Expo) | `const logger = createLogger("services/x")` | `mobile/src/config/logger.ts`，畫面呼叫 `setLogLevel()`（裝置 log） |
   | Go | `func logger() *slog.Logger { return slog.Default().With("module", "x") }` | `internal/config/logging.go` 的 `SetupLogging(cfg)`（log/slog） |
   | Rust | `use log::{info, warn, error};` | `src/logging.rs` 的 `setup_logging(&cfg)`（log crate） |
2. **要記什麼**：
   | 時機 | 等級 | 例子 |
   |---|---|---|
   | 一次執行 / 一個請求 / 一批工作的開始與結束（含筆數、耗時） | INFO | `logger.info("batch done files=%d ok=%d failed=%d (%.1fs)", ...)` |
   | 每次外部呼叫（API、資料庫、檔案、模型）：對象、結果、耗時、重試 | INFO / DEBUG | `logger.info("ollama model=%s status=%s (%.0f ms)", ...)` |
   | 可以繼續、但不正常的狀況（重試、跳過、放進 needs_review） | WARNING | `logger.warning("skip %s: %s", path.name, reason)` |
   | 失敗：在處理例外的地方用 `logger.exception(...)`（會附 traceback），不要吞掉例外 | ERROR | `logger.exception("convert failed file=%s", path.name)` |
   | 除錯細節（中間值、分支） | DEBUG | `.env` 設 `LOG_LEVEL=DEBUG` 才會出現 |
3. **寫法**：用 `%s` 參數（`logger.info("user=%s", uid)`），不要先組字串；訊息寫「發生什麼 + 關鍵 id」，讓一行就看得懂。
4. **不能記**：API key、token、密碼、完整個資；檔案內容只記檔名與大小。
5. **去哪裡看**：
   - 主控台（stderr）：每行有時間、等級、`[run id]`、`模組:函式:行號`。
   - `DATA_DIR/logs/app.log`（全部）與 `errors.log`（WARNING 以上），自動輪替；`.env` 的 `LOG_TO_FILE=false` 可關閉。
   - 追蹤某一次執行或某個 API 請求：`grep <run id> app.log`；API 回應的 `X-Request-ID` 就是那個 id。
   - 沒被接住的例外也會連同 traceback 寫進 log。
6. **JS / GAS / Go / Rust**：一律透過上表的模組 logger（不要直接 `console.log`），訊息格式同上（事件 + 關鍵 id + 結果）；GAS 的紀錄在 Apps Script「執行作業」頁查看，不要用 `Logger.log` 混用。
