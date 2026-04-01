#!/usr/bin/env python3
"""
generate_devlog_article.py — 制作過程記事生成
チャット履歴・実行ログから「企画・設計編」「実装・ハマり編」の2記事をZenn形式で生成する
"""

import argparse
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import anthropic
from dotenv import load_dotenv

# generate_article.py の共通関数を再利用
from generate_article import (
    MERMAID_BLOCK_PATTERN,
    MERMAID_MAX_CHARS,
    MERMAID_PLACEHOLDER,
    SLUG_PATTERN,
    build_frontmatter_str,
    create_article_file,
    generate_frontmatter_dict,
    generate_slug,
    git_commit,
    load_env,
    validate_and_fix_mermaid,
    validate_frontmatter,
    write_article,
)

# ============================================================
# プロンプト定義
# ============================================================

DEVLOG_GITLOG_SYSTEM = """\
あなたはZennに投稿する技術記事を書くライターです。
提供されるのは、エンジニアがClaude Codeを使ってプロジェクトを開発した際のgitコミット履歴とプロジェクト情報です。
開発の流れ・意思決定・試行錯誤を読み取り、読者が追体験できる制作過程記事にしてください。
frontmatterは含めず、本文（h1以降）のみを出力してください。
"""

DEVLOG_GITLOG_USER_TEMPLATE = """\
以下のプロジェクト情報とgitコミット履歴を素材に、Claude Codeを使った開発の制作過程をZenn記事にしてください。

--- プロジェクト情報 ---
{project_context}

--- gitコミット履歴 ---
{git_log}

構成の目安:
- 何を作ろうとしたか（背景・動機）
- Claude Codeとの対話で開発が進む過程（コミット履歴から読み取る）
- 実装の工夫・詰まったポイント
- 完成した機能の全体像
- 感想・振り返り

文字数: 2000〜3000字程度
"""

DEVLOG_CHAT_SYSTEM = """\
あなたはZennに投稿する技術記事を書くライターです。
提供されるのは、エンジニアがAIと対話しながらツールを設計した際のチャット履歴です。
失敗・試行錯誤・気づきを正直に書き、読者の共感を得る記事にしてください。
frontmatterは含めず、本文（h1以降）のみを出力してください。
"""

DEVLOG_CHAT_USER_TEMPLATE = """\
以下のチャット履歴を素材に、Zenn記事を書いてください。

--- チャット履歴 ---
{chat_log}

構成の目安:
- 何を作ろうとしたか（背景・動機）
- AIとの対話で設計が固まっていく過程
- 最終的に決まった設計・構成
- 対話を通じた気づきや学び
- まとめ

文字数: 1500〜2500字程度
"""

DEVLOG_LOG_SYSTEM = """\
あなたはZennに投稿する技術記事を書くライターです。
提供されるのは、Claude Codeにコードを生成させた際のターミナル実行ログです。
うまくいった点・ハマった点・試行錯誤を具体的に描写してください。
frontmatterは含めず、本文（h1以降）のみを出力してください。
"""

DEVLOG_LOG_USER_TEMPLATE = """\
以下の実行ログを素材に、Zenn記事を書いてください。

--- 実行ログ ---
{execution_log}

構成の目安:
- 環境構築の流れ
- Claude Codeが生成したコードの概要
- 実際に動かしてみた結果
- ハマったポイントと解決策
- 完成した仕組みの全体像（Mermaidで図示）
- 感想・次にやりたいこと

文字数: 2000〜3000字程度
"""

# ============================================================
# プロジェクト情報・git log 取得
# ============================================================

def load_project_context(project_path: Path) -> str:
    """ARTICLE_CONTEXT.md を読み込んで返す"""
    context_file = project_path / "ARTICLE_CONTEXT.md"
    if not context_file.exists():
        print(f"[WARN] ARTICLE_CONTEXT.md が見つかりません: {context_file}")
        return "（ARTICLE_CONTEXT.md なし）"
    content = context_file.read_text(encoding='utf-8')
    print(f"[INFO] ARTICLE_CONTEXT.md を読み込みました")
    return content


def load_git_log(project_path: Path, max_chars: int = 6000) -> str:
    """git log --stat を取得して返す"""
    result = subprocess.run(
        ['git', '-C', str(project_path), 'log', '--stat', '--no-merges', '--format=### %h %s (%ad)%n%b', '--date=short'],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        print(f"[WARN] git log の取得に失敗しました: {result.stderr.strip()}")
        return "（git log 取得失敗）"
    log = result.stdout.strip()
    if len(log) > max_chars:
        log = log[:max_chars] + "\n...(以降省略)"
    print(f"[INFO] git log を取得しました（{len(log)}文字）")
    return log


# ============================================================
# 記事生成共通フロー
# ============================================================

def generate_devlog_body(
    client: anthropic.Anthropic,
    system_prompt: str,
    user_prompt: str,
    label: str,
) -> str:
    """devlog記事の本文を生成"""
    print(f"[INFO] {label} 本文を生成しています...")
    response = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=4096,
        system=system_prompt,
        messages=[{"role": "user", "content": user_prompt}],
    )
    return response.content[0].text.strip()


