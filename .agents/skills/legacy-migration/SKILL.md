---
name: legacy-migration
description: >-
  Migrate an old project that was moved into legacy/ by the template's scripts/migrate_project.py, one batch at a
  time, until the whole program meets every rule of the new project (structure, comments,
  types, layers, tests, docs, uv/pnpm). Use when docs/migration/MIGRATION.md exists, or when
  the user asks to continue or finish the migration.
---

# Legacy Migration — 舊專案逐批搬到新結構

> **可執行工具**：[`scripts/migration_status.py`](scripts/migration_status.py)（也可用 `python3 scripts/agentctl.py migration`）
>
> **目標**：不只是把檔案搬過來，而是**整個程式符合新專案的所有要求**——standards、文件結構、程式註解、型別、測試、依賴管理。`agentctl migration --verify` 全部通過才算完成。

## 0. 模式

Flask 專案分 `maintain`（預設）與 `develop` 兩種模式與資料庫遷移方式：動工前讀 [`references/modes.md`](references/modes.md)。

## 1. 開始前

1. 閱讀 `docs/migration/MIGRATION.md`（批次、檔案清單、依賴轉換、風險、完成標準）。
2. 先處理「風險」：被 git 追蹤的機密檔要先移除並請使用者更換金鑰。
3. 查看進度並接手下一批：

```bash
python3 scripts/agentctl.py migration
```

```bash
python3 scripts/agentctl.py task claim TASK-NNN --agent <你的名字>
```

## 2. 每一批的步驟

每一批五步：**先搬移（單獨 commit，內容不改）→ 依新規範修改（一次一個檔案，改完就測）→ 驗證 → 在 `MIGRATION.md` 打勾 → 提交並完成任務**。每一步的指令、檢查清單與 commit 寫法：開始每一批前讀 [`references/batch_steps.md`](references/batch_steps.md)。

## 3. 依賴批次與最後收尾

處理依賴（通常是第一批）或整個遷移的最後收尾時讀 [`references/deps_and_finish.md`](references/deps_and_finish.md)（含 `migration --verify` 驗收）。

