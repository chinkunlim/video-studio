---
name: multi-role-plan
description: >-
  Before starting module- or system-scope work, write a plan in docs/plans/ where each role
  (PM, QA, security; 11 roles for system scope) lists requirements, acceptance and what not to do,
  and role conflicts are left for the user to decide. Use when a task card's scope is module or system.
---

# 多角色計畫（multi-role-plan）

## 何時用

任務卡的工作規模是 `module` 或 `system`、動工之前（`feature` 不需要）。依據：[`testing/sdd_bdd_tdd.md`](../../../docs/standards/testing/sdd_bdd_tdd.md) §2。

## 執行

```bash
python3 scripts/agentctl.py plan "<標題>" --scope module --task TASK-NNN --spec SPEC-NNN
```

- 產生 `docs/plans/NNN-<slug>.md`（每版一檔），角色依規模：`module` 是 PM、QA、資安；`system` 是 PM、架構、後端、前端、UX、QA、資安、DevOps、資料、文件、維運。
- 專案可以改 `docs/plans/_PLAN_TEMPLATE.md`，之後產生的計畫都用它。

## 怎麼寫

1. 每個角色填「要求／驗收條件／不做什麼」；驗收條件能測的寫成規格的 `S` 編號。
2. 角色之間有衝突（例如 UX 要多一步確認、PM 要少一步），寫進「角色衝突」表，**交給使用者決定**，不要自己取捨。
3. 心智圖用 Mermaid `mindmap`，一個角色一個分支。
4. 使用者確認後把狀態改成「使用者確認」，再開始實作；每完成一步執行 `agentctl plan done PLAN-NNN <步驟>`，全部完成用 `agentctl plan done PLAN-NNN --all`（狀態一起改成「完成」）；驗收結果用 `agentctl task note TASK-NNN "..."` 記錄。規格的場景都有測試後，`agentctl spec done SPEC-NNN` 一次把規格、計畫與任務改成完成。

## 相關規範（需要時才讀）

- 架構角色規劃流程、設定 graphify 時：[`docs/standards/architecture/workflow_parity.md`](../../../docs/standards/architecture/workflow_parity.md)
- DevOps／維運角色規劃部署、設定、日誌時：[`docs/standards/architecture/twelve_factor.md`](../../../docs/standards/architecture/twelve_factor.md)
