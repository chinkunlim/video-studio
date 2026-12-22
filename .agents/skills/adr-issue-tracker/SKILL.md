---
name: adr-issue-tracker
description: >-
  Creates and maintains Architecture Decision Records (docs/adr/NNN-*.md & DECISIONS.md)
  and Known Issues (docs/known-issues/NNN-*.md & KNOWN_ISSUES.md) with four-way traceability.
  Activate whenever making an architectural trade-off, replacing a pattern, or discovering a bug/quirk.
---

# ADR & Known-Issues Tracker — 四向溯源知識庫管理員

> **指令**：`agentctl adr ...`／`agentctl issue ...`（SPEC-007；底層是 [`scripts/tracker_cli.py`](scripts/tracker_cli.py)）

自動分配下一個 `ADR-NNN`／`ISSUE-NNN`，檔案與 `DECISIONS.md`／`KNOWN_ISSUES.md` 總表一起更新；改狀態也一次改兩處，不要手動編輯表格。

## 1. 指令

```bash
python3 scripts/agentctl.py adr new sqlite-wal-lock --title "採用 SQLite WAL 模式" --summary "..." --decision "..." --agent claude-code --task TASK-004
python3 scripts/agentctl.py adr new cache-v2 --title "..." --status Proposed
python3 scripts/agentctl.py adr status ADR-010 Accepted
python3 scripts/agentctl.py issue new webhook-302 --title "..." --summary "現象" --cause "根因" --fix "修正" --prevention "測試" --status open
python3 scripts/agentctl.py issue status ISSUE-020 resolved
python3 scripts/agentctl.py adr list
```

- `--status Proposed`：ADR 草稿，等使用者決定；ADR 狀態可用 `Proposed`、`Accepted`、`Deprecated`、`"Superseded by ADR-NNN"`。
- ISSUE 狀態：`open`、`mitigated`、`resolved`；標 `resolved` 時，「防回歸」寫的測試檔與 `test_…` 名稱必須存在，否則拒絕（SPEC-010）。`--symptom`、`--test` 是 `--summary`、`--prevention` 的別名。`adr list`／`issue list` 一行一筆：編號、狀態、標題。

- `--roadmap`：同時在 `docs/ROADMAP.md` 開一個 `R-NN`；`--supersedes ADR-NNN`：舊 ADR 改成 `Superseded by <新編號>` 並互相連結。
- 文件反向連結由 `agentctl commit` 與 `agentctl check` 自動補（也可 `agentctl docs fix`）；`agentctl docs check` 確認連結、索引與狀態（RULE-DOCS-010）。
- `fix` 類 commit 沒有 `Refs: ISSUE-NNN` 時，`agentctl commit` 會提醒（RULE-CORE-004）；改到 ADR 相關的檔案時會列出那份 ADR（RULE-CORE-003）。

新紀錄依照資料夾裡的 `_TEMPLATE.md` 產生（可自行修改範本）；產生的檔案會留下 `TODO` 欄位（方案比較、根因、防回歸測試），**Agent 必須補完**；並在相關程式碼加註 `Refs: ADR-NNN` / `Refs: ISSUE-NNN`。
