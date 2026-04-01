#!/usr/bin/env bash
# generate_devlog_article.sh — 制作過程記事生成エントリポイント
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [ ! -f .env ]; then
  echo "[ERROR] .env ファイルが見つかりません。"
  echo "  cp .env.example .env  を実行して ANTHROPIC_API_KEY を設定してください。"
  exit 1
fi

python3 generate_devlog_article.py "$@"
