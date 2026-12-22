# Git、版本與收尾規範 (Git, Versioning & Closeout)

> **何時讀**：commit、發版、推送、收工時（由 `session-closeout` skill 載入）。

## 規則

- **RULE-GIT-001**：commit 訊息一律英文（Conventional Commits），標題不加日期；文件內容可以用中文。[檢查：auto_commit:english]
- **RULE-GIT-002**：未經使用者明確同意不得 `git push`；使用者說「收工」代表同意推送（`closeout`），說先不要推送時加 `--no-push`。[檢查：pre-push:consent]
- **RULE-GIT-003**：不用 `--no-verify` 繞過 hook；新電腦先執行 `agentctl doctor --fix` 啟用 `.agents/hooks`。[人工]
- **RULE-GIT-004**：版本號只在 `agentctl finish --tag` 時升級；平常的 commit 只在 `changelog.d/` 新增一個片段檔（SPEC-008）。[檢查：scan:records]
- **RULE-GIT-005**：未推送的 commit 累積到 `[git] push_reminder_threshold` 或收工時，主動詢問使用者是否推送。[人工]

---

## 1. Commit 鐵律

1. **每完成一個可獨立通過測試的修改就 commit 一次**（本機）：
   ```bash
   python3 scripts/agentctl.py commit --agent <agent-name> --model <model> [--task TASK-NNN] [-m "feat(services): ..."]
   ```
   `auto_commit.py` 會自動：
   - 產生 Conventional Commit 標題（或使用 `-m`），加上 `[agent:<name>]`。
   - 寫入 Git trailers：`Agent:`、`Model:`、`Task:`、`Version:`、`Co-Authored-By:` → 之後可用 `git log --grep="Agent: claude-code"` 或 `agentctl audit` 追蹤。
   - 在 `changelog.d/` 新增一個片段檔（`### 分類` 加一行摘要，依類型分到 Added / Fixed / Documentation…；只改測試、只改交接看板/任務卡、或 `--bump none` 時不寫）。不改共用的 `CHANGELOG.md`，平行工作不會衝突。**不升版**。
   - 只暫存它列出的檔案，掃描**已暫存內容**中的秘密（含新檔案），失敗時還原它改過的檔案。
2. **commit 訊息一律英文**（Conventional Commits，例如 `feat(services): add pricing module`），不要在標題加日期（git 本身有日期）。文件內容可以用中文。
3. **未經使用者明確同意，不得 `git push`。** `.agents/hooks/pre-push` 會擋下一般的 push；使用者同意後，`agentctl commit --push` 會自動帶 `ALLOW_PUSH=1`，手動推送則用 `ALLOW_PUSH=1 git push`。
   同意後 pre-push 會用 gitleaks（沒裝時用內建規則）掃描要送出的所有 commit，含秘密或個資就擋下（RULE-SEC-001、002，見 [`security/baseline.md`](security/baseline.md)）。
   **例外：收尾**。使用者說「收工 / 結束對話」就代表同意推送，`agentctl closeout` 會在 commit 後推送到目前分支的 upstream（使用者說先不要推送時加 `--no-push`）。永遠不要 force push。
4. **中途離開**（去上課、開會）：`python3 scripts/agentctl.py pause "<English reason>"`，在交接看板留紀錄並做一次 `wip(handoff)` commit（不寫 CHANGELOG）。程式還沒寫完、過不了檢查時不會 commit，改動和紀錄都留在工作區，回來補齊再 commit。
5. **不要繞過 pre-commit hook**（`--no-verify`）。Hook 由 `git config core.hooksPath .agents/hooks` 啟用，會檢查秘密（有 gitleaks 時用和推送前同一套規則掃暫存區）、憑證檔與 `code-review-guard`；新電腦請先執行 `python3 scripts/agentctl.py doctor --fix`。

- **修正要有 ISSUE、決策要有 ADR（SPEC-012）**：修正類的 commit（`fix`，或訊息提到修正、或同時改了程式與既有測試）要在訊息寫 `ISSUE-NNN` 或一起提交新的 ISSUE；依賴或分層的變更要寫 `ADR-NNN`。真的不需要時加 `--no-issue "原因"`／`--no-adr "原因"`，原因留在 commit 裡。發版前 `release preflight` 會列出漏掉的 commit。

