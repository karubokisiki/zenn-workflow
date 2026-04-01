---
title: "Claude APIでZenn記事を半自動生成する仕組みを作った"
emoji: "🤖"
type: "tech"
topics: ["claudeapi", "zenn", "automation", "python", "llm"]
published: false
---

## はじめに

エンジニアになってからZennの記事を読む機会が増えました。ただ、自分で記事を書いたことは一度もない。「アウトプットしなきゃ」と思いつつも、めんどくさがりな性格が邪魔をして、なかなか手が動かない……。

そこで思いついたのが、**「記事作成そのものを自動化してしまおう」** というアイデアです。

Claude APIを使って、テーマを入力するだけでZenn記事の下書きを生成し、プレビュー確認・修正・コミットまでを一気通貫で行える仕組みを作りました。最終的に人間がチェックしてからpushする「半自動」設計です。

## 全体構成

まずは処理の全体像をMermaidで示します。

```mermaid
flowchart TD
    A[テーマ入力] --> B[ARTICLE_CONTEXT.md 読み込み]
    B --> C[Claude API: 本文生成]
    C --> D[Claude API: frontmatter生成]
    D --> E[ルールベース自動修正]
    E --> F[Claude API: AIレビュー + 自動書き直し]
    F --> G[npx zenn new:article でファイル作成]
    G --> H[ブラウザプレビュー起動]
    H --> I{修正要望あり?}
    I -- Yes --> J[Claude API: 修正反映]
    J --> H
    I -- No --> K[git commit]
    K --> L[人間が確認して push]
```

主要な技術スタックは以下の通りです。

- **Python 3**（WSL / Ubuntu 24.04上で実行）
- **Anthropic Python SDK**（モデル: claude-opus-4-6）
- **npx zenn-cli**（記事ファイル作成・プレビュー）
- **Git + GitHub**（gh CLI）

## 実装のポイント

### 1. プロジェクト情報をプロンプトに渡す

記事の精度を上げるために、`ARTICLE_CONTEXT.md`というファイルにプロジェクトの概要・技術スタック・工夫した点などを人間が記述し、それをプロンプトに注入しています。

```python
def generate_body(client: anthropic.Anthropic, theme: str, project_context: str = "") -> str:
    """本文を生成。プロジェクト情報があれば記事に反映する"""
    print("[INFO] 記事本文を生成しています...")
    context_section = ""
    if project_context:
        context_section = f"\n\n# プロジェクト情報（必ず記事の内容に反映してください）\n{project_context}"
    prompt = ARTICLE_USER_PROMPT_TEMPLATE.format(theme=theme, project_context=context_section)
    response = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=4096,
        system=ARTICLE_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
    )
    return response.content[0].text.strip()
```

さらに、`ARTICLE_CONTEXT.md`内の「着目すべきソースファイル」セクションに書かれたファイルを自動で読み込み、プロンプトに追加しています。これにより、コード例として実際のソースを引用できます。

### 2. ルールベース自動修正 + AIレビューの二段構え

生成された記事は、まずルールベースで機械的に修正します。

```python
def auto_fix_body(body: str, fm: dict) -> tuple[str, list[str]]:
    """ルールベースで本文を自動修正する。修正済み本文と修正ログのタプルを返す"""
    fixes = []

    # 冒頭のh1見出しがfrontmatterのtitleと重複していれば削除
    title = fm.get('title', '')
    lines = body.splitlines()
    if lines and lines[0].startswith('# '):
        h1_text = lines[0][2:].strip()
        if h1_text == title or h1_text in title or title in h1_text:
            body = '\n'.join(lines[1:]).lstrip('\n')
            fixes.append(f"冒頭のh1見出し「{h1_text}」を削除（frontmatterのtitleと重複）")

    # Mermaidブロック内の \n・<br/>・& を修正
    def fix_mermaid_content(match: re.Match) -> str:
        content = match.group(1)
        content = content.replace('\\n', ' ')
        content = re.sub(r'<br\s*/?>', ' ', content)
        content = content.replace(' & ', ' and ')
        return f"```mermaid\n{content}```"
    fixed_body = MERMAID_BLOCK_PATTERN.sub(fix_mermaid_content, body)
    if fixed_body != body:
        fixes.append("Mermaidノードラベル内の \\n・<br/>・& を修正")
        body = fixed_body

    return body, fixes
```

その後、Claude APIにレビューと書き直しを依頼します。当初はレビュー結果を「フィードバック表示」するだけでしたが、**「自動修正版をそのまま出力」する方式に変更**したことで、一度の実行で品質が大きく向上しました。

### 3. 対話的な修正ループ

プレビューをブラウザで確認しながら、追加の修正要望をターミナルから入力できます。

```python
def revision_loop(client: anthropic.Anthropic, file_path: Path, frontmatter_str: str, body: str) -> str:
    """修正要望を受け付けてループ。最終的な本文を返す"""
    while True:
        print("")
        print("修正したい箇所があれば入力してください。（問題なければ Enter でスキップ）")
        user_request = input("> ").strip()
        if not user_request:
            break
        try:
            body = revise_body(client, body, user_request)
            write_article(file_path, frontmatter_str, body)
            print("[OK]   修正を反映しました。")
            # ... 省略 ...
        except anthropic.APIError as e:
            print(f"[WARN] 修正中にAPI呼び出しが失敗しました: {e}")
            break
    return body
```

Enterだけ押せばループを抜けてコミットに進むので、満足いくまで何度でも修正を繰り返せます。

## 詰まったポイントと解決策

### ソースコードを直接渡すとClaudeが架空の実装を語り始める

当初はプロジェクトのソースコードをそのまま渡して記事を生成しようとしましたが、Claudeがコードの一部を読み違えて**存在しない関数や機能について語り始める**問題が発生しました。`ARTICLE_CONTEXT.md`で人間が意図を明示的に書く方式に変更することで解決しました。

### WSLでブラウザが開かない

`webbrowser.open()` はWSL環境では動作しません。`cmd.exe /c start` 経由でWindows側のブラウザを開く方法で対応しました。

```python
subprocess.run(
    ['cmd.exe', '/c', 'start', 'http://localhost:8000'],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)
```

### レビューファイルがZenn記事として認識される

`articles/` ディレクトリにレビューサマリーを保存すると、Zennがそれも記事として認識してしまいます。`reviews/` ディレクトリに分離することで解決しました。

### Mermaidの `\n` がそのまま表示される

MermaidのノードラベルにLF（改行）が含まれると、Zennのプレビューで `\n` という文字列がそのまま表示されてしまいます。ルールベースの自動修正で除去するようにしました。

## まとめと感想

初めてのプロジェクトにしては、思ったよりうまくいきました。**枠組みの部分はClaude Codeに結構任せてもいい**というのが率直な感想です。ただ、想定していない部分（Mermaidのレンダリング差異、WSL固有の挙動など）はどこかしらあるので、そこは人間の目で確認する必要があります。

「半自動」という設計にしたのは正解でした。完全自動化するとミスに気づけないし、完全手動だと面倒で続かない。**AIが下書きを作り、人間が最終判断する**というバランスがちょうどよいと感じています。

今後やりたいことは以下の通りです。

- **GitHub Actions連携**（pushトリガーで記事を自動生成）
- **複数記事の一括生成**
- **OGP画像の自動生成**

記事を書くハードルが下がったことで、アウトプットの頻度が上がりそうです。同じように「記事を書きたいけど腰が重い」という方は、ぜひ自動化を試してみてください。