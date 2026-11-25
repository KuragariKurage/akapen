import importlib.util
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

CLAUDE_DIR = Path(__file__).resolve().parents[1]
HOOK_PATH = CLAUDE_DIR / "hooks" / "ja-banned-words.py"
RULE_PATH = CLAUDE_DIR / "rules" / "ja-banned-words.md"
SLACK_SEND = "mcp__plugin_slack_slack__slack_send_message"
MESSAGE_HEADER = (
    "禁止語が含まれています（~/.claude/rules/ja-banned-words.md）。"
    "表に従って書き直してください。"
)
STOP_INSTRUCTION = "直前の返答のうち、該当する文だけを言い換えて示し直してください。"


@pytest.fixture(scope="module")
def hook() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ja_banned_words", HOOK_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def run_hook(mode: str, stdin: str, rule_path: Path) -> str:
    result = subprocess.run(
        [sys.executable, str(HOOK_PATH), mode],
        input=stdin,
        capture_output=True,
        check=False,
        text=True,
        encoding="utf-8",
        env={**os.environ, "JA_BANNED_WORDS_RULE": str(rule_path)},
        timeout=5,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    return result.stdout


def send_payload(mode: str, payload: dict, rule_path: Path) -> dict | None:
    stdout = run_hook(mode, json.dumps(payload), rule_path)
    return json.loads(stdout) if stdout else None


def tool_payload(name: str, **tool_input: object) -> dict:
    return {"tool_name": name, "tool_input": tool_input}


def denial_reason(output: dict | None) -> str:
    assert output is not None
    decision = output["hookSpecificOutput"]
    assert decision["hookEventName"] == "PreToolUse"
    assert decision["permissionDecision"] == "deny"
    return decision["permissionDecisionReason"]


def block_reason(output: dict | None) -> str:
    assert output is not None
    assert output["decision"] == "block"
    return output["reason"]


def text_record(role: str, text: str, **fields: object) -> dict:
    return {
        "type": role,
        "message": {"content": [{"type": "text", "text": text}]},
        **fields,
    }


def write_transcript(path: Path, *records: dict) -> dict:
    path.write_text(
        "\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8"
    )
    return {"transcript_path": str(path), "stop_hook_active": False}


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
        ("〜の段（処理の工程）", "lint の段で失敗する。"),
        ("片方", "片方を選ぶ。"),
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
        "処理の段階",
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
    text = f"「{word}」"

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


def test_hook_labels_match_the_real_rule_table(hook: ModuleType) -> None:
    # Arrange
    markdown = RULE_PATH.read_text(encoding="utf-8")
    rows = [
        line.split("|")[1].strip()
        for line in markdown.splitlines()
        if line.startswith("| ")
    ]
    assert rows.pop(0) == "書かない語"

    # Act
    hook_labels = {rule.label for rule in hook.RULES}

    # Assert
    assert hook_labels == set(rows)


@pytest.mark.parametrize("rule_content", [None, "Unparsable rules", "valid"])
def test_reports_hits_with_suggestions_only_when_the_rule_table_is_available(
    tmp_path: Path, rule_content: str | None
) -> None:
    # Arrange
    rule_path = tmp_path / "rules.md"
    if rule_content == "valid":
        rule_content = "| 書かない語 | 意味に合わせた書き方 |\n| --- | --- |\n| 版 | リリース番号 |\n"
    if rule_content is not None:
        rule_path.write_text(rule_content, encoding="utf-8")

    # Act
    output = send_payload(
        "post-edit",
        tool_payload("Write", file_path="docs.md", content="新版"),
        rule_path,
    )

    # Assert
    expected = "- 「版」 L1: 新版"
    if rule_content is not None and "| 版 |" in rule_content:
        expected += " → リリース番号"
    assert block_reason(output).splitlines() == [MESSAGE_HEADER, expected]


def test_post_edit_blocks_a_markdown_write(tmp_path: Path) -> None:
    # Arrange
    payload = tool_payload("Write", file_path="docs/guide.md", content="新版を出す")

    # Act
    output = send_payload("post-edit", payload, tmp_path / "rules.md")

    # Assert
    assert "「版」" in block_reason(output)


def test_post_edit_scans_the_edit_replacement(tmp_path: Path) -> None:
    # Arrange
    payload = tool_payload(
        "Edit",
        file_path="docs/guide.md",
        old_string="テストを実行する",
        new_string="版",
    )

    # Act
    output = send_payload("post-edit", payload, tmp_path / "rules.md")

    # Assert
    assert "「版」" in block_reason(output)


@pytest.mark.parametrize(
    "file_path",
    [
        "app.py",
        "rules/ja-banned-words.md",
        "ja-banned-words.py",
        "test_ja_banned_words.py",
        "node_modules/guide.md",
        ".git/docs/guide.md",
        "project/dist/guide.md",
        "project/build/guide.md",
    ],
)
def test_post_edit_ignores_excluded_paths(tmp_path: Path, file_path: str) -> None:
    # Arrange
    payload = tool_payload("Write", file_path=file_path, content="新版")

    # Act
    output = send_payload("post-edit", payload, tmp_path / "rules.md")

    # Assert
    assert output is None


@pytest.mark.parametrize(
    ("content", "options", "blocked"),
    [
        ("新版", {"action": "publish"}, True),
        ("新版", {}, True),
        ("新しいバージョン", {"action": "publish"}, False),
        ("新版", {"action": "list"}, False),
        ("新版", {"action": "publish", "asset": True}, False),
    ],
)
def test_artifact_checks_only_published_document_content(
    tmp_path: Path, content: str, options: dict, blocked: bool
) -> None:
    # Arrange
    artifact = tmp_path / "artifact.html"
    artifact.write_text(f"<p>{content}</p>", encoding="utf-8")
    payload = tool_payload("Artifact", file_path=str(artifact), **options)

    # Act
    output = send_payload("pre-tool", payload, tmp_path / "rules.md")

    # Assert
    if blocked:
        assert "「版」" in denial_reason(output)
    else:
        assert output is None


def test_pre_tool_ignores_an_unreadable_artifact(tmp_path: Path) -> None:
    # Arrange
    payload = tool_payload("Artifact", file_path=str(tmp_path / "missing.html"))

    # Act
    output = send_payload("pre-tool", payload, tmp_path / "rules.md")

    # Assert
    assert output is None


def test_pre_tool_denies_slack_messages_with_banned_words(tmp_path: Path) -> None:
    # Arrange
    payload = tool_payload(SLACK_SEND, text="新版", blocks=[{"text": {"text": "関所"}}])

    # Act
    output = send_payload("pre-tool", payload, tmp_path / "rules.md")

    # Assert
    assert [line.split(" L")[0] for line in denial_reason(output).splitlines()[1:]] == [
        "- 「版」",
        "- 「関所」",
    ]


@pytest.mark.parametrize(
    ("command", "blocked"),
    [
        ("gh pr create --body '新版を出す'", True),
        ("gh issue comment --body '新版を出す'", True),
        ("grep 版 file", False),
        ("gh pr view 版", False),
    ],
)
def test_bash_checks_only_github_publish_commands(
    tmp_path: Path, command: str, blocked: bool
) -> None:
    # Arrange
    payload = tool_payload("Bash", command=command)

    # Act
    output = send_payload("pre-tool", payload, tmp_path / "rules.md")

    # Assert
    if blocked:
        assert "「版」" in denial_reason(output)
    else:
        assert output is None


def test_stop_blocks_assistant_text_after_the_latest_user_message(
    tmp_path: Path,
) -> None:
    # Arrange
    payload = write_transcript(
        tmp_path / "transcript.jsonl",
        {"type": "user", "message": {"content": "continue"}},
        text_record("assistant", "新版"),
    )

    # Act
    output = send_payload("stop", payload, tmp_path / "rules.md")

    # Assert
    reason = block_reason(output)
    assert "「版」" in reason
    assert reason.endswith(STOP_INSTRUCTION)


def test_stop_allows_completion_on_the_second_stop_attempt(tmp_path: Path) -> None:
    # Arrange
    payload = write_transcript(
        tmp_path / "transcript.jsonl",
        text_record("user", "continue"),
        text_record("assistant", "版"),
    )
    payload["stop_hook_active"] = True

    # Act
    output = send_payload("stop", payload, tmp_path / "rules.md")

    # Assert
    assert output is None


def test_stop_detects_a_word_split_across_adjacent_text_blocks(tmp_path: Path) -> None:
    # Arrange
    payload = write_transcript(
        tmp_path / "transcript.jsonl",
        text_record("user", "continue"),
        {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "text", "text": "関"},
                    {"type": "text", "text": "所"},
                ]
            },
        },
    )

    # Act
    output = send_payload("stop", payload, tmp_path / "rules.md")

    # Assert
    assert "「関所」" in block_reason(output)


