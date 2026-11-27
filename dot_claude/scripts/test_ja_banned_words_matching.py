import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

CLAUDE_DIR = Path(__file__).resolve().parents[1]
HOOK_PATH = CLAUDE_DIR / "hooks" / "ja-banned-words.py"
RULE_PATH = CLAUDE_DIR / "rules" / "ja-banned-words.md"


@pytest.fixture(scope="module")
def hook() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ja_banned_words", HOOK_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("label", "sentence"),
    [
        ("確かめる、確かめ", "動作を確かめる。"),
        ("版", "新しい版を出す。"),
        ("写し、写す", "設定の写しを作る。"),
        ("白リスト、黒リスト", "黒リストに入れる。"),
        ("登録簿、台帳", "登録簿に記録する。"),
        ("入口、入り口", "API の入り口を追加する。"),
        ("受け口", "受け口を作る。"),
        ("関所", "CI に関所を設ける。"),
        ("網、安全網", "安全網を用意する。"),
        ("床", "スコアの床を決める。"),
        ("孤児", "孤児のファイルを削除する。"),
        ("辞書（対応表や dict の意味）", "辞書を参照する。"),
        ("生きた（経路、画面など）", "生きた経路を確認する。"),
        ("手番", "ユーザーの手番を待つ。"),
        ("単位（単独の名詞として）", "判定の単位を変える。"),
        ("連鎖", "失敗が連鎖する。"),
        ("落ちる、落ち", "テストが落ちる。"),
        ("当てる（変更や修正を）", "修正を当てる。"),
        ("載せる", "結果を載せる。"),
        ("印、目印、札", "目印を付ける。"),
        ("見張り、見張る", "プロセスを見張る。"),
        ("収集器、判定器、検査器", "検出器を実行する。"),
        ("継ぎ目", "処理の継ぎ目を確認する。"),
        ("雛形", "ひな型を使う。"),
        ("走らせる", "テストを走らせる。"),
        ("拾う", "変更を拾った。"),
        ("効く", "キャッシュが効く。"),
        ("効く", "設定が効いていない。"),
        ("試し打ち", "試し打ちをする。"),
        ("一手、次の一手、打ち手", "次の一手を考える。"),
        ("合図", "終了の合図を送る。"),
        ("残骸", "設定の残骸がある。"),
        ("控え（コピーの意味）", "設定の控えを残す。"),
        ("段（手順やステップの意味）", "lint の段で失敗する。"),
        ("段（手順やステップの意味）", "3 段で確認する。"),
        ("段（手順やステップの意味）", "1 段目の結果を見る。"),
        ("段（手順やステップの意味）", "二段目に進む。"),
        ("段（手順やステップの意味）", "段は、build と deploy の順。"),
        ("段（手順やステップの意味）", "段を分ける。"),
        ("片方", "片方を選ぶ。"),
        ("部品（システムの構成要素の意味）", "照合の部品を作る。"),
        ("部品（システムの構成要素の意味）", "部品が増える。"),
        ("終端（イベントやストリームの最後の意味）", "終端イベントを受け取る。"),
        ("終端（イベントやストリームの最後の意味）", "SSE の終端まで待つ。"),
        ("通し（最初から最後までの確認の意味）", "通しで動作を確認する。"),
        ("表（データベースのテーブルの意味）", "監査の表に行を足す。"),
        ("鍵（資格情報や認証情報の意味）", "API の鍵を作り直す。"),
        ("警報", "失敗に警報を付ける。"),
        ("向き先", "スケジュールの向き先を変える。"),
        ("突き合わせ", "記録を突き合わせる。"),
        ("置き場、置き場所", "ログの置き場を決める。"),
        ("穴（抜けや欠陥の意味）", "設計に穴がある。"),
        ("仕込む、仕込み", "テスト用の画面に違反を仕込む。"),
        ("仕込む、仕込み", "仕込まれた関数が実行される。"),
        ("巻き戻す、巻き戻し", "トランザクションを巻き戻す。"),
        ("巻き戻す、巻き戻し", "イメージが巻き戻った。"),
        ("素の（拡張や加工のないものの意味）", "素の PostgreSQL で試す。"),
        ("素の（拡張や加工のないものの意味）", "依存のない、素の HTML にする。"),
        ("道具", "検証の道具を作る。"),
        ("通りすがり", "通りすがりで気づいた点を書く。"),
        ("閉じ込める", "権限を関数の中に閉じ込める。"),
    ],
)
def test_reports_the_label_for_each_banned_word(
    hook: ModuleType, label: str, sentence: str
) -> None:
    # Arrange
    text = sentence

    # Act
    hits = hook.find_hits(text)

    # Assert
    assert [hit.label for hit in hits] == [label]


