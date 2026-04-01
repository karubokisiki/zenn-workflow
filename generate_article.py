#!/usr/bin/env python3
"""
generate_article.py — Zenn記事生成メイン処理
Claude APIを使って技術記事を生成し、Zenn形式でファイル化・commitする
"""

import argparse
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import anthropic
from dotenv import load_dotenv

# ============================================================
# 定数
# ============================================================
SLUG_PATTERN = re.compile(r'^[a-z0-9-]{1,20}$')
MERMAID_BLOCK_PATTERN = re.compile(r'```mermaid\n(.*?)```', re.DOTALL)
MERMAID_MAX_CHARS = 2000
MERMAID_PLACEHOLDER = '<!-- Mermaid図: 手動で分割してください -->'

ARTICLE_SYSTEM_PROMPT = """\
あなたはZennに投稿する技術記事を書く専門ライターです。
記事は「Claude（AI）を使って○○してみた」系の実践的な内容です。
Zennのmarkdown記法に従い、読みやすく構成してください。
Mermaid記法の図解を積極的に使用してください。ただし1ブロックは2000文字以内に収めてください。
frontmatterは含めず、本文（h1以降）のみを出力してください。
"""

ARTICLE_USER_PROMPT_TEMPLATE = """\
以下のテーマで、Zennに投稿する技術記事の本文をMarkdown形式で書いてください。
テーマ: {theme}

構成の目安:
- 導入（何を作ったか・なぜ作ったか）
- 構成図または処理フロー（Mermaidで図示）
- 実装のポイント（コードブロック付き）
- 詰まったポイントと解決策
- まとめと感想

文字数: 2000〜3000字程度
{project_context}"""

FRONTMATTER_SYSTEM_PROMPT = """\
あなたはZennの記事frontmatterを生成するアシスタントです。
以下のJSON形式で出力してください。それ以外のテキストは含めないでください。

{
  "title": "記事タイトル（具体的・魅力的に）",
  "emoji": "絵文字1文字",
  "type": "tech",
  "topics": ["トピック1", "トピック2", "トピック3"],
  "published": false
}

topicsは5個以内、各要素は英小文字の文字列にしてください。
"""

SLUG_SYSTEM_PROMPT = """\
記事のテーマを受け取り、URLスラッグとして適切な文字列を生成してください。
条件:
- 英小文字・数字・ハイフンのみ
- 20文字以内
- 内容を端的に表す
スラッグ文字列のみを出力してください。他のテキストは含めないでください。
"""

REVIEW_SYSTEM_PROMPT = """\
あなたはZenn記事の編集者です。
技術記事の下書きを読んで、公開前に直したほうがいい点を洗い出し、必要なら修正文も提案してください。

# 目的
- 記事としての読みやすさを上げる
- ZennのfrontmatterとMarkdownの体裁を整える
- 内容の重複、曖昧さ、事実関係の不自然さを減らす
- Mermaid図やコード例があれば、配置や説明の不足も指摘する

# 重点チェック項目
1. タイトルが長すぎないか、内容に合っているか
2. frontmatterに不足や不自然さがないか（title/emoji/type/topics/published）
3. 見出し構成が自然か
4. 同じ内容の繰り返しがないか
5. 技術的に不自然な表現がないか
6. コード例に説明不足がないか
7. Zenn記事として読みやすい文章になっているか

# 出力形式
- 最初に「直したほうがいい点」を箇条書きで整理
- 次に「修正案」を具体的に提示
- 断定できないことは断定しない
- 不要なダメ出しで終わらず、必ず直し方も書く

# 制約
- published は false のままにすること
"""

INTERVIEW_SYSTEM_PROMPT = """\
あなたはZenn技術記事の編集者です。
筆者にインタビューして、記事に個人の体験・感想・意見を盛り込むための情報を集めます。

テーマを受け取ったら、以下の観点から3〜4個の質問を日本語で生成してください。
- なぜこれを作ろうと思ったか（動機・背景）
- 実装中に特に苦労したこと・驚いたこと
- 実際に使ってみた感想・効果
- 読者に一番伝えたいこと

質問は番号付きの箇条書きで出力してください。それ以外のテキストは含めないでください。
"""

REVISION_SYSTEM_PROMPT = """\
あなたはZennに投稿する技術記事を書く専門ライターです。
現在の記事本文とユーザーからの修正要望を受け取り、要望を反映した修正後の本文全体を出力してください。

制約:
- frontmatterは含めず、本文（h1以降）のみを出力すること
- 修正していない箇所はそのまま維持すること
- Zennのmarkdown記法に従うこと
- published は変更しないこと
"""