def test_stop_ignores_text_before_the_latest_genuine_user_message(
    tmp_path: Path,
) -> None:
    # Arrange
    payload = write_transcript(
        tmp_path / "transcript.jsonl",
        text_record("user", "continue"),
        text_record("assistant", "版"),
        text_record("user", "もう一度"),
        text_record("assistant", "正常に完了"),
    )

    # Act
    output = send_payload("stop", payload, tmp_path / "rules.md")

    # Assert
    assert output is None


def test_stop_keeps_assistant_text_across_tool_results_and_sidechain_users(
    tmp_path: Path,
) -> None:
    # Arrange
    payload = write_transcript(
        tmp_path / "transcript.jsonl",
        text_record("user", "continue"),
        text_record("assistant", "新版"),
        {
            "type": "user",
            "message": {"content": [{"type": "tool_result", "content": "床"}]},
        },
        text_record("user", "unrelated", isSidechain=True),
        text_record("assistant", "関所", isSidechain=True),
        text_record("assistant", "正常に完了"),
    )

    # Act
    output = send_payload("stop", payload, tmp_path / "rules.md")

    # Assert
    reason = block_reason(output)
    assert "「版」" in reason and "関所" not in reason and "床" not in reason


def test_stop_allows_completion_when_the_transcript_is_missing(tmp_path: Path) -> None:
    # Arrange
    payload = {
        "transcript_path": str(tmp_path / "missing.jsonl"),
        "stop_hook_active": False,
    }

    # Act
    output = send_payload("stop", payload, tmp_path / "rules.md")

    # Assert
    assert output is None


