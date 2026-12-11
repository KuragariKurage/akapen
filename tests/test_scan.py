import hashlib
import json
from datetime import datetime
from pathlib import Path
from socket import create_connection
from urllib.parse import urlsplit

import pytest
from support import (
    CANDIDATES_NOTICE,
    CLAUDE,
    CODEX,
    DAY,
    FAILURE_NOTICE,
    JUDGE_MARKER,
    KEYCHAIN_TOKEN,
    NOW,
    OLDER,
    RECENT,
    RUN,
    TEMPLATE_RULES,
    blocks,
    candidate,
    claude,
    codex,
    fake_cli,
    fake_security,
    invoke,
    isolated_env,
    notice_context,
    post,
    read_json,
    reports_of,
    request,
    request_with_host,
    review,
    scan,
    write_json,
    write_pending_candidates,
    write_review_candidates,
    write_transcript,
)

from akapen.rules import label_words, load_rules


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    return isolated_env(tmp_path)


def test_scan_defaults_to_the_last_seven_days(env: dict[str, str]) -> None:
    # Arrange
    write_transcript(
        Path(env[CLAUDE]) / "project/chat.jsonl",
        claude("assistant", blocks("過去の回答です。"), OLDER),
        claude("user", "この表現ってなに？", OLDER),
        claude("assistant", blocks("最近の回答です。"), RECENT),
        claude("user", "この表現ってなに？", RECENT),
        claude("assistant", blocks("未来の回答です。"), "2026-11-27T09:00:00Z"),
    )

    # Act
    result = scan(env)

    # Assert
    assert result["sample"] == ["最近の回答です。"]
    assert [flag["ts"] for flag in result["flags"]] == [RECENT]
    assert not (reports_of(env) / "state.json").exists()


def test_scan_resumes_at_last_run_unless_since_overrides_it(
    env: dict[str, str],
) -> None:
    # Arrange
    since = "2026-11-25T17:00:00+09:00"
    write_json(reports_of(env) / "state.json", {"last_run": since})
    write_transcript(
        Path(env[CLAUDE]) / "project/chat.jsonl",
        claude("assistant", blocks("直前の回答です。"), "2026-11-25T07:59:59Z"),
        claude("assistant", blocks("開始時刻の回答です。"), "2026-11-25T08:00:00Z"),
    )

    # Act
    resumed = scan(env)
    overridden = scan(env, "--since", RECENT)

    # Assert
    assert resumed["sample"] == ["開始時刻の回答です。"]
    assert overridden["sample"] == ["開始時刻の回答です。", "直前の回答です。"]
    assert read_json(reports_of(env) / "state.json") == {"last_run": since}


def test_claude_complaint_includes_context_around_the_quoted_word(
    env: dict[str, str],
) -> None:
    # Arrange
    reply = "文" * 700 + "設定の写しです。" + "文" * 700
    write_transcript(
        Path(env[CLAUDE]) / "project/chat.jsonl",
        claude("assistant", blocks(reply), OLDER),
        claude("assistant", blocks("別の回答です。"), isSidechain=True),
        claude("user", "「写し」ってなに" + "？" * 450),
    )

    # Act
    flags = scan(env)["flags"]

    # Assert
    assert len(flags) == 1
    assert flags[0] == {
        "ts": RECENT,
        "source": "claude",
        "text": ("「写し」ってなに" + "？" * 450)[:400],
        "context": flags[0]["context"],
    }
    assert "設定の写しです。" in flags[0]["context"]
    assert len(flags[0]["context"]) == 600


def test_only_eligible_claude_user_messages_can_be_flagged(env: dict[str, str]) -> None:
    # Arrange
    write_transcript(
        Path(env[CLAUDE]) / "project/chat.jsonl",
        claude("user", "この設定を更新してください。"),
        claude("user", [{"type": "tool_result", "content": "これってなんや"}]),
        claude("user", "何を指してる？", isSidechain=True),
        claude("user", "わかりづらい", isMeta=True),
        claude("user", blocks("<command>何を指してる？")),
        claude(
            "user",
            blocks("This session continued from a previous conversation. わかりづらい"),
        ),
        claude("user", "わかりづらい" + "あ" * 1500),
        claude("user", blocks("> キモいと感じた場合もあります。")),
    )

    # Act
    flags = scan(env)["flags"]

    # Assert
    assert flags == []


