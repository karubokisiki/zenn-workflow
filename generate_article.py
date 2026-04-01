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

# コード例のルール
- 「実際のソースコード」セクションが提供されている場合、コード例はそのコードをそのまま引用すること
- 架空の関数名・変数名・ライブラリは使わないこと
- コードを省略する場合は「# ... 省略 ...」とコメントで明示すること
- コードブロックの言語指定は必ず ```python を使うこと（```py は使わない）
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
技術記事の下書きを読んで、問題点を修正した完成版を出力してください。

# 必ず修正するチェック項目
1. タイトルが60字を超えている → 短縮する
2. frontmatterのtopicsに日本語が含まれている → 英小文字に変換する
3. 本文冒頭にfrontmatterのtitleと同内容の # 見出しがある → 削除する
4. 見出し構成が不自然・重複している → 整理する
5. 同じ内容の繰り返しがある → 削除する
6. 技術的に不自然な表現・架空のコード例がある → 修正または注記を追加する
7. Zenn記事として読みにくい文章がある → 整える
8. client.messages.create() を使うコード例に system パラメータがない → 追加する（省略する場合は「# systemプロンプトは省略」などコメントを入れる）

# 重要な制約
- プロジェクト情報（ARTICLE_CONTEXT.md）に記載されているモデル名・ライブラリ名・バージョンは正しい情報として扱い、絶対に変更しないこと
- 技術的な事実（使用モデル・技術スタック・ファイル名等）はプロジェクト情報を唯一の正とし、それ以外の判断で上書きしないこと

# 出力形式
以下の形式で必ず出力すること：

## 修正サマリー
（箇条書きで修正した点を列挙）

---CORRECTED ARTICLE---
（修正済みのfrontmatter + 本文全体をそのまま出力）

# 制約
- published は false のままにすること
- 修正サマリーと記事本文の間には必ず「---CORRECTED ARTICLE---」を入れること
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
    """ARTICLE_CONTEXT.md と着目ソースファイルを読み込んで返す"""
    context_file = project_path / "ARTICLE_CONTEXT.md"
    if not context_file.exists():
        print(f"[WARN] ARTICLE_CONTEXT.md が見つかりません: {context_file}")
        print("  プロジェクトルートに ARTICLE_CONTEXT.md を作成すると、より正確な記事が生成されます。")
        return ""

    content = context_file.read_text(encoding='utf-8')
    print(f"[INFO] ARTICLE_CONTEXT.md を読み込みました: {context_file}")

    # 「着目すべきソースファイル」セクションのファイルを読み込んで追記
    source_files = _parse_source_files(content)
    if source_files:
        source_sections = []
        for rel_path in source_files:
            abs_path = project_path / rel_path
            if not abs_path.exists():
                print(f"[WARN] ソースファイルが見つかりません: {abs_path} → スキップ")
                continue
            file_content = abs_path.read_text(encoding='utf-8', errors='ignore')
            ext = abs_path.suffix.lstrip('.')
            source_sections.append(f"### {rel_path}\n```{ext}\n{file_content}\n```")
            print(f"[INFO] ソースファイルを読み込みました: {rel_path}")
        if source_sections:
            content += "\n\n## 実際のソースコード（コード例はこちらをそのまま使うこと）\n\n"
            content += "\n\n".join(source_sections)

    return content


def _parse_source_files(context_text: str) -> list[str]:
    """ARTICLE_CONTEXT.md の「着目すべきソースファイル」セクションからパスを抽出"""
    files = []
    in_section = False
    for line in context_text.splitlines():
        if line.strip() == "## 着目すべきソースファイル":
            in_section = True
            continue
        if in_section:
            if line.startswith("## "):
                break  # 次のセクションに入ったら終了
            # "- path/to/file.py" または "- path/to/file.py  # コメント" 形式
            stripped = line.strip()
            if stripped.startswith("- "):
                path = stripped[2:].split("#")[0].strip()
                if path:
                    files.append(path)
    return files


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


def auto_fix_body(body: str, fm: dict) -> tuple[str, list[str]]:
    """ルールベースで本文を自動修正する。修正済み本文と修正ログのタプルを返す"""
    fixes = []

    # 冒頭のh1見出しがfrontmatterのtitleと重複していれば削除
    title = fm.get('title', '')
    lines = body.splitlines()
    if lines and lines[0].startswith('# '):
        h1_text = lines[0][2:].strip()
        # タイトルと完全一致、または80%以上の文字が共通する場合に削除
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