## 2. 版本：平常累積，發布時才升版

- **平常**：每次 commit 只新增一個片段檔到 `changelog.d/`，版本號不變，避免版本號因頻繁 commit 而膨脹。
- **發布**（交付、里程碑，或使用者說要出版本）。升版幅度預設 auto：有 Added 就 minor，否則 patch；要大改版時加 `--bump major`。
  ```bash
  python3 scripts/agentctl.py release preflight
  python3 scripts/agentctl.py release prepare
  python3 scripts/agentctl.py release ship
  ```
  `preflight` 幾秒內列出所有快速檢查的問題（不跑測試、不升版）；`prepare` 等同 `finish --tag`；`ship` 預覽 prepare → push → publish，使用者同意推送與發布後加 `--yes`。
  `prepare` 先跑快速檢查，有 ❌ 就不跑測試；同一份程式碼已通過完整測試時沿用結果（`--no-cache` 強制重跑）。全部通過後才會：把 Unreleased 與 `changelog.d/` 的片段合併成 `## [X.Y.Z] - 日期`（片段檔在發版 commit 中刪除）、更新版本檔（`pyproject.toml` / `package.json` / `VERSION`）、做一個 `chore(release)` commit、建立本機 tag `vX.Y.Z`（不推送）。
- **框架在專案外（external 模式，SPEC-009）**：專案的 `scripts/agentctl.py` 依 `.agents/framework.lock` 的版本，從 `[framework] source` 取出母版的 tag `vX.Y.Z` 放進 `~/.cache/agentctl/X.Y.Z/`。所以母版發版後要推送 tag（`agentctl release push`），external 專案才取得到新版本；母版未發版的修改不會進到 external 專案的框架程式。

## 3. 主動提醒推送

符合任一條件時，Agent 必須**詢問**使用者是否 `git push`：
- 未推送 commit 數 ≥ `push_reminder_threshold`（預設 5）。
- 剛發布新版本（`finish --tag`）。
- 完成里程碑。
（使用者要結束對話時不必問：收尾本身就會推送，見 §4。）

## 4. 結束對話收尾 (Session Closeout)

使用者說「結束對話 / 收工 / 今天先這樣 / wrap up」時執行：

```bash
python3 scripts/agentctl.py closeout --agent <name> --model <model> \
  --goal "本次目標" --decisions "做了什麼、為什麼" --issues "錯誤與根因" --next "下一步" --note "一句話交接"
```

0. **執行前先全面更新所有 Markdown 文件**：README、ARCHITECTURE、specs、ADR / known-issues、PROJECT_RULES、TEMPLATE_FEEDBACK 與各說明檔，依這次實際的修改更新（清單見 `.agents/skills/session-closeout/SKILL.md` §1）。
1. 跑測試與 `code-review-guard`，失敗就停止並修復。
2. 更新入口檔與目錄樹，並列出這次沒有修改的文件供複查。
3. 在 `.agents/conversations/` 寫入這次對話的**逐字稿＋摘要**兩個檔案（去除個資、只存本機、不進 git）；摘要沒提供的欄位會留 TODO，**Agent 必須補完**。
4. 更新 `.agents/handoff/LATEST.md`。
5. 本機 commit，**推送到 GitHub**（目前分支的 upstream）。沒有 upstream 或推送失敗時，commit 留在本機並告訴使用者原因。

任務沒做完就要結束時，先執行 `agentctl task handoff TASK-NNN --done-items ... --todo-items ... --blockers ...`。

## 5. 溯源查詢

產生完整報告 `docs/architecture/AGENT_AUDIT_REPORT.md`（需要時才產生、不進 git；真正的紀錄是 git trailers 與任務卡）

```bash
python3 scripts/agentctl.py audit
```

某個 Agent 做過的事

```bash
python3 scripts/agentctl.py audit --agent claude-code
```

某個檔案被誰改過

```bash
python3 scripts/agentctl.py audit --file src/app/x.py
```

某個任務的所有 commit

```bash
git log --grep="Task: TASK-003"
```

找過去遇過的錯誤與根因

```bash
grep -rn "timeout" docs/known-issues .agents/conversations
```