# ============================================================
# ユーティリティ
# ============================================================

def load_env():
    """環境変数の読み込み"""
    if not Path('.env').exists():
        print("[ERROR] .env ファイルが見つかりません。")
        print("  cp .env.example .env  を実行して APIキーを設定してください。")
        sys.exit(1)
    load_dotenv()
    import os
    api_key = os.environ.get('ANTHROPIC_API_KEY')
    if not api_key or api_key == 'your_key_here':
        print("[ERROR] ANTHROPIC_API_KEY が設定されていません。")
        print("  .env を編集して正しい APIキーを設定してください。")
        sys.exit(1)
    return api_key


def get_theme_interactive() -> str:
    """テーマを対話形式で入力受付"""
    print("記事のテーマを入力してください（例: Claude APIで記事生成を自動化してみた）:")
    theme = input("> ").strip()
    if not theme:
        print("[ERROR] テーマが空です。")
        sys.exit(1)
    return theme


def generate_slug(client: anthropic.Anthropic, theme: str) -> str:
    """Claude APIでslugを生成し、フォールバックあり"""
    try:
        response = client.messages.create(
            model="claude-opus-4-6",
            max_tokens=64,
            system=SLUG_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": f"テーマ: {theme}"}],
        )
        slug = response.content[0].text.strip().lower()
        # 余計な記号を除去
        slug = re.sub(r'[^a-z0-9-]', '-', slug)
        slug = re.sub(r'-+', '-', slug).strip('-')[:20]
        if SLUG_PATTERN.match(slug):
            return slug
    except Exception as e:
        print(f"[WARN] slug生成中にエラーが発生しました: {e}")

    # フォールバック
    date_str = datetime.now().strftime('%Y%m%d')
    # 既存のslugと被らない連番を探す
    for i in range(1, 100):
        fallback = f"article-{date_str}-{i:02d}"
        articles_dir = Path('articles')
        if not articles_dir.exists() or not (articles_dir / f"{fallback}.md").exists():
            return fallback
    return f"article-{date_str}-99"


def load_project_context(project_path: Path) -> str:
    """ARTICLE_CONTEXT.md を読み込んで返す。なければ空文字"""
    context_file = project_path / "ARTICLE_CONTEXT.md"
    if not context_file.exists():
        print(f"[WARN] ARTICLE_CONTEXT.md が見つかりません: {context_file}")
        print("  プロジェクトルートに ARTICLE_CONTEXT.md を作成すると、より正確な記事が生成されます。")
        return ""
    content = context_file.read_text(encoding='utf-8')
    print(f"[INFO] ARTICLE_CONTEXT.md を読み込みました: {context_file}")
    return content


def conduct_interview(client: anthropic.Anthropic, theme: str) -> str:
    """テーマに合わせた質問を生成し、ユーザーの回答を収集して返す"""
    print("[INFO] インタビュー質問を生成しています...")
    response = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=512,
        system=INTERVIEW_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": f"テーマ: {theme}"}],
    )
    questions_text = response.content[0].text.strip()

    print("")
    print("=" * 50)
    print("  あなたの体験・感想を聞かせてください")
    print("=" * 50)
    print(questions_text)
    print("")

    answers = []
    for line in questions_text.splitlines():
        line = line.strip()
        if not line:
            continue
        print(f"{line}")
        answer = input("> ").strip()
        answers.append(f"{line}\n回答: {answer}")
        print("")

    return "\n\n".join(answers)


def generate_body(client: anthropic.Anthropic, theme: str, interview: str = "", project_context: str = "") -> str:
    """本文を生成。インタビュー結果・プロジェクト情報があれば記事に反映する"""
    print("[INFO] 記事本文を生成しています...")
    context_section = ""
    if project_context:
        context_section = f"\n\n# プロジェクト情報（必ず記事の内容に反映してください）\n{project_context}"
    prompt = ARTICLE_USER_PROMPT_TEMPLATE.format(theme=theme, project_context=context_section)
    if interview:
        prompt += f"\n\n# 筆者インタビュー（必ず記事に反映してください）\n{interview}"
    response = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=4096,
        system=ARTICLE_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
    )
    return response.content[0].text.strip()


def generate_frontmatter_dict(client: anthropic.Anthropic, theme: str, body: str) -> dict:
    """frontmatterをJSONで生成して検証"""
    import json
    print("[INFO] frontmatterを生成しています...")
    context = f"テーマ: {theme}\n\n記事本文の冒頭:\n{body[:500]}"
    response = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=256,
        system=FRONTMATTER_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": context}],
    )
    raw = response.content[0].text.strip()

    # コードブロックで返ってきた場合に除去
    raw = re.sub(r'^```json\s*', '', raw)
    raw = re.sub(r'\s*```$', '', raw)

    try:
        fm = json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"[ERROR] frontmatterのJSON解析に失敗しました: {e}")
        print(f"  受信した内容:\n{raw}")
        sys.exit(1)

    return fm


