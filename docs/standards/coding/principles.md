# 核心軟體設計準則 (SOLID, DRY, FP/OOP, Modularity & Atomic)

> **何時讀**：設計模組、重構程式邏輯、實作複雜演算法前（由 `code-review-guard` skill 載入）。函式大小門檻可在 `.agents/project.toml` 的 `[quality]` 調整。

## 規則

- **RULE-CODE-010**：一個函式只做一件事；目標 ≤ 40 行（`max_function_lines`，超過是警告），超過 80 行（`hard_max_function_lines`）擋 commit。[檢查：review_guard:size]
- **RULE-CODE-011**：函式參數 ≤ 4 個（`max_params`），更多時封裝成不可變的資料物件。[檢查：review_guard:params]
- **RULE-CODE-012**：縮排巢狀 ≤ 3 層（`max_nesting`），優先用 Guard Clause／Early Return。[檢查：review_guard:nesting]
- **RULE-CODE-020**：每個檔案、類別與函式只有一個修改理由：`entrypoints` 驗證輸入與組裝、`adapters` 外部 I/O 轉 DTO、`services` 業務規則、`domain` 型別與錯誤、`config` 設定與 logging。[人工]
- **RULE-CODE-021**：新增策略、資料源或供應商時用註冊表或介面擴充，不在主流程加長串 `if/elif`（開放封閉）。[檢查：review_guard:elif_chain]
- **RULE-CODE-022**：同一抽象介面的所有實作（正式版與測試假物件）遵守相同的輸入、回傳結構與例外型別（里氏替換）。[人工]
- **RULE-CODE-023**：函式只接收完成任務所需的最小參數，不傳整份 `config`（介面隔離）。[人工]
- **RULE-CODE-024**：分層與品質門檻只在 `.agents/project.toml` 定義，執行期設定只在 `config` 層讀；程式中不散落 Magic Number 與寫死字串。[人工]
- **RULE-CODE-025**：同一段清洗、解析或錯誤分類邏輯出現第三次時，抽成共用函式，放在使用它的最低那一層。[人工]
- **RULE-CODE-026**：跨層傳遞的資料用不可變結構（`@dataclass(frozen=True)`、`readonly interface`）；轉換與校驗寫成無副作用的純函式。[檢查：review_guard:frozen]
- **RULE-CODE-027**：類別繼承不超過 2 層，優先用組合（注入協作者或策略函式）。[檢查：review_guard:inheritance]
- **RULE-CODE-028**：模組內部輔助函式標為私有（Python `_helper`、JS 不匯出、Go 小寫、Rust 無 `pub`），不可跨模組呼叫私有實作。[檢查：ruff:private]
- **RULE-CODE-029**：狀態變更失敗不可留半套：扣減、預留、交易後的外部呼叫失敗時，在錯誤處理中呼叫對應的補償函式；成對呼叫可在 `[project_rules] paired_calls` 設定檢查。[檢查：review_guard:project_rule]
- **RULE-CODE-030**：鎖只包住記憶體或本地儲存的讀改寫，並在 `finally`／`defer` 釋放；持有鎖時禁止呼叫外部網路。[檢查：review_guard:lock_network]
- **RULE-CODE-031**：每次 commit 是單一邏輯單元且能獨立通過離線測試；只提交部分檔案時用 `agentctl commit --task` 或 `--paths`。[檢查：commit:left_out]
- **RULE-CODE-032**：外部呼叫失敗時記 `WARNING`／`ERROR` 並上拋或回傳明確失敗，禁止只記 `debug` 或空白 `except` 後回報成功。[檢查：ruff:except]
- **RULE-CODE-033**：正式流程遇到 `None` 或失敗時，禁止靜默退回假資料或次級引擎卻回報正常。[人工]
- **RULE-CODE-035**：寫檔用原子寫入：先寫暫存檔、`os.replace` 換名蓋過正本；暫存檔名含程序 id（PID），兩個程序才不會互相搶同一個暫存檔（來源：回饋 C11）。Python 專案直接用 `adapters/storage/fileio.py` 的 `atomic_write`、`file_lock`、`RunLock`（SPEC-005）。[檢查：review_guard:atomic_write]
- **RULE-CODE-036**：多個程序（網頁、MCP、排程）會「讀→改→寫」同一個檔案時，除了 `threading.Lock` 再加跨程序檔案鎖（`fcntl.flock` 鎖 `<檔名>.lock`），讀與寫都在鎖內，拿不到鎖有逾時並回「忙碌中」；長工作用工作程序鎖，啟動時只有拿得到鎖才清理殘留的執行中狀態。[人工]
- **RULE-CODE-037**：技術債只減不增：Mixin、籠統的 `except Exception`、沒有型別提示的函式數量上限寫在 `[quality.ceilings]`；實際數量超過上限擋下，數量下降時把上限一起調低，上限只能往下調；由 `agentctl check`、`finish` 與 CI 計算整個專案（pre-commit 只看已暫存的檔案，不計算）（來源：回饋 C4）。[檢查：review_guard:debt]
- **RULE-CODE-034**：未達品質門檻的產出移到 `DATA_DIR/needs_review/`（附 `.reason.json` 寫明原因與重試方法），不可覆寫正式成品。[人工]

## SOLID 對照

| 原則 | 本框架的做法 | ❌ 反模式 |
|---|---|---|
| **S 單一職責** | 依層分工（RULE-CODE-020） | Adapter 裡組畫面；Service 裡讀 `os.environ` |
| **O 開放封閉** | 註冊表／介面擴充（RULE-CODE-021） | 每加一個功能就在主流程加一個 `elif` |
| **L 里氏替換** | 實作遵守同一契約（RULE-CODE-022） | 一個實作回 `None`、另一個丟底層例外 |
| **I 介面隔離** | 最小參數（RULE-CODE-023） | 把整份 `config` 傳進字串排版函式 |
| **D 依賴反轉** | services 只依賴注入的介面，正式環境與離線測試跑同一份流程 | 業務層頂層寫死第三方 SDK 或網路連線 |

## 重構手法

- 巢狀過深：Guard Clause（例外條件放最前面直接 `return`／`raise`）。
- 函式過長：Extract Function，把擷取、轉換、驗證拆成純子函式。
- 參數過多：Introduce Parameter Object（不可變資料物件）。
- 細節見 [`code_review_zero_tolerance.md`](code_review_zero_tolerance.md)。
