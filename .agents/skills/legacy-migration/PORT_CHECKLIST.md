# 整合或退役舊專案的移植清單（SPEC-003 R4.8）

> 把一個舊專案併進新專案、或讓它退役之前，逐項確認。每一項都要有「搬到哪裡」或「不搬的原因」，寫進 `docs/migration/MIGRATION.md`。

| # | 項目 | 要確認的事 | 搬到哪裡 / 怎麼處理 |
|---|---|---|---|
| 1 | 程式 | 每個模組都有去處；沒有人呼叫的程式列為「不搬」並寫原因 | `src/<pkg>/<layer>/` |
| 2 | 測試 | 舊測試全部搬過來並能執行；數量只增不減（刪除要寫 `Reason:` 與 `Refs:`） | `tests/` |
| 3 | fixtures | 樣本檔去除金鑰與個資、單檔 ≤ 1 MB | `tests/fixtures/` |
| 4 | logger 名稱 | 舊的 logger 名稱與 log 格式；監看或 grep 舊名稱的腳本要一起改 | `logging.getLogger(__name__)` |
| 5 | 編號前綴 | 舊專案的 ADR／ISSUE／SPEC／任務編號：重新編號，並在新紀錄寫「原編號」 | 對照表（第 10 項） |
| 6 | 三個入口 | 舊的 CLI、HTTP、MCP（或排程）入口都有對應的新入口，參數與回傳相容 | `entrypoints/` |
| 7 | 鎖與背景工作 | 檔案鎖、程序鎖、排程、佇列：同一時間只能有一份在跑，退役的那邊要先停 | 單一排程器（R5.3） |
| 8 | 設定 | `.env` 的鍵名、預設值、憑證檔位置；舊鍵名在過渡期仍可讀並提示改名 | `config/`、`~/.config/<專案>/` |
| 9 | 資料 | DATA_DIR 的檔案與資料庫：先備份，再遷移，遷移可重跑 | `update.sh` 的遷移步驟 |
| 10 | ADR／ISSUE 對照表 | 舊紀錄的編號 → 新紀錄的編號；被取代的決策標 `Superseded by` | `docs/migration/MIGRATION.md` |

完成後執行 `python3 scripts/agentctl.py docs check` 與 `agentctl migration --verify`。
