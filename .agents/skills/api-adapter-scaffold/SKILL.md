---
name: api-adapter-scaffold
description: >-
  Scaffolds new external service adapters in src/<pkg>/adapters/<category>/ (LLM providers, search engines,
  messaging platforms) with pure parser functions, immutable DTOs, ProviderError wrapping,
  and offline fixture unit tests. Activate when integrating a new external API.
---

# API Adapter Scaffold — 外部服務防腐層與備援擴充器

> **可執行工具**：[`scripts/scaffold_adapter.py`](scripts/scaffold_adapter.py)

> **先跑產生指令**：新增一個資源（服務＋HTTP 路由＋MCP 工具＋網頁呼叫＋測試）用 `python3 scripts/agentctl.py resource new <名稱>`；串接外部服務用下面的 `scaffold_adapter.py`。產生後只寫業務規則（RULE-WEB-040）。

當需要串接新的外部 API（新模型供應商、新搜尋引擎、新通訊管道）時，執行 `scaffold_adapter.py` 一鍵產生符合 **SOLID 開放封閉原則 (OCP)**、**里氏替換原則 (LSP)** 與 **離線樣本測試** 的標準結構。

---

## 1. 自動調用 Python 工具 (`scaffold_adapter.py`)

一鍵產生 src/<pkg>/adapters/<category>/<name>_adapter.py + tests/fixtures/<name>_sample.json + tests/test_<name>_adapter.py

```bash
python3 .agents/skills/api-adapter-scaffold/scripts/scaffold_adapter.py \
  --category search \
  --name brave_search
```

**需要登入的網站**（SPEC-015）：加 `--with browser`，產生 `adapters/browser/<name>_session.py`（一般 Chrome 啟動參數、登入 cookie 判斷 ready／expired／missing、驗證後才取代登入狀態、驗證頁連續兩次通過、CDP 逾時）、`<name>_selectors.py`（選擇器集中一處）與離線測試 `tests/test_<name>_session.py`。登入資料夾與除錯埠在 config 層決定（例如 `DATA_DIR/browser/<name>`）。

```bash
python3 .agents/skills/api-adapter-scaffold/scripts/scaffold_adapter.py --name portal --with browser
```

## 相關規範（需要時才讀）

- 做網頁、API、MCP 或資料庫時：[`docs/standards/web/fastapi_mcp.md`](../../../docs/standards/web/fastapi_mcp.md)
- 使用者要網頁或接 Open WebUI／Ollama 時（先確認需求）：[`docs/standards/LOCAL_AI_ENVIRONMENT.md`](../../../docs/standards/LOCAL_AI_ENVIRONMENT.md)
- 網頁或 API 要給其他裝置或其他人用時：[`docs/standards/architecture/access_modes.md`](../../../docs/standards/architecture/access_modes.md)
- 新增或修改一種資料的 CRUD 時：[`docs/standards/coding/crud.md`](../../../docs/standards/coding/crud.md)
- 串接外部 API、非官方套件時：[`docs/standards/coding/external_services.md`](../../../docs/standards/coding/external_services.md)
- 用 Playwright 操作需要登入的網站時：[`docs/standards/coding/browser_automation.md`](../../../docs/standards/coding/browser_automation.md)
