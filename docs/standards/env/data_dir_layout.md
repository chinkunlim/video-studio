# DATA_DIR 資料目錄劃分與版本管理 (DATA_DIR Layout & Versioning)

> **何時讀**：規劃檔案產出路徑、重組資料目錄、設計批次流程時（由 `tdd-bugfix` skill 載入）。「資料和程式分開」是核心規則 `RULE-CORE-006`。


## 規則

- **RULE-ENV-001**：`DATA_DIR` 預設為相對路徑 `../../projects-data/<專案>`（從專案資料夾算起），外接硬碟時寫絕對路徑；標準結構見下方。[人工]
- **RULE-ENV-002**：程式只透過 config 取得路徑（`AppConfig.data_dir`、`input_dir`、`output_dir`、`needs_review_dir`、`state_dir`、`logs_dir`），其他層收參數；禁止寫死 `data/...` 或絕對路徑。[人工]
- **RULE-ENV-003**：專案內只放程式、文件和小型去識別化樣本（`tests/fixtures/`、`evals/cases/`，每個 ≤ 1 MB）；pre-commit 擋 PDF、EPUB、壓縮檔、影音、資料庫與超過 10 MB 的檔案（文件型專案可設 `[quality] block_data_files = false`）。[檢查：pre-commit:data_files]
- **RULE-ENV-004**：批次處理中單一項目失敗或信心不足時寫入 `needs_review/`（附原因）並繼續下一個，不中斷整批。[人工]
- **RULE-ENV-005**：處理流程不修改 `input/` 的原始檔，產出一律寫到 `output/`。[人工]
- **RULE-ENV-006**：正式交付放 `output/releases/`，中繼產物放 `output/modules/`，測試與重跑的歷史版本移到 `releases/archive/`。[人工]

---

## 2. 使用者導向目錄劃分與多版本隔離

為防止多次執行、測試與批次重跑導致產出混淆，`DATA_DIR` 應遵守以下目錄劃分原則：

```text
DATA_DIR/
├── input/                  # 原始輸入檔案（處理過程嚴格唯讀）
├── output/                 # 產出交付目錄
│   ├── releases/           # 終端正式交付產物（如合併成果檔、報表或發布包）
│   │   ├── <專案>_latest.<ext> # 符號連結或最新檔案副本
│   │   └── archive/        # 歷史輪次測試與歷史版本存放處（如 v01, v02, run-YYYYMMDD）
│   └── modules/            # 分模組/子任務之中繼處理產物
├── needs_review/           # 批次失敗或需人工審核之隔離區（附帶失敗原因說明）
├── state/                  # 斷點續傳進度、雜湊快照、快取紀錄
├── db/                     # SQLite 資料庫檔案 (app.db)
└── logs/                   # 系統執行紀錄 (app.log, errors.log)
```

1. **子模組產物與正式交付物隔離**：中間處理過程放在模組/子任務專屬資料夾，使用者最終需要的全量成果集中在 `releases/`。
2. **多版本歷史歸檔**：測試或重複執行產生的歷史檔案一律移至 `releases/archive/`，避免頂層目錄被大量歷史版本淹沒。
