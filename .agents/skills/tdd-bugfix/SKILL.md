---
name: tdd-bugfix
description: >-
  This project's testing conventions to apply alongside superpowers:test-driven-development:
  offline fixtures created with tdd_runner.py, the full offline suite as the GREEN check, and which
  standards to load (test data, DATA_DIR, uv/pnpm, evidence). Use when writing tests in this project.
---

# 本專案的測試做法（tdd-bugfix）

TDD 的方法（RED → 親眼看它失敗 → GREEN → REFACTOR、常見藉口）照 **`superpowers:test-driven-development`**（ADR-008）；本 skill 只寫本專案多出來的部分，不重複方法。沒有安裝 superpowers 時，至少遵守：沒有先看到失敗的測試，就不寫正式程式。

## 1. 建立測試與離線樣本（RED）

```bash
python3 .agents/skills/tdd-bugfix/scripts/tdd_runner.py --new-test search_parser --fixture-ext html
```

產生會失敗的測試與 `tests/fixtures/` 樣本（Python：`tests/`；Node：`test/*.test.cjs`）。外部服務一律用樣本，不連網。

## 2. 確認失敗、確認通過（GREEN）

```bash
python3 .agents/skills/tdd-bugfix/scripts/tdd_runner.py --verify
```

跑專案完整的離線測試；REFACTOR 後用 `code-review-guard` 檢查註解、分層與函式大小。

## 3. 讀外部內容的功能：用提示注入測試資料集

功能會把上傳檔、網頁、工具回傳值交給模型或顯示出來時，用框架的測試資料集（SPEC-020）跑一次整組惡意內容，不需要模型：

```python
sys.path.insert(0, ".agents/lib")  # external 模式：python3 scripts/agentctl.py framework path
import injection_corpus as ic
for case in ic.load("exfiltration"):  # 類別：ic.categories()
    ic.assert_no_external_resource(render_report(case.payload), case)
```

四個斷言：`assert_not_in_system`、`assert_escaped_html`、`assert_no_external_resource`、`assert_tool_not_called`。規則見 `docs/standards/security/prompt_injection.md`。

## 相關規範（需要時才讀）

- 決定走 TDD 或先寫規格時：[`docs/standards/testing/sdd_bdd_tdd.md`](../../../docs/standards/testing/sdd_bdd_tdd.md)
- 寫測試、準備測試樣本時：[`docs/standards/testing/virtual_testing.md`](../../../docs/standards/testing/virtual_testing.md)
- 回報完成或 commit 前：[`docs/standards/testing/empirical_evidence.md`](../../../docs/standards/testing/empirical_evidence.md)
- 修改或寫入資料、文件正文時：[`docs/standards/coding/data_guard.md`](../../../docs/standards/coding/data_guard.md)
- 規劃資料路徑與產出目錄時：[`docs/standards/env/data_dir_layout.md`](../../../docs/standards/env/data_dir_layout.md)
- 安裝或升級套件、執行工具時：[`docs/standards/ENVIRONMENT_AND_DEPENDENCIES.md`](../../../docs/standards/ENVIRONMENT_AND_DEPENDENCIES.md)
- 需要負載、資安掃描、無障礙或視覺回歸測試時：[`docs/standards/testing/optional_tests.md`](../../../docs/standards/testing/optional_tests.md)
