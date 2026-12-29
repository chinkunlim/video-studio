# ROADMAP — video-studio

> 編號固定不重用：需求 `R-NN`、待辦 `#NN`。項目不刪除，只改狀態；放棄或被取代要寫原因。
> 狀態：`待辦`／`進行中`／`待你測試`／`完成`／`放棄`／`被取代`（放棄與被取代要在備註寫原因或取代它的編號）。
> Agent 每完成一步就更新狀態；`agentctl status --brief` 開工時會顯示進行中與待你測試的項目。
> 類別「核心」的項目沒有結束前，`agentctl finish` 列為未完成。

| 編號 | 類別 | 項目 | 狀態 | 來源 | 備註 |
|---|---|---|---|---|---|
| R-01 | 維運 | 更新到 v3.17.0 後 agentctl check 未通過（專案自己的程式）：code-review-guard：🚨 [CRITICAL] src/video_studio/adapters/openwebui_runner.py:L89 ➔ [Config] `adapters` 層不可自己呼叫 load_config()：由 entrypoints 載入後以參數傳入 AppConfig。 [RULE-SEC-006]（共 143 項） | 被取代 | update_all v3.17.0 | 被 R-02 取代（update_all v3.21.0） |
| R-02 | 維運 | 更新到 v3.21.0 後 agentctl check 未通過（專案自己的程式）：code-review-guard：🚨 [CRITICAL] src/video_studio/adapters/openwebui_runner.py:L89 ➔ [Config] `adapters` 層不可自己呼叫 load_config()：由 entrypoints 載入後以參數傳入 AppConfig。 [RULE-SEC-006]（共 157 項） | 被取代 | update_all v3.21.0 | 被 R-03 取代（update_all v3.26.1） |
| R-03 | 維運 | 更新到 v3.26.1 後 agentctl check 未通過（專案自己的程式）：code-review-guard：🚨 [CRITICAL] src/video_studio/adapters/openwebui_runner.py:L89 ➔ [Config] `adapters` 層不可自己呼叫 load_config()：由 entrypoints 載入後以參數傳入 AppConfig。 [RULE-SEC-006]（共 157 項）；kickoff：❌ kickoff：還沒有啟動計畫（RULE-CORE-016）。執行 python3 scripts/agentctl.py plan "<專案名> 啟動計畫" --kickoff，從全部角色寫現況診斷與要求，再請使用者確認 | 被取代 | update_all v3.26.1 | 被 R-04 取代（update_all v3.26.3） |
| R-04 | 維運 | 更新到 v3.26.3 後 agentctl check 未通過（專案自己的程式）：code-review-guard：🚨 [CRITICAL] src/video_studio/adapters/openwebui_runner.py:L89 ➔ [Config] `adapters` 層不可自己呼叫 load_config：由 entrypoints 載入後以參數傳入 AppConfig。 [RULE-SEC-006]（共 157 項）；kickoff：❌ kickoff：還沒有啟動計畫（RULE-CORE-016）。執行 python3 scripts/agentctl.py plan "<專案名> 啟動計畫" --kickoff，從全部角色寫現況診斷與要求，再請使用者確認 | 被取代 | update_all v3.26.3 | 被 R-05 取代（update_all v3.26.4） |
| R-05 | 維運 | 更新到 v3.26.4 後 agentctl check 未通過（專案自己的程式）：code-review-guard：🚨 [CRITICAL] src/video_studio/adapters/openwebui_runner.py:L89 ➔ [Config] `adapters` 層不可自己呼叫 load_config：由 entrypoints 載入後以參數傳入 AppConfig。 [RULE-SEC-006]（共 158 項）；kickoff：❌ kickoff：還沒有啟動計畫（RULE-CORE-016）。執行 python3 scripts/agentctl.py plan "<專案名> 啟動計畫" --kickoff，從全部角色寫現況診斷與要求，再請使用者確認 | 待辦 | update_all v3.26.4 | |

## 待辦（#NN）

> 比需求小的工作項目。完成後改狀態，不刪除。

| 編號 | 項目 | 狀態 | 關聯 | 備註 |
|---|---|---|---|---|

## 待你測試

（需要使用者親自驗收的項目列在這裡，驗收後把上表狀態改成 `完成`。）