@pytest.mark.parametrize(
    "word",
    [
        "出版",
        "版権",
        "版画",
        "版元",
        "図版",
        "版下",
        "網羅",
        "網膜",
        "網戸",
        "臨床",
        "起床",
        "病床",
        "温床",
        "床屋",
        "落ち着く",
        "落ち込む",
        "落ち度",
        "落ち合う",
        "抜け落ちる",
        "腑に落ちる",
        "割り当てる",
        "割当てる",
        "手当てする",
        "目当て",
        "引き当てる",
        "探り当てる",
        "言い当てる",
        "押し当てる",
        "矢印",
        "印刷",
        "印象",
        "調印",
        "刻印",
        "封印",
        "押印",
        "認印",
        "実印",
        "印鑑",
        "消印",
        "印字",
        "名札",
        "入札",
        "改札",
        "円札",
        "お札",
        "一手間",
        "一手に",
        "控えめ",
        "有効かどうか",
        "無効化する",
        "失効した",
        "発効する",
        "奏効した",
        "時効",
        "効果",
        "効率",
        "終端記号",
        "終端抵抗",
        "見通しが立つ",
        "通して実行する",
        "表に従って書く",
        "公開鍵",
        "秘密鍵",
        "鍵になるのは",
        "落とし穴",
        "穴埋め",
        "抜け穴",
        "要素の特定",
        "画素の色",
        "要素のスタイル",
        "処理の段階",
        "段落",
        "手段",
        "値段",
        "階段",
        "段差",
        "段取り",
        "一段と良くなる",
        "一段落する",
        "段ボール",
        "段々と",
        "前段の処理",
        "上段の表",
        "普段どおり",
        "格段に速い",
        "ステップ単位で",
        "ファイル 単位で",
        "処理単位で",
        "𠮷単位で",
        "A単位で",
        "2 単位で",
        "ー単位で",
        "ﾌｧｲﾙ単位で",
    ],
)
def test_ignores_each_exclusion_and_compound_use(hook: ModuleType, word: str) -> None:
    # Arrange
    text = word

    # Act
    hits = hook.find_hits(text)

    # Assert
    assert hits == []


@pytest.mark.parametrize(
    "text",
    [
        "Use `版`.",
        "Use ``a ` 版``.",
        "Use ``a\n版``.",
        "```markdown\n版\n```",
        "~~~~md\n~~~\n版\n~~~~",
        "   > 版",
        "Docs: https://example.com/版",
        "参照先はhttps://example.com/版",
        "Docs: https://example.com/path(版)",
        "Docs: https://example.com/?tags[]=版",
        "[Docs](https://example.com/版)",
        "<https://example.com/版>",
    ],
)
def test_ignores_markdown_code_quotes_and_urls(hook: ModuleType, text: str) -> None:
    # Arrange
    markdown = text

    # Act
    hits = hook.find_hits(markdown)

    # Assert
    assert hits == []


def test_reports_no_hits_in_empty_text(hook: ModuleType) -> None:
    # Arrange
    text = ""

    # Act
    hits = hook.find_hits(text)

    # Assert
    assert hits == []


