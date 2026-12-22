---
name: code-review-guard
description: >-
  Static review before committing: required comments (file header, function description,
  every parameter documented), layer rules (env vars only in config), hard-coded secrets,
  function size/params/nesting, project paired-call rules, and deleted-comment warnings.
  Use after writing or refactoring code and before committing.
---

# Code Review Guard — 註解、分層、秘密與函式大小檢查

> **可執行工具**：[`scripts/review_guard.py`](scripts/review_guard.py)（pre-commit hook 與 `agentctl closeout` 也會自動執行）

## 1. 執行

完整報告

```bash
python3 .agents/skills/code-review-guard/scripts/review_guard.py
```

JSON

```bash
python3 .agents/skills/code-review-guard/scripts/review_guard.py --json
```

審查 + 目錄樹 + 依賴檢查

```bash
python3 scripts/agentctl.py check
```

只掃描 `.agents/project.toml` 的 `[architecture] source_roots`。`CRITICAL` 會讓指令回傳 1（並擋下 commit）。

什麼時候用哪個：改完程式、commit 前 `agentctl check`（含本工具）；使用者問「架構合規嗎、有沒有跟上母版、專案健檢」時 `agentctl scan`（全面掃描）。

## 2. 檢查項目與修正方式

各項檢查（註解、分層、Log、Logger、檔案大小、秘密、函式大小、專案規則、Diff 衛生）的門檻與修正方式見 [`references/checks_and_fixes.md`](references/checks_and_fixes.md)；回報問題時先讀它。

## 相關規範（需要時才讀）

- 寫或改程式、補註解與 log 時：[`docs/standards/coding/comments.md`](../../../docs/standards/coding/comments.md)
- 設計模組、拆函式、重構時：[`docs/standards/coding/principles.md`](../../../docs/standards/coding/principles.md)
- 回報 [Credential]／[Config]／[Except]，或處理秘密、個資、CI、推送時：[`docs/standards/security/baseline.md`](../../../docs/standards/security/baseline.md)
- 本工具回報問題、需要重構時：[`docs/standards/coding/code_review_zero_tolerance.md`](../../../docs/standards/coding/code_review_zero_tolerance.md)
- 設計有對外介面的功能、填 OWASP 對照時：[`docs/standards/security/owasp_top10.md`](../../../docs/standards/security/owasp_top10.md)
- 建立新專案、準備公開 repo 時：[`docs/standards/security/day_one.md`](../../../docs/standards/security/day_one.md)
- 回報 [Layer]、新增模組、調整分層或串接外部 API 時：[`docs/standards/architecture/layers.md`](../../../docs/standards/architecture/layers.md)
- AI 會讀外部內容或顯示 AI 產出時：[`docs/standards/security/prompt_injection.md`](../../../docs/standards/security/prompt_injection.md)
- 設計模組、加背景工作、拆大檔時：[`docs/standards/coding/patterns.md`](../../../docs/standards/coding/patterns.md)
- 寫長工作、外部呼叫、重試迴圈或 log 時：[`docs/standards/coding/observability.md`](../../../docs/standards/coding/observability.md)
