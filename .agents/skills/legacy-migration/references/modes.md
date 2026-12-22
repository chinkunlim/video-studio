# 模式（Flask 專案：maintain／develop）

> 從 `SKILL.md` 移出（SPEC-004 R4.3），內容未改。

## 0. 模式（Flask 專案）

| 模式 | 什麼時候 | 規則 |
|---|---|---|
| `maintain`（預設） | 舊專案已完工，只需要維護 | 保留 Flask；結構、註解、型別、測試、依賴仍須符合新規範 |
| `develop` | 舊專案要繼續開發 | Flask 全部改寫成 FastAPI（對照表：[`FLASK_TO_FASTAPI.md`](../FLASK_TO_FASTAPI.md)）；`import flask` 會被擋下 |

維護模式的專案之後要繼續開發時，先切換再接手改寫任務：

```bash
python3 scripts/agentctl.py migration --develop
```

資料庫：舊的 SQLAlchemy 模型搬到 `src/<pkg>/adapters/db/`；舊的 Alembic / Flask-Migrate revision 搬到 `alembic/versions/`（保留 revision ID，刪除範例的 `greetings` revision 與模型）；`.db` 資料檔複製到 `DATA_DIR/db/`（專案資料夾之外，不進 git；見 MIGRATION.md §4.5）。完成後 `uv run alembic upgrade head && uv run alembic check` 必須通過。