def test_scan_ignores_the_weekly_judges_own_claude_session(env: dict[str, str]) -> None:
    # Arrange
    root = Path(env[CLAUDE]) / "project"
    write_transcript(
        root / "judge.jsonl",
        claude("user", "自動メッセージ", OLDER, isMeta=True),
        claude("user", [{"type": "tool_result", "content": "ツールの結果"}], OLDER),
        claude("user", blocks(f"{JUDGE_MARKER}\n表現を確認してください。"), OLDER),
        claude("assistant", blocks("用語の候補をまとめました。")),
        claude("user", "この表現ってなに？"),
    )
    normal_reply = "設定の説明です。"
    question = "この呼び方はわかりづらいです。"
    write_transcript(
        root / "interactive.jsonl",
        claude("user", JUDGE_MARKER, isMeta=True),
        claude("user", "設定を説明してください。"),
        claude("assistant", blocks(normal_reply)),
        claude("user", f"{JUDGE_MARKER}\nこの表現ってなに？"),
        claude("user", question),
    )

    # Act
    result = scan(env)

    # Assert
    assert result["sample"] == [normal_reply]
    assert result["flags"] == [
        {"ts": RECENT, "source": "claude", "text": question, "context": normal_reply}
    ]


def test_codex_typed_complaint_uses_the_previous_final_reply(
    env: dict[str, str],
) -> None:
    # Arrange
    reply = "設定の写しです。"
    question = "> 設定の写しです。\n\nどういう意味？"
    injected = codex("user", "説明" * 1_600)
    injected["payload"]["content"].append({"type": "input_text", "text": "呼び方"})
    injected["payload"]["internal_chat_message_metadata_passthrough"] = {
        "content_item_kinds": [
            "agents_md.instructions",
            "environments.environment_context",
        ]
    }
    write_transcript(
        Path(env[CODEX]) / "2026/11/24/rollout.jsonl",
        injected,
        codex("user", "設定を確認してください。"),
        codex("assistant", reply, "final_answer"),
        codex("assistant", "このコメントは集計から除外します。", "commentary"),
        {
            "timestamp": RECENT,
            "type": "response_item",
            "payload": {"type": "agent_message"},
        },
        codex("user", question),
    )

    # Act
    result = scan(env)

    # Assert
    assert result["flags"] == [
        {"ts": RECENT, "source": "codex", "text": question, "context": reply}
    ]
    assert result["sample"] == [reply]


def test_codex_sessions_with_long_first_user_messages_are_ignored(
    env: dict[str, str],
) -> None:
    # Arrange
    write_transcript(
        Path(env[CODEX]) / "2026/11/24/rollout.jsonl",
        {**codex("user", "a" * 3001), "timestamp": OLDER},
        codex("assistant", "最近の回答です。", "final_answer"),
        codex("user", "わかりづらい"),
    )

    # Act
    result = scan(env)

    # Assert
    assert result["flags"] == []
    assert result["sample"] == []


def test_sample_removes_nonprose_and_prioritizes_newer_japanese_within_budget(
    env: dict[str, str],
) -> None:
    # Arrange
    newest = "新しい回答です。"
    fill = "中" * 90_000
    stale = "旧" * 90_000
    polluted = (
        f"{newest}\n\n```python\n秘密のコード\n```\n"
        "~~~\n別のコード\n~~~\n"
        "> 引用文\n``別のインライン`内``\n`日本語コード`\nhttps://example.test/path"
    )
    write_transcript(
        Path(env[CLAUDE]) / "project/chat.jsonl",
        claude("assistant", blocks(polluted), "2026-11-26T00:00:00Z"),
        claude(
            "assistant",
            blocks("This reply contains only English."),
            "2026-11-27T00:00:00Z",
        ),
        claude(
            "assistant",
            blocks("lots of English words and one 字"),
            "2026-11-27T01:00:00Z",
        ),
    )
    write_transcript(
        Path(env[CLAUDE]) / "aaa/chat.jsonl",
        claude("assistant", blocks(stale), "2026-11-24T00:00:00Z"),
        claude("assistant", blocks(fill), "2026-11-25T00:00:00Z"),
    )

    # Act
    sample = scan(env)["sample"]

    # Assert
    assert sample[:2] == [newest, fill]
    assert all(text and set(text) == {"旧"} for text in sample[2:])
    assert len(newest) + len(fill) <= sum(map(len, sample)) <= 120_000


