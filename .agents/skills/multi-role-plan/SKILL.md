---
name: multi-role-plan
description: >-
  Write plans in docs/plans/ where each review role lists requirements, acceptance and what not to
  do, and role conflicts are left for the user. A project starts with a kickoff plan from all 25 roles
  (plan --kickoff, required by check); module/system work uses the scope's baseline roles plus the roles
  `agentctl roles suggest` proposes. Use at a project's start, and when a task card's scope is module or system.
---

# 多角色計畫（multi-role-plan）

## 何時用

- **專案開工**：一定要有一份啟動計畫，從全部 25 個角色看一次整個專案（`check` 的 `kickoff` 項會檢查；新專案建立時已產生草稿 `docs/plans/001-kickoff.md`）。
- **之後的開發**：任務卡的工作規模是 `module` 或 `system`、動工之前（`feature` 不寫計畫，但可以看建議的角色）。依據：[`testing/sdd_bdd_tdd.md`](../../../docs/standards/testing/sdd_bdd_tdd.md) §2、ADR-024。

## 執行

開工（全部角色）：

```bash
python3 scripts/agentctl.py plan "<專案名> 啟動計畫" --kickoff
```

之後（建議從哪些角色看，附理由；使用者決定後再寫計畫）：

```bash
python3 scripts/agentctl.py roles suggest --task TASK-NNN
python3 scripts/agentctl.py plan "<標題>" --scope module --task TASK-NNN --spec SPEC-NNN --roles privacy
```

- 角色目錄在 `.agents/lib/review_roles.py`（`agentctl roles` 列出全部角色與「要看什麼」）。
- `module`／`system` 的角色＝工作規模的底線（ADR-006：module 是產品範圍、測試、資安；system 再加架構與後端、前端／UX、發版與 DevOps、資料與升級遷移、文件、可觀測性與維運）＋依任務卡 paths 與標題建議的角色；`--roles` 再加。
- 寫計畫前先把建議的角色告訴使用者，讓使用者決定要不要增減，再產生計畫。
- 專案可以改 `docs/plans/_PLAN_TEMPLATE.md`，之後產生的一般計畫都用它。

## 怎麼寫

1. 每個角色先看段落開頭的「要看什麼」，再填「要求／驗收條件／不做什麼」（啟動計畫多一欄「現況診斷」，寫看到的事實）；驗收條件能測的寫成規格的 `S` 編號。
2. 角色之間有衝突（例如 UX 要多一步確認、PM 要少一步），寫進「角色衝突」表，**交給使用者決定**，不要自己取捨。
3. 心智圖用 Mermaid `mindmap`，一個角色一個分支。
4. 使用者確認後把狀態改成「使用者確認」，再開始實作；每完成一步執行 `agentctl plan done PLAN-NNN <步驟>`，全部完成用 `agentctl plan done PLAN-NNN --all`（狀態一起改成「完成」）；驗收結果用 `agentctl task note TASK-NNN "..."` 記錄。規格的場景都有測試後，`agentctl spec done SPEC-NNN` 一次把規格、計畫與任務改成完成。

## 相關規範（需要時才讀）

- 架構角色規劃流程、設定 graphify 時：[`docs/standards/architecture/workflow_parity.md`](../../../docs/standards/architecture/workflow_parity.md)
- DevOps／維運角色規劃部署、設定、日誌時：[`docs/standards/architecture/twelve_factor.md`](../../../docs/standards/architecture/twelve_factor.md)