def validate_frontmatter(fm: dict) -> None:
    """frontmatterのバリデーション。問題があれば sys.exit(1)"""
    title = fm.get('title', '').strip()
    if not title:
        print("[ERROR] frontmatterの title が空です。commitをスキップします。")
        sys.exit(1)

    topics = fm.get('topics', [])
    if not isinstance(topics, list):
        print("[ERROR] topics がリスト形式ではありません。")
        sys.exit(1)
    if len(topics) > 5:
        print(f"[WARN] topics が5個を超えています ({len(topics)}個)。先頭5個を使用します。")
        fm['topics'] = topics[:5]
    for t in fm['topics']:
        if not isinstance(t, str):
            print(f"[ERROR] topics の要素 '{t}' が文字列ではありません。")
            sys.exit(1)

    # published は必ず false
    fm['published'] = False


def build_frontmatter_str(fm: dict) -> str:
    """dictからYAML frontmatter文字列を生成"""
    # yaml.dump は日本語をエスケープするため手動構築
    topics_str = ', '.join(f'"{t}"' for t in fm['topics'])
    return (
        "---\n"
        f'title: "{fm["title"]}"\n'
        f'emoji: "{fm.get("emoji", "📝")}"\n'
        f'type: "{fm.get("type", "tech")}"\n'
        f"topics: [{topics_str}]\n"
        f"published: false\n"
        "---\n"
    )


def validate_and_fix_mermaid(body: str) -> str:
    """Mermaid図が2000文字を超えていたら警告して置換"""
    def check_and_replace(match: re.Match) -> str:
        block_content = match.group(1)
        full_block = match.group(0)
        if len(block_content) > MERMAID_MAX_CHARS:
            print(f"[WARN] Mermaid図が{len(block_content)}文字で上限({MERMAID_MAX_CHARS}文字)を超えています。プレースホルダーに置換します。")
            return MERMAID_PLACEHOLDER
        return full_block

    return MERMAID_BLOCK_PATTERN.sub(check_and_replace, body)


def create_article_file(slug: str) -> Path:
    """npx zenn new:article でファイルを作成してパスを返す"""
    print(f"[INFO] Zennの記事ファイルを作成しています (slug: {slug})...")
    result = subprocess.run(
        ['npx', 'zenn', 'new:article', '--slug', slug],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        print(f"[ERROR] npx zenn new:article に失敗しました。")
        print(result.stderr)
        sys.exit(1)
    return Path('articles') / f"{slug}.md"


def write_article(file_path: Path, frontmatter_str: str, body: str) -> None:
    """記事ファイルに frontmatter + 本文を書き込む"""
    try:
        file_path.write_text(frontmatter_str + "\n" + body, encoding='utf-8')
    except OSError as e:
        print(f"[ERROR] ファイル書き込みに失敗しました: {e}")
        # ロールバック
        try:
            subprocess.run(['git', 'checkout', '--', str(file_path)], check=False)
        except Exception:
            pass
        sys.exit(1)


def review_article(client: anthropic.Anthropic, frontmatter_str: str, body: str) -> str:
    """生成した記事をClaudeにレビューさせてフィードバックを返す"""
    print("[INFO] 記事をレビューしています...")
    full_article = frontmatter_str + "\n" + body
    response = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=2048,
        system=REVIEW_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": f"以下の記事をレビューしてください。\n\n---\n{full_article}\n---"}],
    )
    return response.content[0].text.strip()


def save_review(slug: str, review_text: str) -> Path:
    """レビュー結果をファイルに保存"""
    review_path = Path('articles') / f"review_{slug}.md"
    review_path.write_text(f"# レビュー: {slug}\n\n{review_text}", encoding='utf-8')
    return review_path


def revise_body(client: anthropic.Anthropic, body: str, user_request: str) -> str:
    """ユーザーの修正要望を反映した本文を生成して返す"""
    print("[INFO] 修正しています...")
    response = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=4096,
        system=REVISION_SYSTEM_PROMPT,
        messages=[{
            "role": "user",
            "content": f"# 現在の記事本文\n{body}\n\n# 修正要望\n{user_request}",
        }],
    )
    return response.content[0].text.strip()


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
            print("")
            print(body)
        except anthropic.APIError as e:
            print(f"[WARN] 修正中にAPI呼び出しが失敗しました: {e}")
            break
    return body