def test_reports_all_hits_in_source_order_with_line_numbers(hook: ModuleType) -> None:
    # Arrange
    text = "版と関所\n> 床\n" + "a" * 55 + "テストが落ちる"

    # Act
    hits = hook.find_hits(text)

    # Assert
    assert [(hit.line, hit.matched) for hit in hits] == [
        (1, "版"),
        (1, "関所"),
        (3, "落ち"),
    ]
    assert hits[0].excerpt == "版と関所"
    assert len(hits[2].excerpt) <= 40 and "落ち" in hits[2].excerpt


def test_an_exclusion_only_suppresses_the_match_it_overlaps(hook: ModuleType) -> None:
    # Arrange
    text = "新版の出版"

    # Act
    hits = hook.find_hits(text)

    # Assert
    assert [hit.matched for hit in hits] == ["版"]


@pytest.mark.parametrize("prefix", ["", " ", "ファイル  ", "を", "、"])
def test_reports_standalone_unit_after_skipping_at_most_one_ascii_space(
    hook: ModuleType, prefix: str
) -> None:
    # Arrange
    text = f"{prefix}単位を指定する。"

    # Act
    hits = hook.find_hits(text)

    # Assert
    assert [hit.matched for hit in hits] == ["単位"]


def test_ignores_hidden_html_content_and_reports_visible_text(hook: ModuleType) -> None:
    # Arrange
    html = (
        '<SCRIPT>const x = "`版";</SCRIPT><style>.版{}</style>\n'
        '<pre><code>版</code>版</pre><code title="a>b">版</code>\n'
        '<p title="ここ > 版">clean</p>'
    )

    # Act
    hidden = hook.find_hits(html)
    visible = hook.find_hits(html + "<p>新版</p>")

    # Assert
    assert hidden == []
    assert [(hit.line, hit.matched) for hit in visible] == [(3, "版")]


def test_ignores_nested_html_and_still_scans_the_following_text(
    hook: ModuleType,
) -> None:
    # Arrange
    html = (
        '<pre><!-- </pre> --><script>const x = "</pre>";</script>'
        "<code><code>版</code>床</code>網</pre><p>関所</p>"
    )

    # Act
    hits = hook.find_hits(html)

    # Assert
    assert [hit.matched for hit in hits] == ["関所"]


def test_escaped_backticks_do_not_hide_visible_text(hook: ModuleType) -> None:
    # Arrange
    markdown = r"\`版\`"

    # Act
    hits = hook.find_hits(markdown)

    # Assert
    assert [hit.matched for hit in hits] == ["版"]


def test_inline_code_at_the_start_of_a_line_keeps_following_text_visible(
    hook: ModuleType,
) -> None:
    # Arrange
    markdown = "```網``` と 版\n関所"

    # Act
    hits = hook.find_hits(markdown)

    # Assert
    assert [(hit.line, hit.matched) for hit in hits] == [(1, "版"), (2, "関所")]


WORD_TABLE = "| 書かない語 | 意味に合わせた書き方 |"
USAGE_TABLE = "| しない書き方 | 代わりの書き方 |"
USAGE_LABEL = "見出しを文にする"
USAGE_PATTERN = r"^#{1,6} .+ました$"
USAGE_REMINDER = "次の書き方をしない: "


def table_labels(markdown: str, header: str) -> list[str]:
    lines = iter(markdown.splitlines())
    assert next((line for line in lines if line == header), None) == header
    assert next(lines).replace(" ", "") == "|---|---|"
    labels = []
    for line in lines:
        if not line.startswith("|"):
            break
        labels.append(line.split("|")[1].strip())
    return labels


def test_word_labels_match_the_table_and_usage_rules_appear_in_the_usage_table(
    hook: ModuleType,
) -> None:
    # Arrange
    markdown = RULE_PATH.read_text(encoding="utf-8")

    # Act
    word_labels = [rule.label for rule in hook.RULES]
    usage_labels = [rule.label for rule in hook.USAGE_RULES]

    # Assert
    assert word_labels == table_labels(markdown, WORD_TABLE)
    assert set(usage_labels) <= set(table_labels(markdown, USAGE_TABLE))


