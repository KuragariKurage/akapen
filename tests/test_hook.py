import json
import os
import re
import shutil
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest
from support import TEMPLATE_RULES, run_hook

SLACK_SEND = "mcp__plugin_slack_slack__slack_send_message"
MESSAGE_HEADER = (
    "修正が必要な箇所があります。各行の → に続く説明に従って書き直してください。\n"
    "語を差し替えるだけで済ませず、文として書き直してください。数値、否定、条件は変えないでください。\n"
    "指す対象が文脈から決まらない語は、言い換えを選ばずに利用者へ確認してください。\n"
)
PROMPT_HEADER = "日本語で書くときは次の語を使わない: "
PREVIOUS_HITS_HEADER = (
    "前回の返答で次の語を使った。前の返答は言い直さず、今回から使わない: "
)


SMALL_RULES = """
[[word]]
label = "版"
pattern = "版"
suggestion = "バージョン"
hits = ["新版"]

[[word]]
label = "単位（単独の名詞として）"
pattern = "単位"
filter = "standalone-noun"
suggestion = "まとまり、範囲、粒度"
hits = ["判定の単位を変える"]

[[word]]
label = "関所"
pattern = "関所"
suggestion = "ゲート"
hits = ["関所を設ける"]

[[word]]
label = "床"
pattern = "床"
suggestion = "下限"
hits = ["スコアの床"]
"""


def real_rules(directory: Path) -> Path:
    return Path(shutil.copyfile(TEMPLATE_RULES, directory / "rules.toml"))


def small_rules(directory: Path) -> Path:
    path = directory / "rules.toml"
    path.write_text(SMALL_RULES, encoding="utf-8")
    return path


def send_payload(
    mode: str,
    payload: dict[str, object],
    rule_path: Path,
    state_dir: Path | None = None,
) -> dict | None:
    stdout = run_hook(mode, json.dumps(payload), rule_path, state_dir)
    if not stdout:
        return None
    output = json.loads(stdout)
    assert isinstance(output, dict)
    return output


def prompt_lines(output: dict | None) -> list[str]:
    assert output is not None
    context = output["hookSpecificOutput"]
    assert context["hookEventName"] == "UserPromptSubmit"
    lines = [
        line
        for line in context["additionalContext"].split("\n")
        if not line.startswith("次の書き方をしない: ")
    ]
    assert lines[0].startswith(PROMPT_HEADER)
    return lines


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
    return {
        "session_id": "session-1",
        "transcript_path": str(path),
        "stop_hook_active": False,
    }


@pytest.mark.parametrize(
    "text", ["「孤児」と書かず", "『版』", "「版数」", "「1234567版」", "「版『語』」"]
)
def test_ignores_short_japanese_quote_mentions(tmp_path: Path, text: str) -> None:
    # Arrange
    payload = tool_payload("Write", file_path="guide.md", content=text)

    # Act
    output = send_payload("post-edit", payload, real_rules(tmp_path))

    # Assert
    assert output is None


@pytest.mark.parametrize(
    ("text", "match"),
    [("「最終決定だけ載せろ」と言われた", "載せ"), ("「版\n」", "版")],
)
def test_reports_words_in_quotes_outside_the_short_same_line_limit(
    tmp_path: Path, text: str, match: str
) -> None:
    # Arrange
    payload = tool_payload("Write", file_path="guide.md", content=text)

    # Act
    output = send_payload("post-edit", payload, real_rules(tmp_path))

    # Assert
    assert f"「{match}」" in block_reason(output)


def test_post_edit_blocks_a_markdown_write(tmp_path: Path) -> None:
    # Arrange
    payload = tool_payload("Write", file_path="docs/guide.md", content="新版を出す")

    # Act
    output = send_payload("post-edit", payload, real_rules(tmp_path))

    # Assert
    assert "「版」" in block_reason(output)


def first_template_word_with_hits() -> dict:
    words = tomllib.loads(TEMPLATE_RULES.read_text(encoding="utf-8"))["word"]
    return next(entry for entry in words if entry.get("hits"))


