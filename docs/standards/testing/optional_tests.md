# 選用的專業測試 (Optional Tests)

> **何時讀**：專案需要 CRUD 矩陣、負載、資安掃描、無障礙或視覺回歸測試時（由 `tdd-bugfix` skill 載入）。來源：回饋 A4。

這些測試比較慢或需要額外工具，**不放進每次的 `agentctl check` 與 CI**。在 `.agents/project.toml` 的 `[testing.optional]` 打開需要的項目，用 `python3 scripts/agentctl.py check --extra` 執行。

## 規則

- **RULE-TEST-030**：選用測試只在 `[testing.optional]` 打開時由 `agentctl check --extra` 執行，一般 `check` 與 CI 不執行；打開的項目在發版前（`finish`）要跑過一次並附結果。[檢查：check:extra]

## 工具總覽

| 開關 | 測什麼 | 工具（用 `uv run --with` 取得，不加進專案依賴） | 對象 |
|---|---|---|---|
| `crud` | 每種資源 × 每種操作的成功、404、422、409、401／403（`coding/crud.md`） | `[testing.optional.commands] crud` 指定的測試 | 程式 |
| `load` | 壓力與負載：p95 回應時間、錯誤率 | Locust（`tests/load/locustfile.py`）或 k6 | 只對驗收伺服器（`entrypoints/acceptance.py`），不對正式資料 |
| `security` | 靜態資安掃描 | Bandit（`bandit -r src`）、Semgrep（`semgrep --config p/python`）；有網頁另可加 OWASP ZAP baseline | 程式；ZAP 對驗收伺服器 |
| `a11y` | 無障礙：axe-core 違規數為 0 | Playwright 注入 axe-core | 網頁 |
| `visual` | 視覺回歸：3 種寬度 × 淺色／深色截圖比對 | `ui_snapshots` 與截圖比對 | 網頁 |

每一項的指令可以在 `[testing.optional.commands]` 改寫；沒有改寫時用上表的預設指令。