def test_usage_rules_match_visible_headings_without_matching_normal_lines(
    hook: ModuleType,
) -> None:
    # Arrange
    heading = "## 結果を確認しました"
    normal = "結果を確認しました"
    text = f"{heading}\n{normal}\n> {heading}\n```md\n{heading}\n```"
    usage_rules = (hook.rule(USAGE_LABEL, USAGE_PATTERN),)

    # Act
    hits = hook.find_hits(text, usage_rules=usage_rules)

    # Assert
    assert [(hit.line, hit.label) for hit in hits] == [(1, USAGE_LABEL)]


def test_prompt_lists_every_usage_table_label_without_regex_rules(
    tmp_path: Path,
) -> None:
    # Arrange
    path = tmp_path / "rules.md"
    second_label = "定型句で始める"
    path.write_text(
        f"{WORD_TABLE}\n|---|---|\n| 版 | バージョン |\n\n"
        f"{USAGE_TABLE}\n|---|---|\n"
        f"| {USAGE_LABEL} | 名詞句にします。 |\n"
        f"| {second_label} | 要点から始めます。 |\n",
        encoding="utf-8",
    )

    # Act
    reminder = json.loads(run_usage_hook("prompt", {}, path, with_regex=False))

    # Assert
    lines = reminder["hookSpecificOutput"]["additionalContext"].splitlines()
    assert lines[1:] == [USAGE_REMINDER + USAGE_LABEL + " / " + second_label]


def test_prompt_omits_the_usage_line_when_the_table_is_empty(
    tmp_path: Path,
) -> None:
    # Arrange
    path = tmp_path / "rules.md"
    path.write_text(f"{USAGE_TABLE}\n|---|---|\n", encoding="utf-8")

    # Act
    reminder = json.loads(run_usage_hook("prompt", {}, path))

    # Assert
    lines = reminder["hookSpecificOutput"]["additionalContext"].splitlines()
    assert len(lines) == 1


def test_prompt_uses_regex_labels_when_the_rule_file_cannot_be_read(
    tmp_path: Path,
) -> None:
    # Arrange
    path = tmp_path / "missing-rules.md"

    # Act
    reminder = json.loads(run_usage_hook("prompt", {}, path))

    # Assert
    lines = reminder["hookSpecificOutput"]["additionalContext"].splitlines()
    assert lines[1:] == [USAGE_REMINDER + USAGE_LABEL]


def run_usage_hook(
    mode: str, payload: dict[str, str], rule_path: Path, *, with_regex: bool = True
) -> str:
    driver = (
        "import runpy, sys\n"
        "hook = runpy.run_path(sys.argv.pop(1))\n"
        "usage = hook['rule'](sys.argv.pop(1), sys.argv.pop(1))\n"
        "raise SystemExit(hook['main'](usage_rules=(usage,)))"
    )
    command = [sys.executable, str(HOOK_PATH), mode]
    if with_regex:
        command = [
            sys.executable,
            "-c",
            driver,
            str(HOOK_PATH),
            USAGE_LABEL,
            USAGE_PATTERN,
            mode,
        ]
    result = subprocess.run(
        command,
        input=json.dumps(payload),
        capture_output=True,
        check=False,
        text=True,
        encoding="utf-8",
        env={
            **os.environ,
            "JA_BANNED_WORDS_RULE": str(rule_path),
            "JA_BANNED_WORDS_STATE_DIR": str(rule_path.parent / "state"),
        },
        timeout=5,
    )
    assert result.returncode == 0 and not result.stderr, result.stderr
    return result.stdout


def test_stop_reminds_once_using_the_usage_label_instead_of_the_matched_heading(
    tmp_path: Path,
) -> None:
    # Arrange
    path = tmp_path / "rules.md"
    path.write_text(
        f"{USAGE_TABLE}\n|---|---|\n| {USAGE_LABEL} | 名詞句にします。 |\n",
        encoding="utf-8",
    )
    session = {"session_id": "usage-session"}

    # Act
    stopped = run_usage_hook(
        "stop",
        {
            **session,
            "last_assistant_message": "## 結果を確認しました\n## 手順を見直しました",
        },
        path,
    )
    prompted = json.loads(run_usage_hook("prompt", session, path))
    prompted_again = json.loads(run_usage_hook("prompt", session, path))

    # Assert
    context = prompted["hookSpecificOutput"]["additionalContext"].splitlines()
    assert not stopped
    assert len(context) == 3 and context[2].endswith(
        f"`{USAGE_LABEL}` → 名詞句にします。"
    )
    assert "結果を確認しました" not in context[2]
    assert (
        prompted_again["hookSpecificOutput"]["additionalContext"].splitlines()
        == context[:2]
    )


