# Zenn記事 半自動投稿ワークフロー

Claude APIを使ってZenn技術記事を半自動生成するツールセットです。
プロジェクト情報を渡すだけで記事草稿の生成・レビュー・自動修正までを一括で行います。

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

---

## 記事の生成

### 通常記事（プロジェクト指定）

対象プロジェクトの `ARTICLE_CONTEXT.md` を読み取って記事を生成します。

```bash
python3 generate_article.py --project ../myproject
```

`--project` を省略するとテーマを対話形式で入力できます：

```bash
python3 generate_article.py --theme "Claude APIで記事を自動生成してみた"
```

生成後、自動でレビュー・自動修正が適用され、Zennプレビューが起動します。
生成された記事は `articles/{slug}.md`、レビュー結果は `reviews/review_{slug}.md` に保存されます。

---

## 制作過程記事の生成

git log や `ARTICLE_CONTEXT.md` を素材に制作過程記事を生成します。

```bash
python3 generate_devlog_article.py --project ../myproject

# チャット履歴ファイルを追加素材として渡す場合
python3 generate_devlog_article.py --project ../myproject --chat path/to/chat_log.txt

# 実行ログを追加素材として渡す場合
python3 generate_devlog_article.py --project ../myproject --log logs/20240101_120000_session.txt
```

---

## 制作ログの記録

ターミナル操作を `logs/` に記録できます（`generate_devlog_article.py` の素材として使用）。

```bash
./log_session.sh start   # 記録開始
./log_session.sh stop    # 記録終了（または記録中のターミナルで exit）
```

---

## ローカルプレビュー

記事生成後は自動でブラウザが起動します。手動で起動する場合：

```bash
npx zenn preview
```

ブラウザで http://localhost:8000 を開くと記事をプレビューできます。

---

## 記事の公開（git push）

1. 生成された記事ファイル（`articles/{slug}.md`）を確認・編集する
2. frontmatterの `published: false` を `published: true` に変更する
3. コミット・プッシュする

```bash
git add articles/{slug}.md
git commit -m "feat: publish article {slug}"
git push
```

---

## ファイル構成

```
zenn-workflow/
├── setup.sh                    # 初回セットアップ
├── generate_article.sh         # 記事生成エントリポイント（shラッパー）
├── generate_article.py         # 記事生成メイン処理
├── generate_devlog_article.sh  # 制作過程記事生成エントリポイント（shラッパー）
├── generate_devlog_article.py  # 制作過程記事生成メイン処理
├── log_session.sh              # 制作ログ記録
├── ARTICLE_CONTEXT.template.md # ARTICLE_CONTEXT.md のテンプレート
├── .env.example                # APIキー設定テンプレート
├── .env                        # APIキー（gitignore対象）
├── .gitignore
├── articles/                   # Zenn記事（自動生成）
├── reviews/                    # レビュー結果（gitignore対象）
└── logs/                       # セッションログ（gitignore対象）
```

---

## 注意事項

- 生成された記事は `published: false` のままコミットされます。**内容を確認・編集してから** `published: true` にしてpushしてください。
- APIキーは `.env` にのみ記載し、コミットしないでください（`.gitignore` で除外済み）。
- Mermaid図が2000文字を超えた場合は自動的にプレースホルダーに置換されます。手動で図を分割してください。
