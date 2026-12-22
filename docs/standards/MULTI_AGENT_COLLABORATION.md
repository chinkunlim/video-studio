# Agent 輪流接力協作規範 (Sequential Multi-Agent Handoff)

> **何時讀**：開始新對話、接手或交接任務、收工時（由 `session-closeout` skill 載入）。只支援 Claude Code 與 Antigravity（ADR-007）；同一時間只有一個 Agent 修改程式，不同 Agent 或同一個 Agent 的不同對話**輪流**接手。

## 規則

- **RULE-COLLAB-001**：任務卡狀態只能經 `agentctl task` 修改，commit 一律用 `agentctl commit`，讓交接看板與任務卡保持一致；`agentctl check` 會比對兩者。[檢查：scan:records]
- **RULE-COLLAB-002**：開工先執行 `agentctl status --brief`（Claude Code 由 SessionStart hook 自動帶入），再讀 `PROJECT_RULES.md`；`TEMPLATE_FEEDBACK.md` 等長文件只用 `agentctl docs show <編號>` 讀需要的那一節。[人工]
- **RULE-COLLAB-003**：規劃、實作、驗證分開進行（新對話或子代理），每個階段只載入需要的規範；交接只靠任務卡、規格編號（R／S）與計畫檔，不靠前一段對話的記憶。[人工]
- **RULE-COLLAB-004**：找程式先用 `graphify query` 或 grep 定位，再只讀需要的行；不把超過 500 行的檔案整份讀進對話。[人工]
- **RULE-COLLAB-005**：依工作規模選模型與推理強度：`feature` 用一般強度；`module` 的規格與計畫、`system` 的設計與審查用最強模型與高推理強度；大範圍搜尋、唯讀掃描、整理 log 交給子代理或較便宜的模型，只回報結論。母版只給建議，不替使用者切換模型。[人工]
- **RULE-COLLAB-006**：審查報告、掃描結果、計畫等長內容寫進 `docs/` 或 `DATA_DIR/reports/`，對話中只回結論、數字與檔案連結。[人工]
- **RULE-COLLAB-007**：能做成指令的工作（檢查、產生檔案、改狀態、量測）寫成 `agentctl` 子指令或 skill 的 `scripts/`，`SKILL.md` 只寫何時用、執行哪個指令、怎麼讀結果；指令失敗時輸出規則編號、位置、修正方式與下一步。[人工]
- **RULE-COLLAB-008**：開發途中用 `agentctl check --changed`（只查改到的檔案）與 `--tests`（程式沒變就沿用快取）；commit 前、`finish` 與 CI 一律跑完整檢查，不用快取。[人工]
- **RULE-COLLAB-009**：樣板程式（新專案、HTTP＋MCP＋網頁入口、adapter、測試骨架、規格與計畫範本）先用產生指令建立（`new_project`、`api-adapter-scaffold`），Agent 只寫業務邏輯。[人工]
- **RULE-COLLAB-010**：實作階段以未通過的驗收場景與失敗測試的輸出為依據；需要釐清時用 `agentctl docs show SPEC-NNN Sx` 只讀那一段，不重讀整份規格。[人工]
- **RULE-COLLAB-011**：設定與驗證一律做成指令並附 `--dry-run`（或預設預覽、`--yes` 才執行），先讓使用者看到會改什麼；例：`agentctl scale set`、`sync --prune`、`update --dry-run`、`release`。[人工]
- **RULE-COLLAB-012**：多個 Agent 共用同一個資料夾時，收工只提交自己的檔案（`agentctl commit --task TASK-NNN` 或 `--paths`），別人未完成的修改不提交也不還原。[人工]
- **RULE-COLLAB-013**：同一時間只有一個 AI 寫程式；要平行開發就各用一個 git worktree（各自的分支），合併前經使用者同意。[人工]
- **RULE-COLLAB-014**：開工先看 graphify 圖譜是否比最新 commit 舊（`agentctl status --brief` 會提示），舊了先 `graphify update .` 再用它查程式。[檢查：status:graph]
- **RULE-COLLAB-015**：專案的 MCP 伺服器只寫在 `.agents/mcp_config.json`（Antigravity 讀它），Claude Code 的 `.mcp.json` 由 `agentctl sync` 產生，不手改。[檢查：sync:mcp]
- **RULE-COLLAB-016**：新專案的 DATA_DIR、憑證資料夾與 HTTP 埠號以新專案的名稱命名，不沿用舊專案；`agentctl doctor` 比對已登記的其他專案，重複就警告。[檢查：doctor:peers]

## 1. 單一規則來源

