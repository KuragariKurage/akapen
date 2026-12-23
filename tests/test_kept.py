import hashlib
import json
from pathlib import Path

import pytest
from support import (
    CLAUDE,
    NOW,
    OLDER,
    RECENT,
    blocks,
    candidate,
    claude,
    fake_cli,
    invoke,
    isolated_env,
    read_json,
    reports_of,
    write_json,
    write_transcript,
)

FIRST_REPORT = "2026-11-13T170000/candidates.json"
SECOND_REPORT = "2026-11-20T170000/candidates.json"
WORD = "処理要素"
OTHER_WORD = "仮設定群"
USAGE = "結論を疑問文にする"
OTHER_USAGE = "同じ理由を繰り返す"
EARLIER_DECLINE = "2026-11-23T08:00:00+00:00"
LATER_DECLINE = "2026-11-25T08:00:00+00:00"
LATEST_MEANING = "処理の設定項目を指します。"


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    return isolated_env(tmp_path)


def usage_candidate(word: str) -> dict:
    return {**candidate(word), "kind": "usage", "examples": []}


def reviewed(item: dict, decision: str | None) -> dict:
    word = item["word"]
    identifier = f"usage:{word}" if item["kind"] == "usage" else word
    return {
        **item,
        "id": hashlib.sha1(identifier.encode(), usedforsecurity=False).hexdigest()[:12],
        "decision": decision,
        "status": "open",
    }