def test_post_edit_blocks_a_markdown_write_with_the_entrys_suggestion(
    tmp_path: Path,
) -> None:
    # Arrange
    entry = first_template_word_with_hits()
    payload = tool_payload("Write", file_path="docs/guide.md", content=entry["hits"][0])

    # Act
    output = send_payload("post-edit", payload, real_rules(tmp_path))

    # Assert
    reason = block_reason(output)
    assert reason.startswith(MESSAGE_HEADER)
    assert (
        reason.removeprefix(MESSAGE_HEADER)
        .splitlines()[0]
        .endswith(f" → {entry['suggestion']}")
    )
    assert "~/.claude" not in reason


@pytest.mark.parametrize("mode", ["post-edit", "pre-tool"])
def test_a_blocked_edit_or_publication_starts_with_the_three_line_header(
    tmp_path: Path, mode: str
) -> None:
    # Arrange
    rules = small_rules(tmp_path)
    draft = tmp_path / "draft.md"
    text = "新版を出す。"
    draft.write_text(text, encoding="utf-8")
    edit = tool_payload("Write", file_path=str(draft), content=text)
    publication = tool_payload("Bash", command=f"gh pr create --body '{text}'")

    # Act
    output = send_payload(mode, edit if mode == "post-edit" else publication, rules)

    # Assert
    reason = block_reason(output) if mode == "post-edit" else denial_reason(output)
    assert reason.startswith(MESSAGE_HEADER + "- 「版」")


def test_post_edit_scans_the_edit_replacement(tmp_path: Path) -> None:
    # Arrange
    payload = tool_payload(
        "Edit",
        file_path="docs/guide.md",
        old_string="テストを実行する",
        new_string="版",
    )

    # Act
    output = send_payload("post-edit", payload, real_rules(tmp_path))

    # Assert
    assert "「版」" in block_reason(output)