@pytest.mark.parametrize("invalid_record", ["{malformed", '{"type": "user"}'])
def test_stop_allows_completion_when_the_transcript_is_malformed(
    tmp_path: Path, invalid_record: str
) -> None:
    # Arrange
    path = tmp_path / "transcript.jsonl"
    payload = write_transcript(
        path, text_record("user", "continue"), text_record("assistant", "新版")
    )
    with path.open("a", encoding="utf-8") as stream:
        stream.write(invalid_record + "\n")

    # Act
    output = send_payload("stop", payload, tmp_path / "rules.md")

    # Assert
    assert output is None


@pytest.mark.parametrize("mode", ["post-edit", "pre-tool", "stop"])
@pytest.mark.parametrize("stdin", ["{malformed", "{}", "null"])
def test_entrypoint_exits_silently_for_invalid_payloads(
    tmp_path: Path, mode: str, stdin: str
) -> None:
    # Arrange
    missing_rule = tmp_path / "rules.md"

    # Act
    stdout = run_hook(mode, stdin, missing_rule)

    # Assert
    assert stdout == ""


@pytest.fixture
def codex_call(tmp_path: Path) -> Callable[..., dict | None]:
    def call(event: str, **fields: object) -> dict | None:
        mode = {"PreToolUse": "pre-tool", "PostToolUse": "post-edit"}.get(event, "stop")
        payload = {
            "session_id": "session-1",
            "transcript_path": None,
            "cwd": str(tmp_path),
            "model": "codex",
            "turn_id": "turn-1",
            "hook_event_name": event,
            **({"tool_use_id": "tool-1"} if event != "Stop" else {}),
            **fields,
        }
        return send_payload(mode, payload, tmp_path / "rules.md")

    return call