def test_run_with_no_earlier_reports_publishes_candidates_and_empty_kept_lists(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    item = {**candidate(WORD), "examples": []}
    cli_env = fake_cli(tmp_path, env, json.dumps([item]))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    path = Path(result.stdout.strip())
    assert read_json(path)["candidates"] == [reviewed(item, None)]
    judge_input = read_json(path.with_name("input.json"))
    assert judge_input["kept"] == []
    assert judge_input["kept_usages"] == []


def test_run_omits_a_previously_kept_word_and_publishes_other_candidates(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    write_json(
        reports_of(env) / FIRST_REPORT,
        {"candidates": [reviewed(candidate(WORD), "keep")]},
    )
    repeated = {**candidate(WORD), "kind": "flagged", "lane": None}
    cli_env = fake_cli(tmp_path, env, json.dumps([repeated, candidate(OTHER_WORD)]))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    path = Path(result.stdout.strip())
    assert [item["word"] for item in read_json(path)["candidates"]] == [OTHER_WORD]


def test_run_omits_a_previously_kept_usage_proposed_again_as_a_usage(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    kept = usage_candidate(USAGE)
    write_json(reports_of(env) / FIRST_REPORT, {"candidates": [reviewed(kept, "keep")]})
    other = usage_candidate(OTHER_USAGE)
    cli_env = fake_cli(tmp_path, env, json.dumps([kept, other]))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert read_json(Path(result.stdout.strip()))["candidates"] == [
        reviewed(other, None)
    ]


def test_run_publishes_a_word_with_the_same_text_as_a_previously_kept_usage(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    write_json(
        reports_of(env) / FIRST_REPORT,
        {"candidates": [reviewed(usage_candidate(USAGE), "keep")]},
    )
    item = {**candidate(USAGE), "examples": []}
    cli_env = fake_cli(tmp_path, env, json.dumps([item]))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert read_json(Path(result.stdout.strip()))["candidates"] == [
        reviewed(item, None)
    ]


def test_run_publishes_previously_undecided_and_banned_words_absent_from_rules(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    items = [{**candidate(word), "examples": []} for word in (WORD, OTHER_WORD)]
    write_json(
        reports_of(env) / FIRST_REPORT,
        {"candidates": [reviewed(items[0], None), reviewed(items[1], "ban")]},
    )
    cli_env = fake_cli(tmp_path, env, json.dumps(items))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    path = Path(result.stdout.strip())
    assert read_json(path)["candidates"] == [reviewed(item, None) for item in items]
    judge_input = read_json(path.with_name("input.json"))
    assert judge_input["kept"] == []
    assert judge_input["kept_usages"] == []


def test_run_sends_sorted_unique_kept_words_and_usages_from_two_reports(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    reports = reports_of(env)
    word = reviewed(candidate(WORD), "keep")
    usage = reviewed(usage_candidate(USAGE), "keep")
    write_json(reports / FIRST_REPORT, {"candidates": [word, usage]})
    write_json(
        reports / SECOND_REPORT,
        {
            "candidates": [
                word,
                usage,
                reviewed(candidate(OTHER_WORD), "keep"),
                reviewed(usage_candidate(OTHER_USAGE), "keep"),
            ]
        },
    )
    write_json(reports / "latest.json", {"path": str(reports / SECOND_REPORT)})
    cli_env = fake_cli(tmp_path, env, "[]")

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    judge_input = read_json(Path(result.stdout.strip()).with_name("input.json"))
    assert judge_input["kept"] == [OTHER_WORD, WORD]
    assert judge_input["kept_usages"] == [OTHER_USAGE, USAGE]


def test_run_skips_corrupt_or_invalid_reports_and_omits_valid_kept_candidates(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    reports = reports_of(env)
    write_json(
        reports / FIRST_REPORT, {"candidates": [reviewed(candidate(WORD), "keep")]}
    )
    corrupt = reports / SECOND_REPORT
    corrupt.parent.mkdir()
    corrupt.write_text("{", encoding="utf-8")
    (reports / "2026-11-20T170000-2").mkdir()
    other = reviewed(candidate(OTHER_WORD), "keep")
    invalid_shape = reports / "2026-11-20T170000-3/candidates.json"
    write_json(invalid_shape, {"candidates": [other, None]})
    unreadable = reports / "2026-11-20T170000-4/candidates.json"
    unreadable.parent.mkdir()
    unreadable.write_bytes(b"\xff")
    invalid_field = reports / "2026-11-20T170000-5/candidates.json"
    write_json(invalid_field, {"candidates": [other, {**other, "id": None}]})
    invalid_word = reports / "2026-11-20T170000-6/candidates.json"
    invalid_word.parent.mkdir()
    invalid_word.write_text(
        json.dumps({"candidates": [other, {**other, "word": "\ud800"}]}),
        encoding="utf-8",
    )
    cli_env = fake_cli(
        tmp_path, env, json.dumps([candidate(WORD), candidate(OTHER_WORD)])
    )

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    path = Path(result.stdout.strip())
    assert [item["word"] for item in read_json(path)["candidates"]] == [OTHER_WORD]
    assert read_json(path.with_name("input.json"))["kept"] == [WORD]


def test_run_publishes_an_empty_list_and_advances_state_when_all_candidates_were_kept(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    reports = reports_of(env)
    previous = reports / SECOND_REPORT
    items = [candidate(WORD), usage_candidate(USAGE)]
    write_json(previous, {"candidates": [reviewed(item, "keep") for item in items]})
    write_json(reports / "latest.json", {"path": str(previous)})
    write_json(reports / "state.json", {"last_run": OLDER})
    cli_env = fake_cli(tmp_path, env, json.dumps(items))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    path = Path(result.stdout.strip())
    assert read_json(path)["candidates"] == []
    assert read_json(reports / "latest.json") == {"path": str(path)}
    assert read_json(reports / "state.json")["last_run"] == NOW


def write_decline(
    env: dict[str, str],
    item: dict,
    decided_at: str | None,
    report: str = FIRST_REPORT,
) -> None:
    decline = reviewed(item, "keep")
    if decided_at is not None:
        decline = {**decline, "decided_at": decided_at}
    write_json(reports_of(env) / report, {"candidates": [decline]})


def write_complaint(env: dict[str, str], word: str, ts: str = RECENT) -> None:
    write_transcript(
        Path(env[CLAUDE]) / "project/chat.jsonl",
        claude("assistant", blocks(f"「{WORD}」を設定します。"), ts),
        claude("user", f"「{word}」ってなに？", ts),
    )


@pytest.fixture
def flagged_word() -> dict:
    return {**candidate(WORD), "kind": "flagged", "lane": None, "examples": []}


def test_run_publishes_a_declined_word_after_a_newer_complaint(
    env: dict[str, str], tmp_path: Path, flagged_word: dict
) -> None:
    # Arrange
    declined = {**candidate(WORD), "meaning": "一つの設定項目を指します。"}
    write_decline(env, declined, EARLIER_DECLINE)
    write_complaint(env, WORD)
    cli_env = fake_cli(tmp_path, env, json.dumps([flagged_word]))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert read_json(Path(result.stdout.strip()))["candidates"] == [
        {
            **reviewed(flagged_word, None),
            "previous_decline": {
                "decided_at": EARLIER_DECLINE,
                "meaning": declined["meaning"],
            },
        }
    ]


def test_run_omits_a_declined_word_when_the_complaint_is_older(
    env: dict[str, str], tmp_path: Path, flagged_word: dict
) -> None:
    # Arrange
    write_decline(env, candidate(WORD), LATER_DECLINE)
    write_complaint(env, WORD)
    cli_env = fake_cli(tmp_path, env, json.dumps([flagged_word]))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert read_json(Path(result.stdout.strip()))["candidates"] == []


def test_run_omits_a_declined_word_when_the_complaint_has_the_same_time(
    env: dict[str, str], tmp_path: Path, flagged_word: dict
) -> None:
    # Arrange
    write_decline(env, candidate(WORD), RECENT)
    write_complaint(env, WORD)
    cli_env = fake_cli(tmp_path, env, json.dumps([flagged_word]))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert read_json(Path(result.stdout.strip()))["candidates"] == []


def test_run_omits_a_declined_word_absent_from_the_newer_complaint_text(
    env: dict[str, str], tmp_path: Path, flagged_word: dict
) -> None:
    # Arrange
    write_decline(env, candidate(WORD), EARLIER_DECLINE)
    write_complaint(env, OTHER_WORD)
    cli_env = fake_cli(tmp_path, env, json.dumps([flagged_word]))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    path = Path(result.stdout.strip())
    [flag] = read_json(path.with_name("input.json"))["flags"]
    assert OTHER_WORD in flag["text"]
    assert WORD in flag["context"]
    assert read_json(path)["candidates"] == []


def test_run_omits_a_declined_word_returned_as_judged_despite_a_newer_complaint(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    item = candidate(WORD)
    write_decline(env, item, EARLIER_DECLINE)
    write_complaint(env, WORD)
    cli_env = fake_cli(tmp_path, env, json.dumps([item]))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert read_json(Path(result.stdout.strip()))["candidates"] == []


def test_run_omits_a_word_when_the_complaint_falls_between_two_declines(
    env: dict[str, str], tmp_path: Path, flagged_word: dict
) -> None:
    # Arrange
    write_decline(env, candidate(WORD), LATER_DECLINE)
    write_decline(env, flagged_word, EARLIER_DECLINE, SECOND_REPORT)
    write_complaint(env, WORD)
    cli_env = fake_cli(tmp_path, env, json.dumps([flagged_word]))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert read_json(Path(result.stdout.strip()))["candidates"] == []


def test_run_publishes_the_latest_decline_details_after_a_newer_complaint(
    env: dict[str, str], tmp_path: Path, flagged_word: dict
) -> None:
    # Arrange
    latest = {**flagged_word, "meaning": LATEST_MEANING}
    write_decline(env, latest, LATER_DECLINE)
    write_decline(env, candidate(WORD), EARLIER_DECLINE, SECOND_REPORT)
    write_complaint(env, WORD, "2026-11-26T08:00:00Z")
    cli_env = fake_cli(tmp_path, env, json.dumps([flagged_word]))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert read_json(Path(result.stdout.strip()))["candidates"] == [
        {
            **reviewed(flagged_word, None),
            "previous_decline": {
                "decided_at": LATER_DECLINE,
                "meaning": LATEST_MEANING,
            },
        }
    ]


@pytest.mark.parametrize(
    "decided_at", [None, "invalid-date"], ids=["missing", "invalid"]
)
def test_run_publishes_a_complaint_about_a_word_declined_without_a_valid_date(
    env: dict[str, str], tmp_path: Path, flagged_word: dict, decided_at: str | None
) -> None:
    # Arrange
    declined = candidate(WORD)
    write_decline(env, declined, decided_at)
    write_complaint(env, WORD)
    cli_env = fake_cli(tmp_path, env, json.dumps([flagged_word]))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert read_json(Path(result.stdout.strip()))["candidates"] == [
        {
            **reviewed(flagged_word, None),
            "previous_decline": {"decided_at": None, "meaning": declined["meaning"]},
        }
    ]


def test_run_omits_a_declined_usage_even_after_a_newer_complaint_names_it(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    item = usage_candidate(USAGE)
    write_decline(env, item, EARLIER_DECLINE)
    write_complaint(env, USAGE)
    cli_env = fake_cli(tmp_path, env, json.dumps([item]))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    path = Path(result.stdout.strip())
    [flag] = read_json(path.with_name("input.json"))["flags"]
    assert USAGE in flag["text"]
    assert read_json(path)["candidates"] == []


def test_run_compares_z_and_utc_offset_timestamps_as_instants(
    env: dict[str, str], tmp_path: Path, flagged_word: dict
) -> None:
    # Arrange
    write_decline(env, candidate(WORD), "2026-11-24T08:00:00+00:00")
    write_complaint(env, WORD, RECENT)
    cli_env = fake_cli(tmp_path, env, json.dumps([flagged_word]))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    path = Path(result.stdout.strip())
    [flag] = read_json(path.with_name("input.json"))["flags"]
    assert flag["ts"] == RECENT
    assert read_json(path)["candidates"] == []
