# Zenn記事 半自動投稿ワークフロー

Claude APIを使ってZenn技術記事を半自動生成するツールセットです。
テーマを渡すだけで記事草稿を生成し、frontmatter付きでcommitまで自動化します。

---

## セットアップ

### 1. setup.sh を実行

```bash
chmod +x setup.sh
./setup.sh
```

以下が自動で行われます：
- Python 3.9以上の確認
- Node.js 18以上の確認（未インストールの場合は nvm 経由でインストール）
- `anthropic` / `python-dotenv` のインストール
- `zenn-cli` のインストール
- `.env.example` の生成
- `.gitignore` の整備
- `git init` / `npx zenn init` の実行

### 2. .env を作成して APIキーを設定

```bash
cp .env.example .env
```

`.env` を開いて `ANTHROPIC_API_KEY` に Anthropic のAPIキーを設定します。

```
ANTHROPIC_API_KEY=sk-ant-xxxxxxxxxx
```

> APIキーは https://console.anthropic.com/ で取得できます。

### 3. GitHub リポジトリを作成して push

```bash
git remote add origin https://github.com/<ユーザー名>/<リポジトリ名>.git
git add .
git commit -m "chore: initial zenn setup"
git push -u origin main
```

### 4. Zenn × GitHub 連携（ブラウザ操作）

1. https://zenn.dev/dashboard/deploys を開く
2. 「GitHubからデプロイする」をクリック
3. 作成したリポジトリを選択して連携を完了する

連携後、`main` ブランチへ push するたびに Zenn へ自動反映されます。

---

## 記事の生成

### 通常記事（テーマ指定）

```bash
chmod +x generate_article.sh
./generate_article.sh --theme "Claude APIで記事を自動生成してみた"
```

テーマを省略すると対話形式で入力を求められます：

```bash
./generate_article.sh
```

生成されると `articles/{slug}.md` が作成され、`feat: draft zenn article {slug}` でコミットされます。

---

## 制作ログの記録

### ログ記録を開始する

```bash
chmod +x log_session.sh
./log_session.sh start
```

`logs/YYYYMMDD_HHMMSS_session.txt` にターミナル操作が記録されます。

### ログ記録を終了する

記録中のターミナルで以下を入力します：

```bash
exit
```

または別ターミナルから：

```bash
./log_session.sh stop
```

---

## 制作過程記事の生成

チャット履歴や実行ログから「企画・設計編」「実装・ハマり編」の2記事を自動生成します。

```bash
chmod +x generate_devlog_article.sh

# チャット履歴から企画・設計編を生成
./generate_devlog_article.sh --chat path/to/chat_log.txt

# 実行ログから実装・ハマり編を生成
./generate_devlog_article.sh --log logs/20240101_120000_session.txt

# 両方同時に生成
./generate_devlog_article.sh --chat chat.txt --log session.txt
```

---

## ローカルプレビュー

```bash
npx zenn preview
```

ブラウザで http://localhost:8000 を開くと記事をプレビューできます。

---

## 記事の公開（git push）

1. 生成された記事ファイル（`articles/{slug}.md`）を編集・確認する
2. frontmatterの `published: false` を `published: true` に変更する
3. コミット・プッシュする

```bash
git add articles/{slug}.md
git commit -m "feat: publish article {slug}"
git push
```

Zennと連携済みのリポジトリであれば、push後に自動で Zenn へ反映されます。

---

## ファイル構成

```
zenn-workflow/
├── setup.sh                    # 初回セットアップ
├── generate_article.sh         # 記事生成エントリポイント
├── generate_article.py         # 記事生成メイン処理
├── generate_devlog_article.sh  # 制作過程記事生成エントリポイント
├── generate_devlog_article.py  # 制作過程記事生成メイン処理
├── log_session.sh              # 制作ログ記録
├── .env.example                # APIキー設定テンプレート
├── .env                        # APIキー（gitignore対象）
├── .gitignore
├── articles/                   # Zenn記事（自動生成）
├── books/                      # Zenn本（手動）
└── logs/                       # セッションログ（gitignore対象）
```

---

## 注意事項

- 生成された記事は `published: false` のままコミットされます。**内容を確認・編集してから** `published: true` にしてpushしてください。
- APIキーは `.env` にのみ記載し、コミットしないでください（`.gitignore` で除外済み）。
- Mermaid図が2000文字を超えた場合は自動的にプレースホルダーに置換されます。手動で図を分割してください。
