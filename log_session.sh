#!/usr/bin/env bash
# log_session.sh — 制作ログ記録スクリプト
# 使い方:
#   ./log_session.sh start  — ログ記録を開始
#   ./log_session.sh stop   — ログ記録を終了
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_DIR="$SCRIPT_DIR/logs"

# .gitignore に logs/ を追加
GITIGNORE="$SCRIPT_DIR/.gitignore"
touch "$GITIGNORE"
if ! grep -qxF "logs/" "$GITIGNORE" 2>/dev/null; then
  echo "logs/" >> "$GITIGNORE"
  echo "[INFO] .gitignore に logs/ を追加しました。"
fi

ACTION="${1:-}"

case "$ACTION" in
  start)
    mkdir -p "$LOG_DIR"
    TIMESTAMP=$(date +%Y%m%d_%H%M%S)
    LOG_FILE="$LOG_DIR/${TIMESTAMP}_session.txt"
    echo "[INFO] ログ記録を開始します: $LOG_FILE"
    echo "[INFO] セッションを終了するには  ./log_session.sh stop  または exit を入力してください。"
    echo ""
    # script コマンドでターミナル操作を記録
    script -q "$LOG_FILE"
    echo ""
    echo "[INFO] ログ記録を終了しました。"
    echo "[INFO] 保存先: $LOG_FILE"
    ;;
  stop)
    echo "[INFO] scriptセッションを終了するには 'exit' と入力してください。"
    echo "       （log_session.sh stop は scriptセッション内で 'exit' を入力するショートカットです）"
    # scriptセッション内で呼んだ場合、exit を実行するとセッションが終わる
    exit 0
    ;;
  *)
    echo "使い方: $0 {start|stop}"
    echo ""
    echo "  start  — ターミナルセッションの記録を開始します"
    echo "  stop   — 記録中のセッションを終了します（セッション内で 'exit' と同義）"
    exit 1
    ;;
esac
