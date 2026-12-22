# 依賴批次與最後收尾

> 從 `SKILL.md` 移出（SPEC-004 R4.3），內容未改。

## 3. 依賴批次（通常是第一批）

- 依 `MIGRATION.md` §4 的指令把依賴加進 `pyproject.toml` / `package.json`，確認版本後刪除 `legacy/` 裡的 `requirements.txt`、`package-lock.json` 等。
- 舊 `.env.example` 的變數名稱加到新的 `.env.example`；舊 `Brewfile` 合併到根目錄 `Brewfile`。

## 4. 最後收尾

- 整合或退役舊專案時，逐項完成 [`PORT_CHECKLIST.md`](../PORT_CHECKLIST.md)（程式、測試、fixtures、logger 名稱、編號前綴、三個入口、鎖與背景工作、設定、資料、ADR／ISSUE 對照表）。

1. 確認 `legacy/` 只剩不需要的檔案，刪除：

```bash
git rm -r legacy
```

2. 刪除模板的範例程式（greeting），改寫 `README.md`、`docs/architecture/ARCHITECTURE.md`，主要功能補 `docs/specs/`。
3. 驗收（全部 ✅ 才算完成）：

```bash
python3 scripts/agentctl.py migration --verify
```

4. `agentctl closeout`，在對話摘要與交接看板寫下遷移完成。