@pytest.mark.parametrize(
    "file_path",
    [
        "app.py",
        "rules/ja-banned-words.md",
        "ja-banned-words.py",
        "test_ja_banned_words.py",
        "src/akapen/data/review_page.html",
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
    output = send_payload("post-edit", payload, real_rules(tmp_path))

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
    output = send_payload("pre-tool", payload, real_rules(tmp_path))

    # Assert
    if blocked:
        assert "「版」" in denial_reason(output)
    else:
        assert output is None


def test_pre_tool_ignores_an_unreadable_artifact(tmp_path: Path) -> None:
    # Arrange
    payload = tool_payload("Artifact", file_path=str(tmp_path / "missing.html"))

    # Act
    output = send_payload("pre-tool", payload, real_rules(tmp_path))

    # Assert
    assert output is None


def test_pre_tool_denies_slack_messages_with_banned_words(tmp_path: Path) -> None:
    # Arrange
    payload = tool_payload(SLACK_SEND, text="新版", blocks=[{"text": {"text": "関所"}}])

    # Act
    output = send_payload("pre-tool", payload, real_rules(tmp_path))

    # Assert
    details = denial_reason(output).removeprefix(MESSAGE_HEADER).splitlines()
    assert [line.split(" L")[0] for line in details] == [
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
    output = send_payload("pre-tool", payload, real_rules(tmp_path))

    # Assert
    if blocked:
        assert "「版」" in denial_reason(output)
    else:
        assert output is None


@pytest.fixture
def session_rule(tmp_path: Path) -> Path:
    return small_rules(tmp_path)


def test_prompt_lists_every_template_word_even_without_session_history(
    tmp_path: Path,
) -> None:
    # Arrange
    payload: dict[str, object] = {}

    # Act
    lines = prompt_lines(send_payload("prompt", payload, real_rules(tmp_path)))

    # Assert
    assert lines[1:] == [
        "修正を勧めるルール（元の文を残してもよい）",
        "太字ラベルの箇条書き → 本文と重複するラベルは外す。期限や担当者など、項目名と値を並べるときは残してよい",
        "「〜は〜。」を名詞で言い切る → 「出力先は既存の Slack チャンネルにする」「省略時は共通値を使う」のように述語まで書く。表のセルや箇条書きを名詞句で書くときは句点を付けない",
        "一文に埋もれた 3 つ以上の列挙 → 並べる事柄が 3 つ以上あって一文が長いときは箇条書きにする。短い語の並びは読点のままでよい",
        "60 字以上の文 → 読み返さずに意味が取れるかを確認し、取れなければ 2 文に分ける",
        "根拠のないぼかし → 事実なら言い切る。不確かなら、何が未確認かを書く",
        "「見る」で確認をぼかす → 「アサートする」「確認する」「検証する」のように、行う操作を名指して書く。画面やログを目で読む操作はそのまま書いてよい",
    ]
    word_list = lines[0].removeprefix(PROMPT_HEADER)
    words = word_list.split("、")
    labels = [
        entry["label"] for entry in tomllib.loads(TEMPLATE_RULES.read_text())["word"]
    ]
    expected = [
        part.strip().removeprefix("〜")
        for label in labels
        for part in re.sub(r"（[^）]*）", "", label).split("、")
    ]
    assert words == list(dict.fromkeys(expected))
    assert not set("()（）〜").intersection(word_list)
    assert len(words) == len(set(words))


@pytest.mark.parametrize("io_encoding", ["utf-8", "ascii"])
def test_prompt_prints_japanese_words_unescaped_regardless_of_locale(
    tmp_path: Path, io_encoding: str
) -> None:
    # Arrange
    rules = small_rules(tmp_path)

    # Act
    stdout = run_hook("prompt", "{}", rules, env={"PYTHONIOENCODING": io_encoding})

    # Assert
    assert "\\u" not in stdout
    assert "関所" in stdout
    assert "関所" in json.loads(stdout)["hookSpecificOutput"]["additionalContext"]


def test_stop_silently_records_the_word_and_prompt_includes_its_suggestion(
    session_rule: Path,
) -> None:
    # Arrange
    session = {"session_id": "session-1"}

    # Act
    stopped = send_payload(
        "stop",
        {**session, "last_assistant_message": "判定の単位を変える"},
        session_rule,
    )
    prompted = send_payload("prompt", session, session_rule)

    # Assert
    assert stopped is None
    assert prompt_lines(prompted)[1:] == [
        PREVIOUS_HITS_HEADER + "`単位` → まとまり、範囲、粒度"
    ]


def test_prompt_mentions_previous_hits_only_once(session_rule: Path) -> None:
    # Arrange
    session = {"session_id": "session-1"}
    send_payload("stop", {**session, "last_assistant_message": "新版"}, session_rule)

    # Act
    first = send_payload("prompt", session, session_rule)
    second = send_payload("prompt", session, session_rule)

    # Assert
    assert len(prompt_lines(first)) == 2
    assert prompt_lines(second) == prompt_lines(first)[:1]


def test_prompt_lists_each_word_once_across_multiple_stops(session_rule: Path) -> None:
    # Arrange
    session = {"session_id": "session-1"}

    # Act
    send_payload("stop", {**session, "last_assistant_message": "新版"}, session_rule)
    send_payload(
        "stop", {**session, "last_assistant_message": "版と関所"}, session_rule
    )
    prompted = send_payload("prompt", session, session_rule)

    # Assert
    assert prompt_lines(prompted)[1:] == [
        PREVIOUS_HITS_HEADER + "`版` → バージョン / `関所` → ゲート"
    ]


@pytest.mark.parametrize(
    "payload",
    [
        {
            "session_id": "session-1",
            "stop_hook_active": True,
            "last_assistant_message": "版",
        },
        {"session_id": "session-1", "last_assistant_message": "clean"},
        {"last_assistant_message": "版"},
        {"session_id": "", "last_assistant_message": "版"},
    ],
)
def test_stop_skips_recording_when_active_clean_or_missing_session(
    session_rule: Path, payload: dict[str, object]
) -> None:
    # Arrange
    state_dir = session_rule.parent / "state"

    # Act
    stopped = send_payload("stop", payload, session_rule, state_dir)

    # Assert
    assert stopped is None
    assert list(state_dir.glob("*.json")) == []


@pytest.mark.parametrize(
    ("session_id", "other_id", "filename"),
    [("session-1", "session-2", "session-1"), ("../A/中", "___A__", "___A__")],
)
def test_prompt_only_consumes_the_current_sessions_hits(
    session_rule: Path, session_id: str, other_id: str, filename: str
) -> None:
    # Arrange
    state_dir = session_rule.parent / "state"
    session = {"session_id": session_id}
    send_payload("stop", {**session, "last_assistant_message": "新版"}, session_rule)

    # Act
    other_session = {"session_id": other_id}
    other = send_payload("prompt", other_session, session_rule)
    record_available = (state_dir / f"{filename}.json").is_file()
    send_payload(
        "stop", {**other_session, "last_assistant_message": "関所"}, session_rule
    )
    same = send_payload("prompt", session, session_rule)
    other_with_hits = send_payload("prompt", other_session, session_rule)

    # Assert
    assert len(prompt_lines(other)) == 1
    assert record_available
    assert prompt_lines(same)[1:] == [PREVIOUS_HITS_HEADER + "`版` → バージョン"]
    assert prompt_lines(other_with_hits)[1:] == [
        PREVIOUS_HITS_HEADER + "`関所` → ゲート"
    ]
    assert not (state_dir / f"{filename}.json").exists()


@pytest.mark.parametrize(
    "corrupt_content", ["{broken", '{"session-1": {"版": null}}', "fifo", None]
)
def test_hooks_proceed_when_the_state_is_corrupt_or_unwritable(
    session_rule: Path, corrupt_content: str | None
) -> None:
    # Arrange
    state_dir = session_rule.parent / "state"
    session = {"session_id": "session-1"}
    if corrupt_content is None:
        state_dir.touch()
    else:
        state_dir.mkdir()
        record_path = state_dir / "session-1.json"
        if corrupt_content == "fifo":
            os.mkfifo(record_path)
        else:
            record_path.write_text(corrupt_content, encoding="utf-8")

    # Act
    before = send_payload("prompt", session, session_rule, state_dir)
    stopped = send_payload(
        "stop", {**session, "last_assistant_message": "新版"}, session_rule, state_dir
    )
    after = send_payload("prompt", session, session_rule, state_dir)

    # Assert
    assert len(prompt_lines(before)) == 1
    assert stopped is None
    expected = [PREVIOUS_HITS_HEADER + "`版` → バージョン"] if corrupt_content else []
    assert prompt_lines(after)[1:] == expected


@pytest.mark.parametrize("stdin", ["{malformed", "", "null", "[]", '{"prompt": NaN}'])
def test_prompt_exits_silently_for_missing_or_invalid_stdin(
    tmp_path: Path, stdin: str
) -> None:
    # Arrange
    rules = real_rules(tmp_path)

    # Act
    stdout = run_hook("prompt", stdin, rules)

    # Assert
    assert stdout == ""


def test_stop_records_a_word_split_across_adjacent_transcript_blocks(
    tmp_path: Path,
) -> None:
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

    rule_path = small_rules(tmp_path)

    # Act
    stopped = send_payload("stop", payload, rule_path)
    prompted = send_payload("prompt", {"session_id": "session-1"}, rule_path)

    # Assert
    assert stopped is None
    assert prompt_lines(prompted)[1] == PREVIOUS_HITS_HEADER + "`関所` → ゲート"


def test_stop_ignores_text_before_the_latest_genuine_user_message(
    tmp_path: Path,
) -> None:
    # Arrange
    payload = write_transcript(
        tmp_path / "transcript.jsonl",
        text_record("user", "continue"),
        text_record("assistant", "版"),
        {"type": "user", "message": {"content": "もう一度"}},
        text_record("assistant", "正常に完了"),
    )

    rule_path = small_rules(tmp_path)

    # Act
    stopped = send_payload("stop", payload, rule_path)
    prompted = send_payload("prompt", {"session_id": "session-1"}, rule_path)

    # Assert
    assert stopped is None
    assert len(prompt_lines(prompted)) == 1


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

    rule_path = small_rules(tmp_path)

    # Act
    stopped = send_payload("stop", payload, rule_path)
    prompted = send_payload("prompt", {"session_id": "session-1"}, rule_path)

    # Assert
    assert stopped is None
    assert prompt_lines(prompted)[1] == PREVIOUS_HITS_HEADER + "`版` → バージョン"


def test_stop_skips_recording_when_the_transcript_is_missing(tmp_path: Path) -> None:
    # Arrange
    payload = {
        "session_id": "session-1",
        "transcript_path": str(tmp_path / "missing.jsonl"),
        "stop_hook_active": False,
    }

    rule_path = small_rules(tmp_path)

    # Act
    stopped = send_payload("stop", payload, rule_path)
    prompted = send_payload("prompt", {"session_id": "session-1"}, rule_path)

    # Assert
    assert stopped is None
    assert len(prompt_lines(prompted)) == 1


@pytest.mark.parametrize("invalid_record", ["{malformed", '{"type": "user"}'])
def test_stop_skips_recording_when_the_transcript_is_malformed(
    tmp_path: Path, invalid_record: str
) -> None:
    # Arrange
    path = tmp_path / "transcript.jsonl"
    payload = write_transcript(
        path, text_record("user", "continue"), text_record("assistant", "新版")
    )
    with path.open("a", encoding="utf-8") as stream:
        stream.write(invalid_record + "\n")

    rule_path = small_rules(tmp_path)

    # Act
    stopped = send_payload("stop", payload, rule_path)
    prompted = send_payload("prompt", {"session_id": "session-1"}, rule_path)

    # Assert
    assert stopped is None
    assert len(prompt_lines(prompted)) == 1


@pytest.mark.parametrize("mode", ["post-edit", "pre-tool", "stop"])
@pytest.mark.parametrize("stdin", ["{malformed", "{}", "null"])
def test_entrypoint_exits_silently_for_invalid_payloads(
    tmp_path: Path, mode: str, stdin: str
) -> None:
    # Arrange
    rules = real_rules(tmp_path)

    # Act
    stdout = run_hook(mode, stdin, rules)

    # Assert
    assert stdout == ""


@pytest.fixture
def codex_call(tmp_path: Path) -> Callable[..., dict | None]:
    def call(event: str, **fields: object) -> dict | None:
        mode = {
            "PreToolUse": "pre-tool",
            "PostToolUse": "post-edit",
            "Stop": "stop",
            "UserPromptSubmit": "prompt",
        }[event]
        payload = {
            "session_id": "session-1",
            "transcript_path": None,
            "cwd": str(tmp_path),
            "model": "codex",
            "turn_id": "turn-1",
            "hook_event_name": event,
            **({"tool_use_id": "tool-1"} if mode in {"pre-tool", "post-edit"} else {}),
            **fields,
        }
        return send_payload(mode, payload, small_rules(tmp_path))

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
    ("message", "reminder"),
    [
        ("新版", "`版` → バージョン"),
        ("", None),
        ("clean", None),
        (None, "`関所` → ゲート"),
    ],
)
def test_codex_stop_prefers_the_last_assistant_message(
    codex_call: Callable[..., dict | None],
    tmp_path: Path,
    message: str | None,
    reminder: str | None,
) -> None:
    # Arrange
    transcript = write_transcript(
        tmp_path / "turn.jsonl",
        text_record("user", "start"),
        text_record("assistant", "関所"),
    )

    # Act
    stopped = codex_call("Stop", last_assistant_message=message, **transcript)
    prompted = codex_call("UserPromptSubmit", prompt="continue")

    # Assert
    assert stopped is None
    expected = [PREVIOUS_HITS_HEADER + reminder] if reminder else []
    assert prompt_lines(prompted)[1:] == expected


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