| 角色 | 檔案 | 維護方式 |
|---|---|---|
| 規則與設定（唯一來源） | `AGENTS.md`、`.agents/project.toml`、`docs/standards/` | 手動修改，`agentctl docs lint` 檢查 |
| Claude Code 入口 | `CLAUDE.md`（`@AGENTS.md`）、`.claude/skills/`、`.claude/settings.json`（開工 hook）、`[context.paths]` 資料夾內的 `CLAUDE.md` | `agentctl sync` 自動產生 |
| Antigravity 入口 | `GEMINI.md`（規則段落、skills 索引、依路徑載入的對照） | `agentctl sync` 自動產生 |

規則只改 `AGENTS.md` 或 `docs/standards/`，再執行 `agentctl sync`。不再支援的工具入口檔（Copilot、Cursor、Windsurf）用 `agentctl sync --prune --dry-run` 列出，確認後加 `--yes` 刪除。

## 2. 開工

```bash
python3 scripts/agentctl.py status --brief
```

只印 20 行內：分支、未提交檔案數、進行中任務、上次的下一步。需要完整看板與交接紀錄時用 `agentctl status`。接著：

- 有 `handed_off` 任務 → 讀它的 TODO 與 blockers，再 `agentctl task claim TASK-NNN --agent <你>`。
- 開始新工作 → `agentctl task create "標題" --paths src/... --agent <你>`（`paths` 是給下一位 Agent 的提示，不是鎖）。
- 除錯前先查歷史：`grep -rn "<關鍵字>" docs/known-issues .agents/conversations`（後者只在本機）。

## 3. 任務狀態

```mermaid
stateDiagram-v2
    [*] --> open: create
    [*] --> in_progress: create --agent X
    open --> in_progress: claim --agent X
    in_progress --> handed_off: handoff (done / todo / blockers)
    handed_off --> in_progress: claim --agent Y
    in_progress --> done: done --summary
```

- `claim` 會拒絕接手 `done` 或「別人仍在 `in_progress`」的任務；確定上一位已離開時加 `--force`（會記錄在 history）。

## 4. 交接、並行安全與跨會話驗收（Handoff & Cross-Review）

- **共用工作區並行防誤殺**：
  - Git `pre-commit` hook 執行 `review_guard.py --staged`，只阻擋本次要提交（staged）檔案中的問題。
  - `closeout` 會比對工作區未提交檔案與其他 Agent 處於 `in_progress` 的任務卡；若發現他人進行中檔案衝突將自動停下，需加 `--paths <自己的檔案>` 精準提交（或 `--force-all` 明確接手）。
  - 本機有已 commit 但未推上的進度時，`agentctl commit --push` 可直接完成推送。
- **跨會話實機驗收清單 (`TASK-NNN-checklist.md`)**：對需人工實機操作驗證的修復，建立時加上 `--checklist`（或執行 `agentctl task checklist TASK-NNN`），記錄驗證步驟、預期 log 關鍵字與「不可修改之使用者決定」。
- **多 Agent 交叉審查回報三欄**：查證者須以 `git show` / 實際 log / 字元比對獨立驗証，嚴格區分「**已證實**／**推測**／**錯誤**」回報，不可只複述前任說詞。

```bash
python3 scripts/agentctl.py task handoff TASK-001 --agent claude-code --to cursor \
  --done-items "完成 service 層與單元測試" \
  --todo-items "UI 錯誤提示尚未做" \
  --blockers "手機版寬度下徽章會折行，待確認設計"
```

```bash
python3 scripts/agentctl.py task create "修復實機渲染流程" --agent claude-code --checklist
```

## 5. 收尾（使用者說「結束對話 / 收工」）

先**全面更新所有 Markdown 文件**（README、CHANGELOG、ARCHITECTURE、specs、ADR / known-issues、PROJECT_RULES …，清單見 `session-closeout` skill §1），再執行收尾；收尾會 commit 並**推送到 GitHub**（`--no-push` 只留在本機）。

```bash
python3 scripts/agentctl.py closeout --agent <你> --model <模型> \
  --goal "..." --decisions "..." --issues "錯誤 → 根因 → 修正" --next "..."
```

在 `.agents/conversations/` 產生這次對話的兩個檔案（**只存本機、不進 git**，專案結束後可用 `python3 scripts/agentctl.py conversations prune --before <日期>` 刪除）：

- `…-transcript.md`：完整逐字稿（去除金鑰、密碼、email）。Claude Code 自動讀取；其他工具用 `--transcript <匯出檔>`。
- `…-summary.md`：摘要，**補完所有 TODO 欄位**：

