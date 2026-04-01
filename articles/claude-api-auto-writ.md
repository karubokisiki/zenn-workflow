---
title: "めんどくさがりエンジニアがClaude APIでZenn記事生成を自動化した話"
emoji: "🤖"
type: "tech"
topics: ["claudeapi", "python", "zenn", "automation", "llm"]
published: false
---

## はじめに

エンジニアになってからZennの記事を読む機会がぐっと増えました。「自分もアウトプットしなきゃな…」と思いつつも、なかなか筆が進まない。そんな**めんどくさがり**な自分が思いついたのが、「記事作成そのものを自動化してしまおう」というアイデアでした。

本記事では、Claude API（claude-opus-4-6）を使って**Zenn記事を半自動で生成・投稿する仕組み**を作った過程を紹介します。初めてのプロジェクトとしてClaude Codeと壁打ちしながら作り上げた記録です。

## 全体構成

まず、このツールの全体像をお見せします。

```mermaid
flowchart TD
    A[ARTICLE_CONTEXT.md] --> B[generate_article.py]
    B -->|プロンプト組み立て| C[Claude API]
    C -->|Markdown記事を返却| D[生成された記事ファイル]
    D --> E[AIセルフレビュー]
    E --> F[人間による最終チェック]
    F -->|OKなら| G[zenn-cli + Git push]
    G --> H[Zennに公開]

    style A fill:#f9f,stroke:#333
    style C fill:#bbf,stroke:#333
    style F fill:#ffa,stroke:#333
```

ポイントは以下の3つです。

1. **プロジェクト概要ファイル（ARTICLE_CONTEXT.md）**を入力ソースとして使う
2. Claude APIで記事を生成した後、**AI自身にレビュー**させる
3. 最終的には**人間がチェック**してからpushする「半自動」の設計

## 処理フローの詳細

```mermaid
sequenceDiagram
    participant User as ユーザー
    participant Script as Pythonスクリプト
    participant Claude as Claude API
    participant Zenn as zenn-cli

    User->>Script: 実行（テーマ指定）
    Script->>Script: ARTICLE_CONTEXT.md 読み込み
    Script->>Script: プロンプト組み立て
    Script->>Claude: 記事生成リクエスト
    Claude-->>Script: Markdown記事
    Script->>Claude: セルフレビューリクエスト
    Claude-->>Script: レビュー結果・修正版
    Script->>User: 記事プレビュー表示
    User->>User: 内容チェック・手動修正
    User->>Zenn: npx zenn new:article
    User->>Zenn: Git push → Zenn公開
```

## 実装のポイント

### 環境構築

WSL（Ubuntu 24.04）上にPython仮想環境を構築しています。

```bash
# 仮想環境作成・有効化
python3 -m venv ~/zenn-venv
source ~/zenn-venv/bin/activate

# 必要パッケージのインストール
pip install anthropic python-dotenv
```

### プロジェクト概要ファイルの読み込み

記事の元ネタとなる `ARTICLE_CONTEXT.md` を読み込み、プロンプトに埋め込みます。

```python
from pathlib import Path

def load_project_context(project_path: Path) -> str:
    """ARTICLE_CONTEXT.md を読み込んで返す。なければ空文字"""
    context_file = project_path / "ARTICLE_CONTEXT.md"
    if not context_file.exists():
        print(f"[WARN] ARTICLE_CONTEXT.md が見つかりません: {context_file}")
        return ""
    return context_file.read_text(encoding='utf-8')
```

### Claude APIによる記事生成

Anthropic Python SDKを使ってAPIを呼び出します。システムプロンプトで「Zennライター」としてのペルソナを与え、`ARTICLE_CONTEXT.md` の内容をユーザープロンプトに埋め込むのがポイントです。

```python
import anthropic

client = anthropic.Anthropic()  # ANTHROPIC_API_KEY は .env から読み込み

SYSTEM_PROMPT = """\
あなたはZennに投稿する技術記事を書く専門ライターです。
記事は「Claude（AI）を使って○○してみた」系の実践的な内容です。
Zennのmarkdown記法に従い、読みやすく構成してください。
Mermaid記法の図解を積極的に使用してください。ただし1ブロックは2000文字以内に収めてください。
frontmatterは含めず、本文（h1以降）のみを出力してください。
"""

def generate_body(theme: str, project_context: str = "") -> str:
    """本文を生成。プロジェクト情報があれば記事に反映する"""
    context_section = ""
    if project_context:
        context_section = f"\n\n# プロジェクト情報（必ず記事の内容に反映してください）\n{project_context}"

    prompt = f"以下のテーマで記事を書いてください。\nテーマ: {theme}{context_section}"

    response = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=4096,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
    )
    return response.content[0].text.strip()
```

### AIセルフレビュー

生成された記事をもう一度Claudeに渡し、Zenn編集者の視点でレビューさせます。

```python
REVIEW_SYSTEM_PROMPT = """\
あなたはZenn記事の編集者です。
技術記事の下書きを読んで、公開前に直したほうがいい点を洗い出し、修正案を提示してください。
チェック項目: タイトルの適切さ・見出し構成・内容の重複・技術的な不自然さ・コード例の説明不足など
"""

def review_article(frontmatter_str: str, body: str) -> str:
    """生成した記事をClaudeにレビューさせてフィードバックを返す"""
    full_article = frontmatter_str + "\n" + body
    response = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=2048,
        system=REVIEW_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": f"以下の記事をレビューしてください。\n\n---\n{full_article}\n---"}],
    )
    return response.content[0].text.strip()
```

## 詰まったポイントと解決策

### 🚨 架空のプロジェクトについて語り始める問題

これが一番大きなハマりポイントでした。

当初はプロジェクトのソースコードを直接読ませて記事を書かせようとしていたのですが、**Claudeが実際のコードとは異なる架空のプロジェクトについて記事を書いてしまう**という現象が発生しました。

ソースコードだけを渡すと、AIが「こういうプロジェクトだろう」と勝手に解釈してしまい、実態と乖離した内容になってしまったのです。

**解決策：** `ARTICLE_CONTEXT.md` というプロジェクト概要ファイルを用意し、**人間が意図を明示的に記述する**方式に変更しました。Claude Codeに改修を依頼し、概要ファイルをベースに記事を生成するフローに再設計しました。

```markdown
<!-- ARTICLE_CONTEXT.md の構成 -->
## プロジェクト概要
## 作った動機・背景
## 技術スタック
## 主な機能
## 実装で工夫した点
## 詰まったポイントと解決策
## 感想・今後やりたいこと
```

この「AIに文脈を正しく伝える」というステップが、実は自動化の中で最も重要な部分でした。

## まとめと感想

初めて個人プロジェクトとして作ったものですが、**思った以上にうまく動いてくれました**。枠組みの部分（構成、見出し、コードブロックの配置など）はかなりAIに任せて問題ないと感じています。

一方で、**想定していない挙動はどこかしら出てくる**ので、最終チェックを人間が行う「半自動」の設計にしたのは正解でした。

:::message
実はこの記事自体も、今回作った仕組みで生成しています。メタ的ですね。
:::

### 今後やりたいこと

- **テンプレートの充実**：「○○してみた」系以外の記事パターンにも対応
- **GitHub Actions連携**：pushしたら自動で記事生成→PRを作るワークフロー
- **画像の自動生成**：Mermaid以外の図解やOGP画像も自動化

めんどくさがりが生んだ自動化ツール、ぜひ皆さんも自分なりのワークフローを作ってみてください。アウトプットのハードルがぐっと下がりますよ。