def test_suggestions_include_both_tables_and_support_an_empty_usage_table(
    hook: ModuleType, tmp_path: Path
) -> None:
    # Arrange
    base = f"{WORD_TABLE}\n|---|---|\n| 版 | バージョン |\n\n{USAGE_TABLE}\n|---|---|\n"
    empty = tmp_path / "empty-usage.md"
    empty.write_text(base, encoding="utf-8")
    populated = tmp_path / "with-usage.md"
    populated.write_text(
        base + f"| {USAGE_LABEL} | 名詞句にします。 |\n", encoding="utf-8"
    )

    # Act
    word_suggestions = hook.load_suggestions(empty)
    both = hook.load_suggestions(populated)

    # Assert
    assert word_suggestions == {"版": "バージョン"}
    assert both == {**word_suggestions, USAGE_LABEL: "名詞句にします。"}


def test_suggestions_cut_overlong_rows_before_they_reach_the_prompt(
    hook: ModuleType, tmp_path: Path
) -> None:
    # Arrange
    rule = tmp_path / "long-row.md"
    rule.write_text(
        f"{WORD_TABLE}\n|---|---|\n| 版 | {'指示' * 200} |\n\n{USAGE_TABLE}\n|---|---|\n",
        encoding="utf-8",
    )

    # Act
    suggestions = hook.load_suggestions(rule)

    # Assert
    assert len(suggestions["版"]) == 120


@pytest.mark.parametrize(
    ("label", "line"),
    [
        ("太字ラベルの箇条書き", "- **原因**: 設定の誤り"),
        ("太字ラベルの箇条書き", "1. **マージ**：次のコマンドを使う"),
        ("「形」でぼかす", "設定を読む形にします。"),
        ("見出しに文や説明を続ける", "## 提案: 設定を分ける"),
        ("見出しに文や説明を続ける", "## 原因は、設定の誤りだった"),
        ("範囲をぼかす「まわり」", "設定まわりを直す。"),
        ("範囲をぼかす「まわり」", "build まわりを直す。"),
        ("決まり文句の書き出し", "1 点、確認があります。"),
        ("太字の行を見出しにする", "**確認したこと**"),
        ("太字の行を見出しにする", "**次の作業**："),
        ("文全体を太字にする", "- **apply はまだ実行していません。** 確認が先です。"),
        ("文全体を太字にする", "結果として、**設定は反映されていません。**"),
        ("「次のとおりです」の予告", "確認した結果は次のとおりです。"),
        ("「次のとおりです」の予告", "変更点は以下のとおり。"),
    ],
)
def test_reports_the_label_for_each_detectable_writing_habit(
    hook: ModuleType, label: str, line: str
) -> None:
    # Arrange
    text = line

    # Act
    hits = hook.find_hits(text)

    # Assert
    assert [hit.label for hit in hits] == [label]


@pytest.mark.parametrize(
    "line",
    [
        "- 原因は設定の誤り",
        "強調した **語** だけの文",
        "## 原因",
        "## ログ（直近 7 日、本番）",
        "この形で進める。",
        "家の周りを歩く。",
        "ポイントは 1 点だけです。",
        "- **確認したこと**",
        "**確認したこと** は 2 つある。",
        "**語** を強調した文です。**次**",
        "**apply** はまだ実行していません。",
        "次の手順で確認する。",
        "次のとおりに直す。",
    ],
)
def test_ignores_lines_without_the_writing_habits(hook: ModuleType, line: str) -> None:
    # Arrange
    text = line

    # Act
    hits = hook.find_hits(text)

    # Assert
    assert hits == []