def process_and_commit_article(
    client: anthropic.Anthropic,
    theme: str,
    body: str,
    label: str,
) -> bool:
    """frontmatter生成・検証・ファイル作成・commitを実行。成功時 True を返す"""
    # Mermaid検証
    body = validate_and_fix_mermaid(body)

    # frontmatter生成・検証
    try:
        fm = generate_frontmatter_dict(client, theme, body)
    except anthropic.APIError as e:
        print(f"[ERROR] {label}: frontmatter生成中にAPI呼び出しが失敗しました: {e}")
        return False

    validate_frontmatter(fm)
    frontmatter_str = build_frontmatter_str(fm)

    # slug生成
    slug = generate_slug(client, theme)
    print(f"[INFO] {label} slug: {slug}")

    # ファイル作成・書き込み
    file_path = create_article_file(slug)
    write_article(file_path, frontmatter_str, body)
    print(f"[OK]   {label} 記事を書き込みました: {file_path}")

    # git commit
    try:
        git_commit(slug, file_path)
    except subprocess.CalledProcessError as e:
        print(f"[WARN] {label}: git commitに失敗しました: {e}")

    print(f"[OK]   {label} 完了: {file_path} (タイトル: {fm['title']})")
    return True


# ============================================================
# メイン処理
# ============================================================

def main():
    parser = argparse.ArgumentParser(
        description='チャット履歴・実行ログ・git logからZenn制作過程記事を生成します'
    )
    parser.add_argument(
        '--project', metavar='PROJECT_DIR',
        help='対象プロジェクトのパス（ARTICLE_CONTEXT.md + git log を素材にする）'
    )
    parser.add_argument(
        '--chat', metavar='CHAT_LOG_FILE',
        help='チャット履歴テキストファイルのパス（企画・設計編の素材）'
    )
    parser.add_argument(
        '--log', metavar='SESSION_LOG_FILE',
        help='実行ログファイルのパス（実装・ハマり編の素材）'
    )
    args = parser.parse_args()

    if not args.project and not args.chat and not args.log:
        print("[ERROR] --project / --chat / --log のいずれかは必須です。")
        parser.print_help()
        sys.exit(1)

    # 1. .env読み込み
    api_key = load_env()
    client = anthropic.Anthropic(api_key=api_key)

    results = []

    # ----------------------------------------------------------
    # 記事① プロジェクト制作過程編（git log + ARTICLE_CONTEXT.md から）
    # ----------------------------------------------------------
    if args.project:
        project_path = Path(args.project)
        if not project_path.exists():
            print(f"[WARN] プロジェクトディレクトリが見つかりません: {project_path} → スキップします")
        else:
            project_context = load_project_context(project_path)
            git_log = load_git_log(project_path)
            theme_project = f"Claude Codeで開発した制作過程（{project_path.name}）"
            try:
                body = generate_devlog_body(
                    client,
                    DEVLOG_GITLOG_SYSTEM,
                    DEVLOG_GITLOG_USER_TEMPLATE.format(
                        project_context=project_context,
                        git_log=git_log,
                    ),
                    "制作過程編",
                )
                ok = process_and_commit_article(client, theme_project, body, "制作過程編")
                results.append(("制作過程編", ok))
            except anthropic.APIError as e:
                print(f"[ERROR] 制作過程編: API呼び出しに失敗しました: {e}")
                results.append(("制作過程編", False))

    # ----------------------------------------------------------
    # 記事② 企画・設計編（チャット履歴から）
    # ----------------------------------------------------------
    if args.chat:
        chat_path = Path(args.chat)
        if not chat_path.exists():
            print(f"[WARN] チャット履歴ファイルが見つかりません: {chat_path} → スキップします")
        else:
            chat_log = chat_path.read_text(encoding='utf-8', errors='replace')
            theme_chat = "AIとの対話でツールを設計した記録（企画・設計編）"
            try:
                body = generate_devlog_body(
                    client,
                    DEVLOG_CHAT_SYSTEM,
                    DEVLOG_CHAT_USER_TEMPLATE.format(chat_log=chat_log[:8000]),
                    "企画・設計編",
                )
                ok = process_and_commit_article(client, theme_chat, body, "企画・設計編")
                results.append(("企画・設計編", ok))
            except anthropic.APIError as e:
                print(f"[ERROR] 企画・設計編: API呼び出しに失敗しました: {e}")
                results.append(("企画・設計編", False))

    # ----------------------------------------------------------
    # 記事② 実装・ハマり編（実行ログから）
    # ----------------------------------------------------------
    if args.log:
        log_path = Path(args.log)
        if not log_path.exists():
            print(f"[WARN] 実行ログファイルが見つかりません: {log_path} → スキップします")
        else:
            execution_log = log_path.read_text(encoding='utf-8', errors='replace')
            theme_log = "Claude Codeでコードを生成して実装した記録（実装・ハマり編）"
            try:
                body = generate_devlog_body(
                    client,
                    DEVLOG_LOG_SYSTEM,
                    DEVLOG_LOG_USER_TEMPLATE.format(execution_log=execution_log[:8000]),
                    "実装・ハマり編",
                )
                ok = process_and_commit_article(client, theme_log, body, "実装・ハマり編")
                results.append(("実装・ハマり編", ok))
            except anthropic.APIError as e:
                print(f"[ERROR] 実装・ハマり編: API呼び出しに失敗しました: {e}")
                results.append(("実装・ハマり編", False))

    # ----------------------------------------------------------
    # 結果サマリー
    # ----------------------------------------------------------
    print("")
    print("=" * 50)
    print("  制作過程記事の生成が完了しました")
    print("=" * 50)
    for label, ok in results:
        status = "✓ 成功" if ok else "✗ 失敗"
        print(f"  {status}: {label}")
    print("")
    print("  内容確認後、published: false → true に変更して push してください:")
    print("    npx zenn preview  →  http://localhost:8000")
    print("")


if __name__ == '__main__':
    main()