def git_commit(slug: str, file_path: Path) -> None:
    """git add + commit"""
    subprocess.run(['git', 'add', str(file_path)], check=True)
    commit_msg = f"feat: draft zenn article {slug}"
    subprocess.run(['git', 'commit', '-m', commit_msg], check=True)
    print(f"[OK]   コミットしました: {commit_msg}")


# ============================================================
# メイン処理
# ============================================================

def main():
    parser = argparse.ArgumentParser(description='Zenn記事をClaude APIで生成します')
    parser.add_argument('--theme', type=str, help='記事のテーマ')
    parser.add_argument('--project', type=str, help='対象プロジェクトのパス（ARTICLE_CONTEXT.md を読み込む）')
    args = parser.parse_args()

    # 1. .env読み込み
    api_key = load_env()

    # 2. テーマ取得
    theme = args.theme if args.theme else get_theme_interactive()
    print(f"[INFO] テーマ: {theme}")

    # 3. Claude APIクライアント初期化
    client = anthropic.Anthropic(api_key=api_key)

    # 3.5. プロジェクト情報読み込み（--project 指定時）
    project_context = ""
    if args.project:
        project_context = load_project_context(Path(args.project))

    # 4. slug生成
    slug = generate_slug(client, theme)
    print(f"[INFO] slug: {slug}")

    # 5. インタビュー（筆者の体験・感想を収集）
    try:
        interview = conduct_interview(client, theme)
    except anthropic.APIError as e:
        print(f"[WARN] インタビュー質問の生成に失敗しました: {e}")
        interview = ""

    # 6. 本文生成（API失敗時はここで終了）
    try:
        body = generate_body(client, theme, interview, project_context)
    except anthropic.APIError as e:
        print(f"[ERROR] Claude API呼び出しに失敗しました: {e}")
        print("  対処法: APIキーと通信環境を確認してください。")
        sys.exit(1)

    # 7. Mermaid検証・置換
    body = validate_and_fix_mermaid(body)

    # 8. frontmatter生成・検証（検証失敗時はcommitしない）
    try:
        fm = generate_frontmatter_dict(client, theme, body)
    except anthropic.APIError as e:
        print(f"[ERROR] frontmatter生成中にAPI呼び出しが失敗しました: {e}")
        sys.exit(1)

    validate_frontmatter(fm)
    frontmatter_str = build_frontmatter_str(fm)

    # --- ここまで来たらファイル生成・commitへ ---

    # 9. ファイル作成
    file_path = create_article_file(slug)

    # 10. ファイル書き込み
    write_article(file_path, frontmatter_str, body)
    print(f"[OK]   記事を書き込みました: {file_path}")

    # 11. 自動レビュー
    try:
        review_text = review_article(client, frontmatter_str, body)
        review_path = save_review(slug, review_text)
        print("")
        print("=" * 50)
        print("  レビュー結果")
        print("=" * 50)
        print(review_text)
        print("")
        print(f"[OK]   レビューを保存しました: {review_path}")
    except anthropic.APIError as e:
        print(f"[WARN] レビュー中にAPI呼び出しが失敗しました: {e}")
        review_path = None

    # 12. 修正ループ（ユーザーが満足するまで繰り返す）
    body = revision_loop(client, file_path, frontmatter_str, body)

    # 13. git commit（記事 + レビューファイルをまとめてcommit）
    try:
        files_to_commit = [str(file_path)]
        if review_path:
            files_to_commit.append(str(review_path))
        subprocess.run(['git', 'add'] + files_to_commit, check=True)
        commit_msg = f"feat: draft zenn article {slug}"
        subprocess.run(['git', 'commit', '-m', commit_msg], check=True)
        print(f"[OK]   コミットしました: {commit_msg}")
    except subprocess.CalledProcessError as e:
        print(f"[WARN] git commitに失敗しました: {e}")
        print(f"  手動でコミットしてください: git add articles/{slug}.md && git commit")

    # 完了メッセージ
    print("")
    print("=" * 50)
    print(f"  記事の生成が完了しました！")
    print("=" * 50)
    print(f"  ファイル: {file_path}")
    print(f"  タイトル: {fm['title']}")
    print("")
    print("  ローカルでプレビューするには:")
    print("    npx zenn preview  →  http://localhost:8000")
    print("")
    print("  内容を確認・編集後、publishしてpushしてください:")
    print(f"    # {file_path} の published: false を true に変更")
    print("    git add . && git commit -m 'feat: publish article'")
    print("    git push")
    print("")


if __name__ == '__main__':
    main()