- **目標**：這次要完成什麼。
- **做了什麼與決策**：改了哪些地方、為什麼這樣選（重大決策另寫 ADR）。
- **錯誤與根因**：遇到的錯誤訊息、根本原因、如何修正（會重複發生的另寫 known-issue）。
- **使用者習慣與回饋沉澱 (Habits & Directives)**：本次對話中提取的使用者操作偏好、高效率指示或工作流約定（寫入個人習慣庫與 `docs/TEMPLATE_FEEDBACK.md`）。
- **下一步**：下一位 Agent 從哪裡開始。

換電腦接手時看不到這些本機檔案，所以 `closeout` 會把目標、錯誤根因、下一步各一行寫進 `LATEST.md`（在 git）；值得長期保存的內容一律寫 ADR 或 known-issue。

**不靠記得收工的自動紀錄（SPEC-011）**：

- Claude Code 壓縮對話前（`PreCompact`）與結束時（`SessionEnd`），hook 自動執行 `agentctl conversations autosave`：保存逐字稿（遮蔽秘密）、WIP 快照（未提交檔案依任務卡分組，放在 git 資料夾，不進版本），並把摘要寫進 `docs/history/`（進 git，換電腦也看得到）。Antigravity 沒有這類 hook：開工時 `status --brief` 會顯示「上一次對話沒有收尾」。
- 同一個資料夾有其他 Agent 進行中的任務卡時，`agentctl commit` 不會提交那些檔案；用 `--paths` 只提交自己的，確認接手才加 `--force-all`。
- 平行工作（不同分支或 worktree）合併後：`agentctl records check` 找重複編號，`records renumber <較新的檔案>` 改成空號。
- 專案結束或交給別人：`agentctl conversations bundle [--encrypt]` 在 `DATA_DIR/handover/` 產生交接包（摘要索引、時間軸、ADR／ISSUE／SPEC 索引、逐字稿）。

## 6. 文件命名規則

| 檔名 | 用途 |
|---|---|
| `README.md` | 只有專案根目錄一份 |
| `<主題>.md`（全大寫，如 `KNOWN_ISSUES.md`、`DECISIONS.md`） | 該資料夾的說明與總表 |
| `_TEMPLATE.md` | 新增紀錄時照著寫的範本（`tracker_cli.py` 會自動套用 ADR / ISSUE 的範本） |
| `NNN-<slug>.md` | ADR、known-issue、spec 的實際紀錄 |
| `YYYY-MM-DD-HHMM-<agent>-{transcript,summary}.md` | 對話紀錄（只在 `.agents/conversations/`，不進 git） |
| `docs/history/<日期>-<agent>-<session>.md` | 對話摘要（自動寫入，進 git；`INDEX.md` 是總表） |

## 7. 溯源三條線

| 想知道 | 看哪裡 |
|---|---|
| 某個 commit 是誰、哪個模型、哪個任務做的 | Git trailers：`git log --format=%B` / `agentctl audit` |
| 某次對話做了什麼、為什麼、踩了什麼坑 | `docs/history/INDEX.md`（摘要，進 git）；細節看本機 `.agents/conversations/`（逐字稿）或交接包 |
| 任務從建立到完成的經手過程 | `.agents/tasks/TASK-NNN-*.json` 的 `history` |

## 8. 和 AI 對話的方法（參考，不是強制規則；來源：回饋 A5）

這些是實際有效的做法，使用者可以照用；Agent 收到這類要求時照做。

1. **先讓 AI 追問**：動工前只寫計畫、不改程式，讓 AI 一題一題追問需求，把模糊的地方問清楚。
2. **先出圖再改程式**：介面相關的先要原型（`frontend-design` 的原型關卡）。
3. **在截圖上圈出問題**：回饋具體到哪個按鈕、哪個間距。
4. **請 AI 換角色批判**：例如「如果你是心理學家＋設計師，這個畫面有什麼問題」，讓它自己挑毛病。
5. **一個 AI 寫計畫，另一個執行**：把執行紀錄貼回寫計畫的那個，逐條核對。
6. **別的 AI 的報告要交叉核對**：使用者轉貼其他 Agent 的審查報告時，逐條對照程式碼驗證，不照單全收。
7. **對話太長就換新對話**：先產生交接內容（目前狀態、下一步、注意事項），再在新對話開工（`agentctl closeout` 會寫好交接）。
8. **逐段回應引用的內容**：使用者一則訊息引用好幾段時，每段都說明做了什麼、寫進哪裡。
9. **中途加的要求不能漏**：工作途中使用者補的要求，當場加進工作清單，做完逐條交代。
10. **奇怪的修法要追問根因**：例如用填色蓋住版面空隙，應該找出真正的原因再修。

