# 收尾前要檢查的文件

> 從 `SKILL.md` 移出（SPEC-004 R4.3），內容未改。

| 文件 | 檢查什麼 |
|---|---|
| `README.md`（以及 `web/WEB.md`、`gas/GAS.md`、`mobile/MOBILE.md`、`API.md` 等說明檔） | 安裝步驟、指令、功能清單、資料夾說明、範例是否和現在的程式一致 |
| `changelog.d/` | 片段是否涵蓋這次所有使用者看得到的修改（`agentctl commit` 每次只寫一行標題；要補充就新增片段，不要改 `CHANGELOG.md`） |
| `docs/architecture/ARCHITECTURE.md` | 元件、資料流、分層、外部服務有沒有變 |
| `docs/specs/` | 需求或 API 規格有沒有改；新功能要有規格 |
| `docs/adr/`、`docs/known-issues/` | 這次的架構取捨、錯誤根因是否都已記錄（用 `adr-issue-tracker`），總表是否更新 |
| 使用者這次說的習慣與規則 | 不要手寫：分類後交給收尾指令的 `--habit`（見下方「習慣分類」） |
| `AGENTS.md` 中由專案維護的段落（Agent 分工等） | 是否仍然正確（規則段落、SKILLS、目錄樹由工具產生） |
| 其他 `docs/**/*.md`（`INTEGRATIONS.md`、`migration/MIGRATION.md` …） | 是否仍然正確 |

不需要手動改的（由工具產生或由母版更新）：`CLAUDE.md`、`GEMINI.md`、`.github/copilot-instructions.md`、`.cursor/`、`.windsurf/`、`docs/architecture/PROJECT_TREE.md`、`.agents/handoff/LATEST.md`、`docs/standards/` 的通用規範、`.agents/skills/`。