def review_and_rewrite(client: anthropic.Anthropic, frontmatter_str: str, body: str) -> tuple[str, str, str]:
    """レビュー＋自動修正版を生成して返す。(修正サマリー, 修正済みfrontmatter, 修正済み本文) のタプル"""
    print("[INFO] 記事をレビュー・自動修正しています...")
    full_article = frontmatter_str + "\n" + body
    response = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=6000,
        system=REVIEW_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": f"以下の記事をレビューして修正版を出力してください。\n\n{full_article}"}],
    )
    raw = response.content[0].text.strip()

    # ---CORRECTED ARTICLE--- でサマリーと記事を分割
    separator = "---CORRECTED ARTICLE---"
    if separator in raw:
        summary, corrected = raw.split(separator, 1)
        corrected = corrected.strip()
    else:
        # セパレータがない場合は全体を修正版として扱う
        summary = "（修正サマリーの取得に失敗しました）"
        corrected = raw

    # frontmatterと本文を分離
    if corrected.startswith('---'):
        parts = corrected.split('---', 2)
        if len(parts) >= 3:
            new_frontmatter_str = f"---{parts[1]}---\n"
            new_body = parts[2].strip()
        else:
            new_frontmatter_str = frontmatter_str
            new_body = corrected
    else:
        new_frontmatter_str = frontmatter_str
        new_body = corrected

    return summary.strip(), new_frontmatter_str, new_body


def save_review(slug: str, summary: str) -> Path:
    """修正サマリーをファイルに保存（articles/ 外に置くことでZennに記事として認識されないようにする）"""
    reviews_dir = Path('reviews')
    reviews_dir.mkdir(exist_ok=True)
    review_path = reviews_dir / f"review_{slug}.md"
    review_path.write_text(f"# レビューサマリー: {slug}\n\n{summary}", encoding='utf-8')
    return review_path


def sanitize_text(text: str) -> str:
    """サロゲート文字など不正なUnicode文字を除去する"""
    return text.encode('utf-8', errors='ignore').decode('utf-8')


def revise_body(client: anthropic.Anthropic, body: str, user_request: str) -> str:
    """ユーザーの修正要望を反映した本文を生成して返す"""
    print("[INFO] 修正しています...")
    response = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=4096,
        system=REVISION_SYSTEM_PROMPT,
        messages=[{
            "role": "user",
            "content": sanitize_text(f"# 現在の記事本文\n{body}\n\n# 修正要望\n{user_request}"),
        }],
    )
    return response.content[0].text.strip()


def open_zenn_preview() -> subprocess.Popen:
    """npx zenn preview をバックグラウンドで起動してブラウザを開く（WSL対応）"""
    import time
    print("[INFO] Zenn プレビューを起動しています...")
    proc = subprocess.Popen(
        ['npx', 'zenn', 'preview'],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(3)  # サーバー起動待ち
    # WSL環境ではcmd.exe経由でブラウザを開く
    subprocess.run(
        ['cmd.exe', '/c', 'start', 'http://localhost:8000'],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    print("[OK]   ブラウザでプレビューを開きました: http://localhost:8000")
    return proc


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

    # 5. 本文生成（API失敗時はここで終了）
    try:
        body = generate_body(client, theme, project_context)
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

    # 10. ルールベース自動修正（h1削除・Mermaid \n除去）
    body, rule_fixes = auto_fix_body(body, fm)
    if rule_fixes:
        print("[INFO] ルールベース自動修正を適用しました:")
        for fix in rule_fixes:
            print(f"  - {fix}")

    # 11. AIレビュー＋自動修正
    review_path = None
    try:
        summary, frontmatter_str, body = review_and_rewrite(client, frontmatter_str, body)
        review_path = save_review(slug, summary)
        print("")
        print("=" * 50)
        print("  修正サマリー")
        print("=" * 50)
        print(summary)
        print("")
        print(f"[OK]   サマリーを保存しました: {review_path}")
    except anthropic.APIError as e:
        print(f"[WARN] レビュー中にAPI呼び出しが失敗しました: {e}")

    # 12. 修正済み記事をファイルに書き込み
    write_article(file_path, frontmatter_str, body)
    print(f"[OK]   修正済み記事を書き込みました: {file_path}")

    # 12. Zenn プレビュー起動（修正ループ前にブラウザで確認できるようにする）
    preview_proc = None
    try:
        preview_proc = open_zenn_preview()
    except Exception as e:
        print(f"[WARN] プレビューの起動に失敗しました: {e}")
        print("  手動で起動してください: npx zenn preview")

    # 13. 修正ループ（ユーザーが満足するまで繰り返す）
    body = revision_loop(client, file_path, frontmatter_str, body)

    # プレビューサーバーを終了
    if preview_proc:
        preview_proc.terminate()

    # 14. git commit（記事 + レビューファイルをまとめてcommit）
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
