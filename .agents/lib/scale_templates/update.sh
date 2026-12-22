#!/usr/bin/env bash
# =============================================================================
# update.sh — 一鍵更新 {name}（核心規則 RULE-CORE-014 的「更新」）
#
# 可以重跑；不覆蓋 .env、~/.config/{name}/ 與 DATA_DIR 的任何檔案。步驟：
#   1. 檢查：工作目錄沒有未提交的修改（有就停下，不動任何東西）
#   2. 停止服務：有 scripts/service.sh 就執行 `scripts/service.sh stop`
#   3. 備份：DATA_DIR 打包到 DATA_DIR/backups/<時間>.tar.gz（不含舊備份）
#   4. 更新程式：預設切到最新的 v* 版本標籤；--branch 改成 `git pull --ff-only`；--to vX.Y.Z 指定版本
#   5. 依鎖定檔安裝依賴：uv sync --locked、pnpm install --frozen-lockfile
#   6. 資料遷移：有 alembic.ini 就 `alembic upgrade head`；有 scripts/migrate.py 就執行它
#   7. 啟動服務：有 scripts/service.sh 就執行 `scripts/service.sh start`
#
# 用法：
#   ./update.sh --dry-run          # 只列出會做什麼
#   ./update.sh                    # 更新到最新版本標籤
#   ./update.sh --to v1.2.0        # 更新（或退回）到指定版本
#   ./update.sh --branch           # 開發中的 repo：git pull --ff-only
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")"

DRY=0 MODE=tag TARGET=""
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1 ;;
    --branch) MODE=branch ;;
    --to) shift; TARGET="${1:-}" ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "❌ 不認得的參數：$1（--help 看用法）"; exit 2 ;;
  esac
  shift
done

step() { echo "▶ $*"; }
run() { if [ "$DRY" = 1 ]; then echo "  (dry-run) $*"; else "$@"; fi; }

step "1. 檢查工作目錄"
if [ -n "$(git status --porcelain)" ]; then
  if [ "$DRY" = 1 ]; then
    echo "  ⚠️ 有未提交的修改：真正執行時會在這裡停下"
  else
    echo "❌ 有未提交的修改，先 commit 或收起來再更新（沒有改動任何檔案）。"
    exit 1
  fi
fi

step "2. 停止服務"
[ -x scripts/service.sh ] && run scripts/service.sh stop || echo "  （沒有 scripts/service.sh，略過）"

step "3. 備份 DATA_DIR"
DATA_DIR=""
[ -f .env ] && DATA_DIR="$(sed -n 's/^DATA_DIR=//p' .env | tail -1 | tr -d "\"'")" || true
DATA_DIR="${DATA_DIR/#\~/$HOME}"
if [ -n "$DATA_DIR" ] && [ -d "$DATA_DIR" ]; then
  STAMP="$(date +%Y%m%d-%H%M%S)"
  run mkdir -p "$DATA_DIR/backups"
  run tar -czf "$DATA_DIR/backups/$STAMP.tar.gz" --exclude ./backups -C "$DATA_DIR" .
  echo "  備份：$DATA_DIR/backups/$STAMP.tar.gz"
else
  echo "  （.env 沒有設定 DATA_DIR 或資料夾不存在，略過）"
fi

step "4. 更新程式"
if [ "$MODE" = branch ]; then
  run git pull --ff-only
else
  run git fetch --tags --quiet
  if [ -z "$TARGET" ]; then
    TARGET="$(git tag --list 'v*' --sort=-v:refname | head -1)"
  fi
  if [ -z "$TARGET" ]; then
    echo "❌ 找不到 v* 版本標籤；開發中的 repo 請用 --branch。"
    exit 1
  fi
  run git -c advice.detachedHead=false checkout --quiet "$TARGET"
  echo "  版本：$TARGET"
fi

step "5. 安裝依賴（依鎖定檔）"
[ -f uv.lock ] && run uv sync --locked
[ -f pnpm-lock.yaml ] && run pnpm install --frozen-lockfile
true

step "6. 資料遷移"
[ -f alembic.ini ] && run uv run alembic upgrade head
[ -f scripts/migrate.py ] && run uv run python scripts/migrate.py
true

step "7. 啟動服務"
[ -x scripts/service.sh ] && run scripts/service.sh start || echo "  （沒有 scripts/service.sh，略過）"

echo "✅ 更新完成$([ "$DRY" = 1 ] && echo '（dry-run，沒有改動任何東西）')"
