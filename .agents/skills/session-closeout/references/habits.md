# 習慣分類（--habit）

> 從 `SKILL.md` 移出（SPEC-004 R4.3），內容未改。

**習慣分類（SPEC-003 R4.9）**：把這次對話中使用者的每個習慣、指示偏好與通用規則，分成一類傳給 `--habit`（可重複）：

| 類別 | 什麼時候用 | 寫到哪裡 |
|---|---|---|
| `project:<內容>` | 只適用本專案 | `docs/standards/PROJECT_RULES.md` |
| `template:<內容>` | 每個專案都要 | `docs/TEMPLATE_FEEDBACK.md`（編號 `TF-NNN`，狀態待決定） |
| `check:<內容>` | 能用程式檢查 | ROADMAP 開 `R-NN`（規則下沉），之後寫成 hook 或 check |
| `skill:<英文名稱>:<內容>` | 可重複的固定流程 | 草稿 `.agents/skill-drafts/<名稱>/`（不會被載入）；使用者同意後 `agentctl skill promote <名稱>` |
| `conflict:<內容>` | 和現有規則重複或衝突 | 只列在收尾報告，**請使用者決定**，不改既有規則 |

收尾指令會先用程式比對：已經記錄過的略過；和現有規則編號相近的改列為「請使用者決定」。每筆都會附上出處（對話日期與摘要檔）。
