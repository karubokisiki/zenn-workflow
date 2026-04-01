#!/usr/bin/env bash
set -euo pipefail

# ============================================================
# setup.sh — Zenn記事半自動投稿ワークフロー 初回セットアップ
# ============================================================

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

info()    { echo -e "${CYAN}[INFO]${NC} $*"; }
success() { echo -e "${GREEN}[OK]${NC}   $*"; }
warn()    { echo -e "${YELLOW}[WARN]${NC} $*"; }
error()   { echo -e "${RED}[ERROR]${NC} $*" >&2; }

# ----------------------------------------------------------
# 1. Python 3.9以上の確認
# ----------------------------------------------------------
info "Python バージョンを確認しています..."
if ! command -v python3 &>/dev/null; then
  error "python3 が見つかりません。Python 3.9以上をインストールしてください。"
  exit 1
fi

PYTHON_VERSION=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
PYTHON_MAJOR=$(echo "$PYTHON_VERSION" | cut -d. -f1)
PYTHON_MINOR=$(echo "$PYTHON_VERSION" | cut -d. -f2)

if [ "$PYTHON_MAJOR" -lt 3 ] || { [ "$PYTHON_MAJOR" -eq 3 ] && [ "$PYTHON_MINOR" -lt 9 ]; }; then
  error "Python $PYTHON_VERSION が検出されましたが、3.9以上が必要です。"
  exit 1
fi
success "Python $PYTHON_VERSION を確認しました。"

# ----------------------------------------------------------
# 2. Node.js 18以上の確認（なければ nvm 経由でインストール）
# ----------------------------------------------------------
info "Node.js バージョンを確認しています..."

install_node_via_nvm() {
  info "nvm 経由で Node.js 18 をインストールします..."
  if ! command -v nvm &>/dev/null; then
    info "nvm をインストールしています..."
    curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.39.7/install.sh | bash
    # shellで読み込み
    export NVM_DIR="$HOME/.nvm"
    # shellcheck disable=SC1090
    [ -s "$NVM_DIR/nvm.sh" ] && source "$NVM_DIR/nvm.sh"
  fi
  nvm install 18
  nvm use 18
  success "Node.js 18 をインストールしました。"
}

if command -v node &>/dev/null; then
  NODE_VERSION=$(node -e "process.stdout.write(process.version.replace('v',''))")
  NODE_MAJOR=$(echo "$NODE_VERSION" | cut -d. -f1)
  if [ "$NODE_MAJOR" -lt 18 ]; then
    warn "Node.js $NODE_VERSION が検出されましたが、18以上が必要です。"
    install_node_via_nvm
  else
    success "Node.js $NODE_VERSION を確認しました。"
  fi
else
  warn "Node.js が見つかりません。"
  install_node_via_nvm
fi

# ----------------------------------------------------------
# 3. Python パッケージのインストール
# ----------------------------------------------------------
info "Python パッケージをインストールしています (anthropic, python-dotenv)..."
pip install anthropic python-dotenv --quiet
success "anthropic, python-dotenv をインストールしました。"

# ----------------------------------------------------------
# 4. Zenn CLI のインストール
# ----------------------------------------------------------
info "Zenn CLI をインストールしています..."
npm install -g zenn-cli --quiet
success "zenn-cli をインストールしました。"

# ----------------------------------------------------------
# 5. .env.example の生成
# ----------------------------------------------------------
if [ ! -f .env.example ]; then
  cat > .env.example << 'EOF'
ANTHROPIC_API_KEY=your_key_here
EOF
  success ".env.example を生成しました。"
else
  warn ".env.example は既に存在します。スキップします。"
fi

# ----------------------------------------------------------
# 6. .gitignore に .env が含まれているか確認・追記
# ----------------------------------------------------------
info ".gitignore を確認しています..."
GITIGNORE_ENTRIES=(
  ".env"
  "logs/"
  "node_modules/"
  "*.log"
)

touch .gitignore
for entry in "${GITIGNORE_ENTRIES[@]}"; do
  if ! grep -qxF "$entry" .gitignore 2>/dev/null; then
    echo "$entry" >> .gitignore
    info "  .gitignore に '$entry' を追加しました。"
  fi
done
success ".gitignore を確認・更新しました。"

# ----------------------------------------------------------
# 7. git init
# ----------------------------------------------------------
if [ ! -d .git ]; then
  info "git リポジトリを初期化しています..."
  git init
  success "git init が完了しました。"
else
  warn ".git ディレクトリが既に存在します。git init をスキップします。"
fi

# ----------------------------------------------------------
# 8. npx zenn init
# ----------------------------------------------------------
info "Zenn を初期化しています (npx zenn init)..."
if [ -d articles ]; then
  warn "articles/ ディレクトリが既に存在します。zenn init をスキップします。"
else
  npx zenn init
  success "zenn init が完了しました。"
fi

# ----------------------------------------------------------
# 完了メッセージ・次のステップ案内
# ----------------------------------------------------------
echo ""
echo -e "${GREEN}======================================================"
echo "  セットアップ完了！"
echo -e "======================================================${NC}"
echo ""
echo "次のステップ:"
echo ""
echo -e "  ${CYAN}1. .env ファイルを作成して APIキーを設定${NC}"
echo "     cp .env.example .env"
echo "     # .env を編集して ANTHROPIC_API_KEY を設定"
echo ""
echo -e "  ${CYAN}2. GitHub リポジトリを作成して push${NC}"
echo "     git remote add origin https://github.com/<ユーザー名>/<リポジトリ名>.git"
echo "     git add ."
echo "     git commit -m 'chore: initial zenn setup'"
echo "     git push -u origin main"
echo ""
echo -e "  ${CYAN}3. Zenn × GitHub 連携（ブラウザ操作が必要）${NC}"
echo "     https://zenn.dev/dashboard/deploys"
echo "     → 「GitHubからデプロイする」でリポジトリを登録"
echo "     → 詳細は README.md を参照してください。"
echo ""
echo -e "  ${CYAN}4. 記事を生成する${NC}"
echo '     ./generate_article.sh --theme "Claude APIで記事を自動生成してみた"'
echo ""
echo -e "  ${CYAN}5. ローカルでプレビュー${NC}"
echo "     npx zenn preview  # → http://localhost:8000"
echo ""
