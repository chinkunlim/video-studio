# SDD、BDD 與 TDD 分級開發流程 (SDD / BDD / TDD Workflow)

> **何時讀**：實作新功能、修 bug、寫規格或驗收場景時（由 `tdd-bugfix` skill 載入）。

## 規則

- **RULE-TEST-020**：修 bug 或內部重構：先寫會失敗的測試重現問題，再做最小修改讓它通過（TDD）。[人工]
- **RULE-TEST-021**：新功能、API 變更或跨模組改動：先寫 `docs/specs/NNN-*.md`，用 Given／When／Then 列驗收場景，再逐一轉成失敗測試與最小實作（核心規則 RULE-CORE-016 的細節）。[人工]
- **RULE-TEST-022**：測試只增不減：commit 刪除測試檔時，訊息要有 `Reason:`（為什麼刪）與 `Refs:`（關聯的 ISSUE／ADR／SPEC）；不論專案規模都適用。[檢查：commit-msg:test_removal]
- **RULE-TEST-023**：規格的每個驗收場景（`S1`…）都要有測試，在測試的 docstring 標 `@spec SPEC-NNN S1`；被取代的場景在規格那一行標 `[Superseded by ADR-NNN]`。狀態為 `Implemented` 的規格缺測試時，`module` 級以上擋下。[檢查：spec_trace:scenarios]

---

## 1. 核心定位：三者如何分工

為避免 AI Agent「猜測需求、漏掉邊界、改 A 壞 B」，同時防止小修改陷入過度文書儀式，三者各司其職：

| 流程 | 回答的問題 | 產出物 |
|---|---|---|
| **SDD（規格驅動）** | 做什麼、不做什麼、介面與資料契約為何？ | `docs/specs/NNN-<slug>.md` |
| **BDD（行為驅動）** | 從使用者角度，正常／邊界／錯誤情境怎麼驗收？ | Spec §5 的 `Given / When / Then` 場景 |
| **TDD（測試驅動）** | 程式單元如何保證正確並防止回歸？ | `tests/` 中的失敗測試 → 最小實作 → 重構 |

---

## 2. 依工作規模選流程（ADR-006、SPEC-003 R0.7）

每張任務卡在建立時標工作規模：`agentctl task create "<標題>" --scope <feature|module|system>`。
沒把握時依下表判斷並寫理由（`--scope-reason`）；之後可用 `agentctl task scope TASK-NNN <規模> --reason "<理由>"` 修改。

| 工作規模 | 判斷條件（符合任一即是） | 流程 |
|---|---|---|
| `feature` | 只動一個模組內部；不改 API、資料結構、對外入口；修 bug、內部重構 | TDD；是 bug 就寫 ISSUE |
| `module` | 新增功能；改 API、資料結構或 MCP 工具；動到兩個以上模組 | SDD → BDD → TDD；角色計畫：底線（產品範圍、測試、資安）＋ `roles suggest` 建議的角色；有架構取捨寫 ADR |
| `system` | 新增或拆分模組；改分層、部署、安裝更新、存取模式；要發版 | `module` 的全部 ＋ system 底線角色（ADR-006 的 11 個角色，併入角色目錄）＋建議角色的計畫與審核、完成定義（`agentctl finish`） |

- **防止低報**：`agentctl check` 的 `scale` 關卡比對任務卡開始後的實際改動。標 `feature` 卻改到 API、資料結構、MCP 工具、對外入口或兩個以上模組，要求改標規模或寫明理由。
- **專案底線不變**：在 `system` 專案裡做 `feature` 工作只是流程變輕；資安、測試、文件聯動照常檢查。
- **工作規模高於專案規模**：卡片照常建立，並提示 `agentctl scale set` 的 dry-run（不擋下）。

### `feature`：修 bug／內部重構（直接走 TDD）

**最短流程**：`agentctl quick "<標題>" --agent <名字>` 建立並接手 feature 級任務卡，列出下面四步；不需要 SPEC 與計畫。改到 API、資料結構、MCP 或兩個以上模組時，`check` 的 `scale` 關卡會要求用 `task scope` 升級。

1. **RED**：使用 `tdd-bugfix` 建立失敗測試與靜態 fixture，執行測試**親眼確認失敗**。
2. **GREEN**：撰寫通過測試所需的最小實作，確認全套測試綠燈。
3. **REFACTOR**：維持全綠下重構並通過 `code-review-guard`。
4. 若發現值得記錄的坑或根因，補寫 `docs/known-issues/NNN-*.md`。

### `module` 與 `system`：新功能／API 變更／跨模組改動（SDD ➔ BDD ➔ TDD）
1. **SDD（先定規格）**：複製 `docs/specs/_TEMPLATE.md` 為 `docs/specs/NNN-<slug>.md`，開頭填「工作規模」，明確寫出目標、介面與 Out of scope。
2. **BDD（行為場景）**：在 Spec §5 用 `Given / When / Then` 寫出正常、邊界、錯誤場景。
   - **不強制**引入 Cucumber / Gherkin 等額外框架；直接將每個場景對應為 `tests/` 中的 `unittest` / `pytest` 測試函式（可用註解或 docstring 標註對應場景）。
3. **TDD（紅綠重構）**：依序把 BDD 場景轉成失敗測試（RED）→ 最小實作（GREEN）→ 清理重構與 `code-review-guard`（REFACTOR）。
4. `system` 另外在動工前做多角色計畫，完成時跑 `agentctl finish` 檢查完成定義。
5. 專案開工（不論規模）先寫全部 25 個角色的啟動計畫：`agentctl plan "<專案名> 啟動計畫" --kickoff`（ADR-024，`check` 的 `kickoff` 項）。

---

## 3. 鐵律提醒

- **沒有先看到失敗的測試，就不准寫正式產品程式碼**（見 `.agents/skills/tdd-bugfix/SKILL.md`）。
- **Spec 與實作同步**：若實作過程中調整了介面或邊界行為，必須同步更新對應的 `docs/specs/NNN-*.md`。
