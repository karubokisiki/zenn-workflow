---
title: "Claude APIで技術記事を自動生成するCLIツールを作ってみた"
emoji: "🤖"
type: "tech"
topics: ["claudeapi", "python", "ai", "automation", "cli"]
published: false
---

# Claude APIで記事を自動生成してみた

## はじめに

「ブログを書きたいけど、時間がない」——エンジニアなら誰しも感じたことがあるのではないでしょうか。

私自身、技術的なアウトプットの重要性は理解しつつも、記事を1本書くのに数時間かかることがネックでした。そこで、**Claude APIを使って記事の下書きを自動生成するCLIツール**を作ってみました。

キーワードとターゲット読者を入力するだけで、構成案の作成からMarkdown形式の記事生成までを一気通貫で行います。

## 全体構成

今回作成したツールの処理フローは以下の通りです。

```mermaid
flowchart TD
    A[ユーザー入力] -->|キーワード・ターゲット読者| B[構成案の生成]
    B -->|Claude API 1回目| C[構成案 JSON]
    C --> D[セクションごとに記事生成]
    D -->|Claude API 2回目以降| E[各セクションのMarkdown]
    E --> F[結合・整形]
    F --> G[Markdownファイル出力]

    style A fill:#e8f5e9
    style G fill:#e3f2fd
```

ポイントは**2段階でAPIを呼び出す**設計にしたことです。1回のプロンプトで全文を生成すると内容が薄くなりがちだったため、まず構成案を作り、次にセクション単位で本文を生成する方式にしました。

## 技術スタック

- **Python 3.12**
- **Anthropic Python SDK** (`anthropic` パッケージ)
- **Claude 3.5 Sonnet** (`claude-3-5-sonnet-20241022`)

## 実装のポイント

### 1. 構成案の生成

まず、ユーザーの入力からJSON形式の構成案を生成します。

```python
import anthropic
import json

client = anthropic.Anthropic()

def generate_outline(keyword: str, target: str) -> dict:
    """キーワードとターゲットから構成案をJSON形式で生成する"""
    prompt = f"""
以下の条件で技術記事の構成案をJSON形式で出力してください。

キーワード: {keyword}
ターゲット読者: {target}

出力形式:
{{
  "title": "記事タイトル",
  "sections": [
    {{"heading": "見出し", "description": "そのセクションで書く内容の概要"}}
  ]
}}
"""
    message = client.messages.create(
        model="claude-3-5-sonnet-20241022",
        max_tokens=1024,
        messages=[{"role": "user", "content": prompt}],
    )
    # レスポンスからJSONを抽出
    raw_text = message.content[0].text
    return json.loads(raw_text)
```

### 2. セクション単位の本文生成

構成案の各セクションに対して、個別にAPIを呼び出します。

```python
def generate_section(title: str, heading: str, description: str) -> str:
    """1セクション分の本文をMarkdownで生成する"""
    prompt = f"""
あなたは技術記事ライターです。
記事タイトル「{title}」の中の「{heading}」セクションを執筆してください。

このセクションの内容: {description}

制約:
- Markdown形式で出力
- 300〜500字程度
- 具体例やコードを含めること
"""
    message = client.messages.create(
        model="claude-3-5-sonnet-20241022",
        max_tokens=2048,
        messages=[{"role": "user", "content": prompt}],
    )
    return message.content[0].text
```

### 3. 結合して出力

最後に全セクションを結合し、Markdownファイルとして書き出します。

```python
def build_article(keyword: str, target: str) -> str:
    outline = generate_outline(keyword, target)
    title = outline["title"]
    parts = [f"# {title}\n"]

    for section in outline["sections"]:
        body = generate_section(title, section["heading"], section["description"])
        parts.append(f"## {section['heading']}\n\n{body}\n")

    return "\n".join(parts)

# 実行
article = build_article("Docker入門", "プログラミング初心者")
with open("output.md", "w") as f:
    f.write(article)
```

## 詰まったポイントと解決策

### ① JSONの抽出に失敗する

Claudeのレスポンスに「以下がJSON形式の出力です：」のような前置きテキストが含まれ、`json.loads()`が失敗することがありました。

**解決策**: 正規表現でJSON部分だけを抽出する処理を追加しました。

```python
import re

def extract_json(text: str) -> dict:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        return json.loads(match.group())
    raise ValueError("JSON not found in response")
```

### ② セクション間の内容が重複する

各セクションを独立して生成するため、同じ説明が繰り返されることがありました。

**解決策**: セクション生成時に**前のセクションの見出し一覧を渡す**ようにしました。「以下の内容は他セクションで扱い済みなので触れないでください」と明示することで、重複が大幅に減りました。

### ③ API呼び出し回数とコスト

セクションが6つあれば、構成案1回 + 本文6回 = **計7回のAPI呼び出し**になります。Claude 3.5 Sonnetの場合、1記事あたり約$0.02〜0.05程度でした。個人利用なら十分許容範囲です。

## 生成フローのまとめ

```mermaid
sequenceDiagram
    participant U as ユーザー
    participant CLI as CLIツール
    participant API as Claude API

    U->>CLI: キーワード・ターゲットを入力
    CLI->>API: 構成案生成リクエスト
    API-->>CLI: 構成案 (JSON)
    loop 各セクション
        CLI->>API: セクション本文生成リクエスト
        API-->>CLI: Markdown本文
    end
    CLI->>CLI: 結合・整形
    CLI-->>U: output.md を出力
```

## まとめと感想

Claude APIを使った記事自動生成ツールを作ってみて、いくつかの学びがありました。

- **1回で全文生成するより、構成→本文の2段階にした方が品質が上がる**
- **JSONでの構造化出力は便利だが、前置きテキスト混入への対策が必要**
- **セクション間の文脈共有を工夫しないと、内容が重複しやすい**

生成された記事はそのまま公開するレベルではありませんが、**下書きとしては十分な品質**です。ゼロから書き始めるよりも体感で**執筆時間が半分以下**になりました。

今後は、生成後にもう一度Claudeに「レビュー・推敲」させるステップを追加して、さらに品質を上げていきたいと考えています。

:::message
本記事で紹介したコードはあくまで簡易的な実装です。本番運用する場合は、レートリミット対策やエラーハンドリングの追加を推奨します。
:::