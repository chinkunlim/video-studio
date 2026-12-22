# 每一批的步驟

> 從 `SKILL.md` 移出（SPEC-004 R4.3），內容未改。

1. **先搬移，單獨一個 commit，內容不改**：git 一定會記成改名，`git log --follow` 與 blame 追得到舊歷史。pre-commit 只對「從 legacy/ 原樣搬入」的檔案暫時放行註解、大小、分層與 print 問題（秘密與禁用套件仍會擋）。一批只搬少量檔案，因為下一個 commit 必須全部整理好：

```bash
git mv legacy/舊路徑/檔案.py src/<pkg>/<layer>/新檔名.py
```

```bash
python3 scripts/agentctl.py commit --bump none -m "refactor(migration): move 檔案.py from legacy"
```

2. **依新規範修改**（一次一個檔案，改完就測）：
   - 檔案開頭用途說明；每個函數/類別說明；每個參數 `Args:`（JS `@param`）；回傳值。
   - Python 型別完整，`uv run mypy` 通過。
   - 放在正確的層；環境變數只在 `config` 讀，其他層改收參數；函式過長就拆。
   - `print` 改模組 logger（只有 entrypoints 可 print），關鍵步驟、外部呼叫與例外補上 log（`coding/comments.md`）；金鑰移到 `.env`。
   - 依賴用 `uv add` / `pnpm add`，不用 pip / npm；本機服務綁 `127.0.0.1`。
   - 沿用或補寫測試（舊測試搬到 `tests/` 並改成新的 import 路徑）。
3. **驗證**：

```bash
python3 scripts/agentctl.py check
```

```bash
uv run python -m unittest discover -s tests -t . -b
```

4. **紀錄**：`MIGRATION.md` 檔案清單把這批的 `☐` 改成 `☑`；重要決策寫 ADR、發現的舊 bug 寫 known-issue（`adr-issue-tracker`）。
5. **提交並完成任務**：

```bash
python3 scripts/agentctl.py commit --agent <你的名字> --task TASK-NNN
```

```bash
python3 scripts/agentctl.py task done TASK-NNN --summary "搬移並整理 <內容>"
```

一批做不完就 `agentctl task handoff`，寫清楚已完成與待辦。
