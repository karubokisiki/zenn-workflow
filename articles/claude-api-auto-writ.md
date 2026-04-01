---
title: "Claude APIで記事生成を自動化！テーマ入力だけでZenn記事を出力するパイプラインを作った"
emoji: "🤖"
type: "tech"
topics: ["claudeapi", "python", "zenn", "ai", "automation"]
published: false
---

# Claude APIで記事生成を自動化してみた

## はじめに

技術ブログを書きたい気持ちはあるのに、なかなか筆が進まない——エンジニアあるあるではないでしょうか。

「テーマは決まっているのに、構成を考えるのが面倒」「下書きさえあれば仕上げられるのに」という自分自身の課題を解決するため、**Claude APIを使った記事生成パイプライン**を構築してみました。

本記事では、テーマを入力するだけでZenn向けのMarkdown記事を自動生成する仕組みの構築過程を紹介します。

## 作ったものの全体像

今回作ったのは、以下の流れで動くPythonスクリプトです。

```mermaid
flowchart TD
    A[テーマを入力] --> B[構成案を生成]
    B --> C[セクションごとに本文生成]
    C --> D[Markdown結合・整形]
    D --> E[frontmatter付与]
    E --> F[Zenn用mdファイル出力]

    style A fill:#f9f,stroke:#333
    style F fill:#9ff,stroke:#333
```

ポイントは、**一発で全文を生成するのではなく、構成案→セクションごとの本文生成という2段階**に分けている点です。これにより、各セクションの品質を安定させつつ、長い記事でもトークン制限に引っかかりにくくなります。

## 技術スタック

| 項目 | 技術 |
|------|------|
| 言語 | Python 3.12 |
| AI API | Anthropic Claude API (claude-sonnet-4-20250514) |
| ライブラリ | `anthropic`, `pyyaml`, `click` |
| 出力形式 | Zenn CLI互換のMarkdownファイル |

## 実装のポイント

### 1. 構成案の生成

まず、テーマからセクション構成をJSON形式で取得します。

```python
import anthropic
import json

client = anthropic.Anthropic()

def generate_outline(theme: str) -> list[dict]:
    """テーマから記事構成をJSON配列で取得する"""
    message = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=1024,
        messages=[{
            "role": "user",
            "content": f"""以下のテーマでZennの技術記事の構成案をJSON配列で返してください。
各要素は {{"heading": "見出し", "description": "内容の概要"}} の形式です。
テーマ: {theme}"""
        }]
    )
    # レスポンスからJSON部分を抽出
    raw = message.content[0].text
    return json.loads(raw[raw.index("["):raw.rindex("]") + 1])
```

**レスポンスがJSON以外のテキストを含む場合があるため、`[` から `]` の範囲を抽出する処理**を入れています。

### 2. セクションごとの本文生成

構成案の各セクションに対して、個別にAPIコールを行います。

```python
def generate_section(theme: str, heading: str, description: str) -> str:
    """1セクション分の本文をMarkdownで生成する"""
    message = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=2048,
        system="あなたはZennに投稿する技術記事を書く専門ライターです。",
        messages=[{
            "role": "user",
            "content": f"""以下の見出しと概要に基づき、本文をMarkdownで書いてください。
テーマ: {theme}
見出し: {heading}
概要: {description}
- コードブロックを適宜含めてください
- 見出しは##で始めてください"""
        }]
    )
    return message.content[0].text
```

### 3. Markdown結合とファイル出力

最後に、全セクションを結合してfrontmatterを付与します。

```python
import yaml
from datetime import date

def assemble_article(theme: str, sections: list[str]) -> str:
    """frontmatter + 本文を結合して最終Markdownを生成する"""
    frontmatter = yaml.dump({
        "title": theme,
        "emoji": "🤖",
        "type": "tech",
        "topics": ["Claude", "AI", "Python", "自動化"],
        "published": False,
    }, allow_unicode=True, default_flow_style=False)

    body = f"# {theme}\n\n" + "\n\n".join(sections)
    return f"---\n{frontmatter}---\n\n{body}"
```

## 詰まったポイントと解決策

### 1. レスポンスのJSON解析が不安定

構成案生成時、Claudeが「以下が構成案です」のような前置きテキストを返すことがありました。

**解決策:** JSONの`[`〜`]`部分だけを切り出す処理に加え、リトライロジックを実装しました。

```python
import time

def generate_outline_with_retry(theme: str, max_retries: int = 3) -> list[dict]:
    for attempt in range(max_retries):
        try:
            return generate_outline(theme)
        except (json.JSONDecodeError, ValueError):
            if attempt < max_retries - 1:
                time.sleep(1)
                continue
            raise RuntimeError("構成案のJSON解析に失敗しました")
```

### 2. セクション間の文脈がつながらない

セクションごとに独立してAPIを呼ぶため、内容が重複したり文脈が途切れる問題がありました。

**解決策:** 各セクション生成時に、**それまでに生成済みのセクション見出しリスト**をプロンプトに含めるようにしました。

```mermaid
sequenceDiagram
    participant User
    participant Script
    participant Claude API

    User->>Script: テーマ入力
    Script->>Claude API: 構成案を生成
    Claude API-->>Script: JSON配列
    loop 各セクション
        Script->>Claude API: 見出し + 概要 + 既出見出し一覧
        Claude API-->>Script: セクション本文
    end
    Script->>User: Markdownファイル出力
```

### 3. API利用コストの想定外の増加

セクションが多いと1記事あたりのAPIコールが増え、コストが膨らみます。

**解決策:** 構成案のセクション数を**最大6つ**に制限するプロンプト制約を追加しました。また、`claude-sonnet-4-20250514`を使うことでコストと品質のバランスを取っています。

## 実行結果

実際に「Pythonでファイル操作を効率化するTips」というテーマで生成してみた結果、約2500文字・5セクション構成のMarkdown記事が**約30秒**で出力されました。

| 指標 | 値 |
|------|------|
| 生成時間 | 約30秒 |
| APIコール数 | 7回（構成1 + セクション6） |
| 出力文字数 | 約2,500文字 |
| 概算コスト | 約$0.02 |

そのまま公開するにはファクトチェックや表現の調整が必要ですが、**下書きとしては十分すぎるクオリティ**でした。

## まとめと感想

Claude APIを使った記事生成パイプラインを構築してみて、以下の学びがありました。

1. **一括生成より分割生成が安定する** — 構成案→セクション別の2段階アプローチが品質・安定性ともに優秀
2. **JSONレスポンスの扱いは防御的に** — LLMの出力は常に揺れるため、パース処理にはリトライが必須
3. **文脈の引き継ぎが重要** — セクション間の一貫性を保つには、既出内容をプロンプトに含める工夫が必要

「ゼロから書く」のではなく「AIの下書きをレビュー・編集する」というワークフローに切り替えることで、記事執筆のハードルが大幅に下がりました。Claude APIの応答品質は高く、特に構造化された出力を求める用途との相性が良いと感じています。

今後は、GitHub Actionsと連携して定期的にドラフトを生成する仕組みや、既存記事のリライト機能なども追加していきたいと思います。