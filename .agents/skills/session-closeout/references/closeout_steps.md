# 收尾指令做了哪些事

> 從 `SKILL.md` 移出（SPEC-004 R4.3），內容未改。

步驟（開始前：`agentctl docs check` 有「必須修」的項目就不執行，先修好連結與索引）：
1. 執行 `[commands] test` 與 `code-review-guard`，失敗就停止（先修好再收尾）。
2. 更新入口檔、目錄樹、AST 依賴圖（`build_graph.py`）與 Graphify 知識圖譜（`graphify update .`，同步執行確保完成）。
3. **文件檢查**：列出這次（未 commit 的修改＋還沒推送的 commit）已更新的文件，以及**沒有修改**的文件。同時自動檢驗：
   - 若填寫了 `--issues`，檢查 `docs/known-issues/` 是否有新增/更新記錄；
   - 若填寫了架構決策 `--decisions` 或異動架構檔，檢查 `docs/adr/` 是否有新增/更新 ADR；
   - 若修改了程式碼，檢查 `changelog.d/` 是否有這次的片段（`agentctl commit` 會自動寫）。
   - 使用 `--strict-docs` 可強制阻斷缺漏。若發現漏改的文件，收尾完成後立刻補上，再 `agentctl commit --push`。
4. 在 `.agents/conversations/` 寫入兩個檔案（去除個資、只存本機、不進 git，專案結束可刪）：
   - `YYYY-MM-DD-HHMM-<agent>-transcript.md`：完整逐字稿（Claude Code 自動讀取；其他工具用 `--transcript <匯出檔>`）。
   - `YYYY-MM-DD-HHMM-<agent>-summary.md`：摘要（含目標、決策、錯誤根因、**使用者習慣與指示偏好沉澱**、下一步、變更檔案）。
   交接看板 `LATEST.md`（在 git）會記下目標、錯誤根因、下一步各一行，換電腦也看得到。
   之後依 `--habit` 分類寫入各去處，並列出略過與需要使用者決定的項目。
5. 更新 `.agents/handoff/LATEST.md`。
6. 本機 commit（若你只有一個進行中任務，只提交該任務範圍）。
7. **推送到 GitHub**（目前分支的 upstream，自動帶 `ALLOW_PUSH=1` 通過 pre-push hook）。
   - 沒有 upstream：不推送並說明；問使用者要推到哪個 repo，同意後 `ALLOW_PUSH=1 git push -u origin <分支>`。
   - 推送失敗（例如遠端有新的 commit）：commit 留在本機，把錯誤告訴使用者，**不要 force push**。