@pytest.mark.parametrize(
    ("patch_body", "expected"),
    [
        ("*** Add File: a.md\n+Guide\n+Clean\u2028新版", "「版」 L2: Clean\u2028新版"),
        ("*** Update File: a.md\n@@\n 関所\n-新版\n+New guide", None),
        ("*** Add File: a.py\n+# 新版", None),
        ("*** Add File: a.md\n+新版\n*** Add File: b.py\n+clean", "「版」 L1: 新版"),
        ("*** Add File: a.md\n+clean\n*** Add File: b.py\n+新版", None),
        ("*** Update File: a.py\n*** Move to: b.md\n@@\n+新版", "「版」 L1: 新版"),
        ("*** Update File: a.md\n*** Move to: b.py\n@@\n+新版", None),
        ("*** Update File: a.md\n*** Move to: build/b.md\n@@\n+新版", None),
        ("*** Delete File: docs/新版.md", None),
        ("*** Add File: rules/ja-banned-words.md\n+新版", None),
        (None, None),
        (["新版"], None),
    ],
    ids=[
        "blocks_banned_words_added_to_markdown",
        "ignores_removed_and_context_lines",
        "ignores_python_files",
        "blocks_a_document_change_in_a_mixed_patch",
        "allows_a_non_document_change_in_a_mixed_patch",
        "checks_a_move_to_a_document",
        "ignores_a_move_to_a_python_file",
        "ignores_a_move_into_build",
        "ignores_deleted_documents",
        "ignores_the_rule_file",
        "ignores_a_missing_command",
        "ignores_a_non_string_command",
    ],
)
def test_codex_patch_checks_only_added_document_lines(
    codex_call: Callable[..., dict | None], patch_body: object, expected: str | None
) -> None:
    # Arrange
    command = patch_body
    if isinstance(patch_body, str):
        command = f"*** Begin Patch\n{patch_body}\n*** End Patch"
    fields = {"command": command} if command is not None else {}
    tool = tool_payload("apply_patch", **fields)
    # Act
    output = codex_call("PostToolUse", **tool)
    # Assert
    if expected is None:
        assert output is None
    else:
        assert expected in block_reason(output)


@pytest.mark.parametrize(
    ("message", "active", "has_transcript", "blocked"),
    [
        ("新版", False, False, True),
        ("clean", False, False, False),
        (None, False, False, False),
        ("新版", True, False, False),
        (None, None, True, True),
        ("", None, True, False),
    ],
    ids=[
        "blocks_banned_words",
        "allows_clean_text",
        "allows_null_without_transcript",
        "allows_active_stop",
        "uses_transcript_for_null_with_no_active_flag",
        "uses_empty_string_instead_of_transcript",
    ],
)
def test_codex_stop_checks_the_last_assistant_message(
    codex_call: Callable[..., dict | None],
    tmp_path: Path,
    message: str | None,
    active: bool | None,
    has_transcript: bool,
    blocked: bool,
) -> None:
    # Arrange
    fields: dict[str, object] = {"last_assistant_message": message}
    if active is not None:
        fields["stop_hook_active"] = active
    if has_transcript:
        path = tmp_path / "turn.jsonl"
        assistant = text_record("assistant", "新版")
        write_transcript(path, text_record("user", "start"), assistant)
        fields["transcript_path"] = str(path)
    # Act
    output = codex_call("Stop", **fields)
    # Assert
    if blocked:
        reason = block_reason(output)
        assert "「版」" in reason and reason.splitlines()[-1] == STOP_INSTRUCTION
    else:
        assert output is None


@pytest.mark.parametrize(
    "tool",
    [
        tool_payload("Bash", command="gh pr create --body '新版'"),
        tool_payload("mcp__linear__save_issue", title="New issue", description="新版"),
    ],
    ids=["denies_github_publication", "denies_linear_issue"],
)
def test_codex_pre_tool_denies_publication_with_banned_words(
    codex_call: Callable[..., dict | None], tool: dict
) -> None:
    # Arrange
    event = "PreToolUse"
    # Act
    output = codex_call(event, **tool)
    # Assert
    assert "「版」" in denial_reason(output)
