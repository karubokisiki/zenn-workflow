---
title: "Claude APIでZenn記事生成を半自動化してみた"
emoji: "🤖"
type: "tech"
topics: ["claudeapi", "zenn", "automation", "python", "ai"]
published: false
---

## はじめに

エンジニアになってからZennの記事を読む機会がグッと増えました。「自分もアウトプットしたいな」と思いつつ、記事を書くのはなかなか腰が重い……。

そこで思いついたのが **「記事作成そのものを自動化してしまおう」** というアイデアです。

**めんどくさがりな性格を逆手に取って、Zenn記事を半自動で生成・投稿する仕組み** を Claude API を使って作ってみました。初めてのプロジェクトでしたが、Claude Codeと壁打ちしながら形にできたので、その過程を共有します。

:::message
本記事のコード例ではモデルに `claude-opus-4-6` を指定していますが、利用可能なモデル名は時期によって変わります。実際に使う際は [Anthropic の公式ドキュメント](https://docs.anthropic.com/) で最新のモデル名を確認してください。
:::

## 作ったものの全体像

ざっくり言うと、以下のことができる仕組みです。

- **プロジェクトの概要ファイル（Markdown）を入力として渡す**
- **Claude APIが Zenn記事のMarkdownを自動生成する**
- **AI自身によるレビュー工程がある**
- **最終的に人間がチェックして投稿する**

完全自動ではなく「半自動」にしているのがポイントで、最終チェックは人間が行うフローにしています。

## 処理フロー

全体の処理フローを図にすると以下のようになります。

```mermaid
flowchart TD
    A[ARTICLE_CONTEXT.md を作成・更新] --> B[Python スクリプト実行]
    B --> C[.env から API キー読み込み]
    C --> D[ARTICLE_CONTEXT.md を読み込み]
    D --> E[Claude API にプロンプト送信]
    E --> F[Markdown 記事を生成]
    F --> G[AI セルフレビュー]
    G --> H{レビュー結果OK?}
    H -->|修正あり| E
    H -->|OK| I[articles/ に記事ファイル出力]
    I --> J[npx zenn preview で確認]
    J --> K{人間チェック}
    K -->|修正| A
    K -->|OK| L[Git commit and push]
    L --> M[GitHub 連携で Zenn に公開]
```

## 技術スタック

| 技術 | 用途 |
|------|------|
| Python 3 + venv | メインのスクリプト実行環境 |
| Anthropic Python SDK | Claude API 呼び出し |
| python-dotenv | `.env` からAPIキーを読み込み |
| npx zenn-cli | 記事ファイル作成・プレビュー |
| Git + GitHub (gh CLI) | 記事の管理・公開 |
| Windows 11 + WSL (Ubuntu 24.04) | 開発環境 |

## 実装のポイント

### 1. プロジェクト情報の読み込みと記事生成

核となるのは、`ARTICLE_CONTEXT.md` を読み込んで Claude API に渡す部分です。

```python
import anthropic
from dotenv import load_dotenv
import os

load_dotenv()

client = anthropic.Anthropic(
    api_key=os.getenv("ANTHROPIC_API_KEY")
)

# プロジェクト情報を読み込む
with open("ARTICLE_CONTEXT.md", "r", encoding="utf-8") as f:
    context = f.read()

message = client.messages.create(
    model="claude-opus-4-6",  # 利用可能なモデル名に適宜変更してください
    max_tokens=4096,
    system="あなたはZennに投稿する技術記事を書く専門ライターです。...",
    messages=[
        {
            "role": "user",
            "content": f"以下のテーマで、Zennに投稿する技術記事の本文を"
                       f"Markdown形式で書いてください。\n\n"
                       f"# プロジェクト情報\n{context}"
        }
    ]
)
```

### 2. システムプロンプトの設計

記事の品質を安定させるために、システムプロンプトで以下を指示しています。

```python
SYSTEM_PROMPT = """あなたはZennに投稿する技術記事を書く専門ライターです。
記事は「Claude（AI）を使って○○してみた」系の実践的な内容です。
Zennのmarkdown記法に従い、読みやすく構成してください。
Mermaid記法の図解を積極的に使用してください。
frontmatterは含めず、本文（h1以降）のみを出力してください。"""
```

構成の目安やトーンもプロンプトに含めることで、毎回それなりに整った記事が出力されます。

### 3. AI セルフレビュー

生成された記事を **もう一度 Claude API に投げてレビューさせる** 仕組みも入れています。技術的な矛盾や読みにくい箇所がないかを確認するステップです。

```python
REVIEW_SYSTEM_PROMPT = """あなたはZenn記事の編集者です。
技術記事の下書きを読んで、問題点を修正した完成版を出力してください。
チェック項目: タイトルの長さ・topics の言語・h1の重複・コード例の整合性など
published は false のままにすること。"""

review_message = client.messages.create(
    model="claude-opus-4-6",  # 利用可能なモデル名に適宜変更してください
    max_tokens=4096,
    system=REVIEW_SYSTEM_PROMPT,
    messages=[
        {
            "role": "user",
            "content": f"以下のZenn技術記事をレビューして修正版を出力してください。\n\n{generated_article}"
        }
    ]
)
```

## 詰まったポイントと解決策

### 架空のプロジェクトについて語り始める問題

**一番大きなハマりポイント**がこれでした。

当初はプロジェクトのソースコードを直接読み込ませて記事を書かせようとしていたのですが、**Claude が入力内容を正しく把握できず、実在しない架空のプロジェクトについての記事を生成してしまう** という問題が発生しました。

```mermaid
flowchart LR
    A[ソースコードを丸ごと入力] --> B[Claude API]
    B --> C[架空の記事が出力される]

    D[ARTICLE_CONTEXT.md で概要を明示] --> E[Claude API]
    E --> F[正確な記事が出力される]
```

**解決策**: ソースコードをそのまま渡すのではなく、`ARTICLE_CONTEXT.md` に **人間が整理したプロジェクト概要** を書き、それを入力にする方式に変更しました。Claude Codeに相談しながら再設計したところ、一発で解決しました。

:::message
AIにコードを丸投げするより、「何を作ったか」「どう工夫したか」を構造化して渡す方が、精度の高い出力が得られます。
:::

### Claude Codeとの壁打ちが有効だった

実装全体を通して、**Claude Codeと対話しながら設計・修正を進める**スタイルを取りました。「こういう仕組みにしたい」→「こう実装してみたけど動かない」→「ここを直して」というサイクルを素早く回せたのが良かったです。

## まとめと感想

### 良かった点

- **枠組みの設計はかなりAIに任せられる** — ディレクトリ構成やスクリプトの骨格はClaude Codeに作ってもらい、大幅に時短できました
- **初プロジェクトにしてはうまくいった** — 動くものが数時間で形になったのは素直に嬉しかったです
- **半自動のフローが丁度いい** — 完全自動化しないことで、品質担保と学びの両立ができました

### 注意すべき点

- **想定外の挙動はどこかしら出る** — AIが文脈を取り違えるケースがあるので、人間チェックは必須です
- **プロンプト設計が品質に直結する** — 雑に渡すと雑な記事が返ってくるので、入力の構造化は重要です

### 今後やりたいこと

- 記事テーマの自動提案機能
- 生成記事のスコアリング（読みやすさ・技術的正確性）
- GitHub Actions での CI/CD 連携

「記事を書くのが面倒」から始まったプロジェクトですが、**自動化の仕組みを作る過程自体がアウトプットのネタになる** という面白い循環が生まれました。めんどくさがりな人ほど、こういう仕組みづくりに向いているのかもしれません。

皆さんもぜひ、日常の「めんどくさい」をClaude APIで自動化してみてください！