def test_scan_uses_the_rules_file_words_as_its_banned_list(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    rules = tmp_path / "rules.toml"
    rules.write_text(
        '[[word]]\nlabel = "版、終端"\nsuggestion = "バージョン"\n\n'
        '[[word]]\nlabel = "検証用の語"\nsuggestion = "別の語"\n',
        encoding="utf-8",
    )

    # Act
    deployed_shape = scan(env)["banned"]
    overridden = scan({**env, "AKAPEN_RULES": str(rules)})["banned"]

    # Assert
    template = load_rules(TEMPLATE_RULES).words
    assert set(label_words(template[0].label)) <= set(deployed_shape)
    assert overridden == ["版", "終端", "検証用の語"]


def test_run_publishes_deduplicated_valid_candidates_and_advances_state(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    item = candidate("設定の束")
    items = [
        {**item, "count": True},
        item,
        {**item, "count": 9},
        candidate("版"),
        {"word": "不正なデータ"},
    ]
    output = f"\n```json\n{json.dumps(items)}\n```\n```json\n[]\n```\n"
    reports = reports_of(env)
    path = reports / RUN / "candidates.json"

    # Act
    result = invoke(fake_cli(tmp_path, env, output), "run")

    # Assert
    assert result.returncode == 0, result.stderr
    report = read_json(path)
    assert report["period"] == read_json(path.with_name("input.json"))["period"]
    assert "pushed" not in report
    assert report["candidates"] == [
        {
            **item,
            "id": hashlib.sha1(item["word"].encode()).hexdigest()[:12],
            "examples": ["設定" * 40, "更新"],
            "decision": None,
            "status": "open",
        }
    ]
    assert read_json(reports / "latest.json") == {"path": str(path)}
    assert read_json(reports / "state.json")["last_run"] == report["period"]["until"]


def test_run_failure_preserves_previous_success_and_records_cli_output(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    reports = reports_of(env)
    state = reports / "state.json"
    original = {"last_run": OLDER, "extra": "preserve"}
    write_json(state, original)
    cases = [("[]", 7), ("garbage", 0), ("{}", 0)]

    # Act
    outcomes = []
    for output, status in cases:
        result = invoke(fake_cli(tmp_path, env, output, status), "run")
        log = Path(read_json(reports / "last_error.json")["path"]).read_text(
            encoding="utf-8"
        )
        outcomes.append((result, log, output))

    # Assert
    for result, log, output in outcomes:
        assert result.returncode == 1
        assert "fake stderr" in log and output in log
    assert read_json(state) == {**original, "last_attempt": NOW}
    assert not (reports / DAY / "candidates.json").exists()
    assert not (reports / "latest.json").exists()


def test_failure_redacts_the_oauth_token(env: dict[str, str], tmp_path: Path) -> None:
    # Arrange
    fake_security(tmp_path)
    cli_env = fake_cli(
        tmp_path, env, KEYCHAIN_TOKEN, 7, f"{KEYCHAIN_TOKEN} {KEYCHAIN_TOKEN}"
    )

    # Act
    result = invoke(cli_env, "run")
    log = (reports_of(env) / RUN / "error.log").read_text(encoding="utf-8")

    # Assert
    assert result.returncode == 1
    assert KEYCHAIN_TOKEN not in log
    assert "stderr:\n[redacted] [redacted]\n" in log
    assert "stdout:\n[redacted]\n" in log


def test_judge_failure_notice_ends_with_the_manual_retry_sentence(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    reports = reports_of(env)
    log = reports / RUN / "error.log"
    invalid = {**candidate("項目群"), "examples": ["\ud800"]}
    cli_env = fake_cli(tmp_path, env, json.dumps([invalid]))

    # Act
    failure = invoke(cli_env, "run")
    notice = invoke(env, "notice")

    # Assert
    assert failure.returncode == 1
    assert log.is_file()
    assert read_json(reports / "last_error.json") == {"path": str(log), "at": NOW}
    assert notice_context(notice) == FAILURE_NOTICE.format(path=log)


def test_success_clears_the_failure_notice(env: dict[str, str], tmp_path: Path) -> None:
    # Arrange
    reports = reports_of(env)
    error = reports / "last_error.json"
    failure = invoke(fake_cli(tmp_path, env, "[]", 7), "run")
    assert error.is_file()

    # Act
    success = invoke(fake_cli(tmp_path, env, json.dumps([candidate("項目群")])), "run")
    notice = invoke(env, "notice")

    # Assert
    assert failure.returncode == 1
    assert success.returncode == 0, success.stderr
    assert not error.exists()
    assert notice_context(notice) == CANDIDATES_NOTICE.format(count=1)


def test_notice_lists_candidates_before_failure(env: dict[str, str]) -> None:
    # Arrange
    reports = reports_of(env)
    write_pending_candidates(reports, "項目群")
    log = reports / DAY / "error.log"
    write_json(reports / "last_error.json", {"path": str(log), "at": NOW})

    # Act
    result = invoke(env, "notice")

    # Assert
    assert notice_context(result).splitlines() == [
        CANDIDATES_NOTICE.format(count=1),
        FAILURE_NOTICE.format(path=log),
    ]


def test_notice_keeps_candidates_on_corrupt_error(env: dict[str, str]) -> None:
    # Arrange
    reports = reports_of(env)
    write_pending_candidates(reports, "項目群")
    (reports / "last_error.json").write_text("{", encoding="utf-8")

    # Act
    result = invoke(env, "notice")

    # Assert
    assert notice_context(result) == CANDIDATES_NOTICE.format(count=1)


def test_run_publishes_an_empty_list_as_a_success(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    cli_env = fake_cli(tmp_path, env, "[]")

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    reports = reports_of(env)
    path = reports / RUN / "candidates.json"
    assert read_json(path)["candidates"] == []
    assert read_json(reports / "latest.json") == {"path": str(path)}
    assert (reports / "state.json").is_file()


def test_notice_counts_only_undecided_open_candidates(env: dict[str, str]) -> None:
    # Arrange
    path = write_pending_candidates(reports_of(env), "項目群", "分類先")
    report = read_json(path)
    write_json(
        path,
        {
            "candidates": [
                *report["candidates"],
                {**candidate("設定値"), "decision": "keep"},
                {**candidate("対象外"), "status": "applied"},
            ]
        },
    )

    # Act
    result = invoke(env, "notice")

    # Assert
    assert notice_context(result) == CANDIDATES_NOTICE.format(count=2)


def test_notice_is_silent_when_all_candidates_are_decided(env: dict[str, str]) -> None:
    # Arrange
    path = write_pending_candidates(reports_of(env), "項目群", "分類先")
    write_json(
        path,
        {
            "pushed": False,
            "candidates": [
                {**candidate("項目群"), "decision": "ban"},
                {**candidate("分類先"), "decision": "keep"},
            ],
        },
    )

    # Act
    result = invoke(env, "notice")

    # Assert
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_notice_is_silent_for_missing_corrupt_or_empty_reports(
    env: dict[str, str],
) -> None:
    # Arrange
    reports = reports_of(env)
    latest = reports / "latest.json"
    path = reports / DAY / "candidates.json"
    ignored = [
        {"pushed": False, "candidates": []},
        {"pushed": False, "candidates": "invalid"},
    ]

    # Act
    results = [invoke(env, "notice")]
    write_json(latest, {"path": str(path)})
    for report in ignored:
        write_json(path, report)
        results.append(invoke(env, "notice"))
    latest.write_text("{", encoding="utf-8")
    results.append(invoke(env, "notice"))

    # Assert
    for result in results:
        assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_review_serves_a_local_page_with_security_headers(env: dict[str, str]) -> None:
    # Arrange
    write_review_candidates(env)

    # Act
    with review(env) as (_, url):
        status, headers, page = request(url)

    # Assert
    assert status == 200
    assert headers["Content-Type"] == "text/html; charset=utf-8"
    assert headers["Cache-Control"] == "no-store"
    assert headers["Content-Security-Policy"] == (
        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
        "connect-src 'self'; img-src 'self' data:"
    )
    assert "https://" not in page.decode()
    assert page.decode().lower().startswith("<!doctype html>")
    assert "保存しました。このタブは閉じて大丈夫です。" in page.decode()


def test_review_returns_404_for_wrong_tokens_and_unknown_paths(
    env: dict[str, str],
) -> None:
    # Arrange
    write_review_candidates(env)

    # Act
    with review(env) as (_, url):
        root = f"http://{urlsplit(url).netloc}/"
        wrong_token = request(root, "wrong-token/")
        unknown_path = request(url, "unknown")
        wrong_method = request(url, "candidates", method="PUT")

    # Assert
    assert [reply[0] for reply in (wrong_token, unknown_path, wrong_method)] == [
        404
    ] * 3


def test_review_rejects_foreign_host_headers(env: dict[str, str]) -> None:
    # Arrange
    write_review_candidates(env)

    # Act
    with review(env) as (_, url):
        port = urlsplit(url).port
        status = request_with_host(url, f"evil.example:{port}")
        local_status = request_with_host(url, f"localhost:{port}")

    # Assert
    assert status == 403
    assert local_status == 200


def test_review_persists_ban_keep_and_undo_with_timestamps(env: dict[str, str]) -> None:
    # Arrange
    item = {**candidate("項目群"), "id": "first", "decision": None, "status": "open"}
    path = write_review_candidates(env, item, extra="preserve")

    with review(env, "--path", str(path)) as (_, url):
        for decision in ("ban", "warn", None, "keep", None):
            # Act
            body = json.dumps({"id": "first", "decision": decision}).encode()
            status, _, payload = post(url, "decide", body)
            report = read_json(path)

            # Assert
            assert status == 200
            updated = json.loads(payload)
            assert report == {"extra": "preserve", "candidates": [updated]}
            assert updated == {
                **item,
                "decision": decision,
                "decided_at": updated["decided_at"],
            }
            if decision is None:
                assert updated["decided_at"] is None
            else:
                assert (
                    datetime.fromisoformat(updated["decided_at"]).utcoffset()
                    is not None
                )


def test_review_rejects_invalid_decisions_without_changing_the_report(
    env: dict[str, str],
) -> None:
    # Arrange
    path = write_review_candidates(env, {**candidate("項目群"), "id": "first"})
    before = path.read_bytes()
    valid = b'{"id":"first","decision":"ban"}'
    cases = [
        (b'{"id":"unknown","decision":"ban"}', {}, 404),
        (b'{"id":"first","decision":"other"}', {}, 400),
        (b'{"id":"first"}', {}, 400),
        (b'{"id":"first","decision":null,"status":"applied"}', {}, 400),
        (b"{", {}, 400),
        (valid, {"Content-Type": "text/plain"}, 415),
        (valid, {"Origin": "http://evil.example"}, 403),
        (valid.ljust(64 * 1024 + 1), {}, 413),
    ]

    # Act
    with review(env) as (_, url):
        outcomes = [
            (post(url, "decide", body, **headers)[0], path.read_bytes())
            for body, headers, _ in cases
        ]
        boundary = post(
            url,
            "decide",
            valid.ljust(64 * 1024),
            Origin=url.rstrip("/").rsplit("/", 1)[0],
        )

    # Assert
    assert outcomes == [(status, before) for _, _, status in cases]
    assert boundary[0] == 200


def test_review_refuses_to_change_an_applied_candidate(env: dict[str, str]) -> None:
    # Arrange
    path = write_review_candidates(
        env,
        {**candidate("項目群"), "id": "first", "decision": "ban", "status": "applied"},
    )
    before = path.read_bytes()

    # Act
    with review(env) as (_, url):
        status, _, _ = post(url, "decide", b'{"id":"first","decision":null}')

    # Assert
    assert status == 409
    assert path.read_bytes() == before


def test_review_returns_defaults_for_legacy_candidates(env: dict[str, str]) -> None:
    # Arrange
    item = {**candidate("項目群"), "id": "first"}
    path = write_review_candidates(env, item, pushed=True)
    before = path.read_bytes()

    # Act
    with review(env) as (_, url):
        status, _, payload = request(url, "candidates")

    # Assert
    assert status == 200
    assert json.loads(payload) == {
        "week": DAY,
        "candidates": [{**item, "decision": None, "status": "open"}],
    }
    assert path.read_bytes() == before


def test_review_done_exits_successfully_with_a_decision_summary(
    env: dict[str, str],
) -> None:
    # Arrange
    write_review_candidates(
        env,
        {**candidate("項目群"), "id": "first", "decision": "ban"},
        {**candidate("分類先"), "id": "second", "decision": "keep"},
        {**candidate("設定値"), "id": "third", "decision": "warn"},
        {**candidate("対象外"), "id": "fourth"},
    )

    # Act
    with (
        review(env) as (process, url),
        create_connection(("127.0.0.1", urlsplit(url).port), timeout=5),
    ):
        status, _, _ = post(url, "done", b"{}")
        output, error = process.communicate(timeout=3)

    # Assert
    assert status == 200
    assert process.returncode == 0, error
    assert output.strip() == "必須 1 / 推奨 1 / 見送り 1 / 未選択 1"
    assert not error


def test_review_exits_successfully_after_the_idle_timeout(env: dict[str, str]) -> None:
    # Arrange
    write_review_candidates(env)

    # Act
    with (
        review(env, "--idle-timeout", "1") as (process, url),
        create_connection(("127.0.0.1", urlsplit(url).port), timeout=5),
    ):
        output, error = process.communicate(timeout=3)

    # Assert
    assert process.returncode == 0, error
    assert output.strip() == "必須 0 / 推奨 0 / 見送り 0 / 未選択 0"


def test_decisions_returns_unapplied_rules_with_their_level(
    env: dict[str, str],
) -> None:
    # Arrange
    banned = {**candidate("項目群"), "id": "first", "decision": "ban"}
    warning = {
        **candidate("文体"),
        "id": "warning",
        "decision": "warn",
        "kind": "usage",
    }
    path = write_review_candidates(
        env,
        banned,
        warning,
        {**warning, "id": "applied-warning", "status": "applied"},
        {**banned, "id": "second", "status": "applied"},
        {**banned, "id": "third", "decision": "keep"},
        {**candidate("設定値"), "id": "fourth"},
    )

    # Act
    result = invoke(env, "decisions", "--path", str(path))

    # Assert
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [
        {**banned, "status": "open", "level": "error"},
        {**warning, "status": "open", "level": "warn"},
    ]
    assert (
        invoke(env, "mark-applied", "--path", str(path), "first", "warning").returncode
        == 0
    )
    assert json.loads(invoke(env, "decisions", "--path", str(path)).stdout) == []


def test_mark_applied_updates_known_ids_and_changes_nothing_for_unknown_ids(
    env: dict[str, str],
) -> None:
    # Arrange
    first = {**candidate("項目群"), "id": "first", "decision": "ban"}
    second = {**candidate("分類先"), "id": "second", "decision": "ban"}
    third = {**candidate("設定値"), "id": "third", "decision": "ban"}
    path = write_review_candidates(env, first, second, third, extra="preserve")

    # Act
    applied = invoke(env, "mark-applied", "--path", str(path), "first", "second")
    updated = path.read_bytes()
    rejected = invoke(env, "mark-applied", "third", "unknown", "missing")

    # Assert
    assert applied.returncode == 0, applied.stderr
    assert json.loads(updated) == {
        "extra": "preserve",
        "candidates": [
            {**first, "status": "applied"},
            {**second, "status": "applied"},
            third,
        ],
    }
    assert rejected.returncode == 1
    assert all(value in rejected.stderr for value in ("unknown", "missing"))
    assert path.read_bytes() == updated
