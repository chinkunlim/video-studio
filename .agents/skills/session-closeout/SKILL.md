---
name: session-closeout
description: >-
  End-of-session protocol: first bring every Markdown document up to date with what this
  session changed, then run tests and code-review-guard, write the local conversation record
  (full transcript + summary of goal, decisions, errors and root causes, next steps) to
  .agents/conversations/ (not in git), update the handoff board, commit, and push to GitHub.
  Use when the user says "結束對話", "收工", "今天先這樣", "wrap up", or when 5+ unpushed
  commits have accumulated.
---

# Session Closeout — 結束對話收尾

> **可執行工具**：[`scripts/closeout_runner.py`](scripts/closeout_runner.py)（也可用 `python3 scripts/agentctl.py closeout`）
>
> **使用者的決定**：說「收工 / 結束對話」就代表同意**更新所有文件並推送到 GitHub**，收尾時不必再問一次要不要推送。
> 使用者明確說「先不要推送」時才加 `--no-push`。
>
> 結案、交付或發版前改用 `agentctl finish`（含稽核：對話紀錄裡的決策與錯誤根因是否都有 ADR／ISSUE；單獨執行 `python3 scripts/agentctl.py framework exec audit_project_integrity.py`，`--fix` 補建）。

## 1. 先全面更新所有 Markdown 文件（Agent 做，在執行收尾指令之前）

收尾指令會 commit 並推送，所以文件要在那之前改好。逐一檢查專案自己的 `.md`，依**這次對話實際做了什麼**更新，不要只改日期：

要檢查的文件：README 與各說明檔、CHANGELOG、ARCHITECTURE、規格、ADR／ISSUE、使用者習慣（交給 `--habit`）、AGENTS.md 由專案維護的段落、其他 `docs/**/*.md`。每份檢查什麼、哪些不用手改：[`references/docs_checklist.md`](references/docs_checklist.md)。

## 2. 執行收尾

```bash
python3 scripts/agentctl.py closeout --agent <你的名字> --model <模型> \
  --goal "本次目標" \
  --decisions "做了什麼、關鍵決策與理由（重大者另寫 ADR）" \
  --issues "遇到的錯誤 → 根本原因 → 修正方式" \
  --next "下一位 Agent 從哪裡開始" \
  --note "一句話交接" \
  --habit "project:這個專案的報表都放 reports/" \
  --habit "template:以後每個專案推送前都要先列出 commit"
```

**習慣分類**：使用者的每個習慣、偏好與通用規則分成 `project:`、`template:`、`check:`、`skill:`、`conflict:` 傳給 `--habit`；每一類寫到哪裡見 [`references/habits.md`](references/habits.md)。

收尾指令依序：檢查文件連結 → 測試與 code-review-guard → 更新圖譜 → 文件檢查 → 對話紀錄 → 交接看板 → commit → 推送。每一步的細節與失敗時怎麼辦見 [`references/closeout_steps.md`](references/closeout_steps.md)。

## 3. 收尾後 Agent 必須做的事

1. 打開剛產生的摘要，**補完所有 `TODO(...)` 欄位**（摘要不進 git，不需要再 commit）。
2. 若任務還沒完成，先執行 `agentctl task handoff TASK-NNN --done-items ... --todo-items ... --blockers ...`（這會產生新的修改：再 `agentctl commit --push`）。
3. 回報使用者：更新了哪些文件、commit、推送到哪個 repo（或為什麼沒推送）。

## 相關規範（需要時才讀）

- commit、發版、推送、收工時：[`docs/standards/GIT_AND_VERSIONING.md`](../../../docs/standards/GIT_AND_VERSIONING.md)
- 開工、交接、收工時：[`docs/standards/MULTI_AGENT_COLLABORATION.md`](../../../docs/standards/MULTI_AGENT_COLLABORATION.md)
- 設計安裝與更新流程時：[`docs/standards/env/install_and_update.md`](../../../docs/standards/env/install_and_update.md)
- 使用者要求同步到 iCloud 時：[`docs/standards/env/icloud_rules.md`](../../../docs/standards/env/icloud_rules.md)
