from pathlib import Path
from typing import Any

import pytest
from support import (
    candidate,
    fake_cli,
    invoke,
    isolated_env,
    read_json,
    reports_of,
    write_json,
)

from akapen.preferences import build_preferences
from akapen.reports import run_candidates, run_order
from akapen.rules import load_rules

PAST_RUN = "2026-11-20T170000"
WORD = "設定の束"
USAGE = "結論を繰り返す"
MEANING = "設定に含まれる項目です。"


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    rules = tmp_path / "rules.toml"
    rules.write_text(
        """
[[word]]
label = "設定の束"
suggestion = "設定項目"
pattern = "設定の束"
hits = ["設定の束を選ぶ。", "設定の束を変更する。"]

[[usage]]
label = "結論を繰り返す"
suggestion = "理由を書く"
""",
        encoding="utf-8",
    )
    return {**isolated_env(tmp_path), "AKAPEN_RULES": str(rules)}


def choice(word: str, kind: str, decision: str | None) -> dict[str, Any]:
    return {**candidate(word), "id": word, "kind": kind, "decision": decision}


def test_rules_carry_kind_label_suggestion_and_first_hit_or_null(
    env: dict[str, str],
) -> None:
    # Arrange
    rules = load_rules(Path(env["AKAPEN_RULES"]))

    # Act
    preferences = build_preferences(rules.all, [])

    # Assert
    assert preferences["rules"] == [
        {
            "kind": "word",
            "label": WORD,
            "suggestion": "設定項目",
            "hit": "設定の束を選ぶ。",
        },
        {"kind": "usage", "label": USAGE, "suggestion": "理由を書く", "hit": None},
    ]


def test_only_adopted_flagged_candidates_become_complaints() -> None:
    # Arrange
    words = ["設定群", "項目群", "分類先", "処理先"]
    entries = [
        choice(word, "flagged", decision)
        for word, decision in zip(words, ("ban", "warn", "keep", None), strict=True)
    ]

    # Act
    preferences = build_preferences([], entries)

    # Assert
    assert preferences["complaints"] == [
        {"word": "設定群", "meaning": MEANING},
        {"word": "項目群", "meaning": MEANING},
    ]


def test_kept_candidates_of_any_kind_become_declined_examples() -> None:
    # Arrange
    entries = [choice(WORD, "judged", "keep"), choice(USAGE, "usage", "keep")]

    # Act
    preferences = build_preferences([], entries)

    # Assert
    assert preferences["declined"] == [
        {"kind": "judged", "word": WORD, "meaning": MEANING},
        {"kind": "usage", "word": USAGE, "meaning": MEANING},
    ]


def test_an_adopted_judged_candidate_is_not_a_complaint() -> None:
    # Arrange
    entries = [choice(WORD, "judged", "ban")]

    # Act
    preferences = build_preferences([], entries)

    # Assert
    assert preferences["complaints"] == []


def test_preferences_are_three_empty_lists_without_history(tmp_path: Path) -> None:
    # Arrange
    path = tmp_path / "rules.toml"
    path.touch()
    rules = load_rules(path).all

    # Act
    preferences = build_preferences(rules, [])

    # Assert
    assert preferences == {"rules": [], "complaints": [], "declined": []}


def test_a_candidate_without_word_or_meaning_is_left_out() -> None:
    # Arrange
    entries = [
        {"kind": "flagged", "decision": "ban", "meaning": MEANING},
        {"kind": "judged", "decision": "keep", "word": WORD},
        {**choice(WORD, "flagged", "warn"), "meaning": 5},
        {**choice(WORD, "judged", "keep"), "word": None},
        {**choice(WORD, "judged", "keep"), "meaning": "\ud800"},
    ]

    # Act
    preferences = build_preferences([], entries)

    # Assert
    assert preferences["complaints"] == preferences["declined"] == []


def test_run_sends_preferences_from_valid_reports_and_skips_a_corrupt_one(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    reports = reports_of(env)
    write_json(
        reports / PAST_RUN / "candidates.json",
        {"candidates": [choice(WORD, "flagged", "warn")]},
    )
    corrupt = reports / f"{PAST_RUN}-2" / "candidates.json"
    corrupt.parent.mkdir()
    corrupt.write_text("{", encoding="utf-8")
    cli_env = fake_cli(tmp_path, env, "[]")

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    judge_input = read_json(Path(result.stdout.strip()).with_name("input.json"))
    assert judge_input["preferences"]["complaints"] == [
        {"word": WORD, "meaning": MEANING}
    ]


def test_run_directories_with_numeric_suffixes_are_ordered_by_number(
    env: dict[str, str],
) -> None:
    # Arrange
    reports = reports_of(env)
    later_date = "2026-11-21"
    names = [later_date, f"{PAST_RUN}-10", f"{PAST_RUN}-2", PAST_RUN]
    for name in names:
        write_json(reports / name / "candidates.json", {"candidates": []})

    # Act
    ordered = [name for name, _ in run_candidates(reports)]

    # Assert
    assert ordered == list(reversed(names))
    assert [run_order(name) for name in ordered] == [
        (PAST_RUN, 1),
        (PAST_RUN, 2),
        (PAST_RUN, 10),
        (later_date, 1),
    ]


def test_run_input_contains_preferences_from_rules_and_past_decisions(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    reports = reports_of(env)
    write_json(
        reports / PAST_RUN / "candidates.json",
        {
            "candidates": [
                choice(WORD, "flagged", "ban"),
                choice(USAGE, "usage", "keep"),
            ]
        },
    )
    cli_env = fake_cli(tmp_path, env, "[]")

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    judge_input = read_json(Path(result.stdout.strip()).with_name("input.json"))
    assert judge_input["preferences"] == {
        "rules": [
            {
                "kind": "word",
                "label": WORD,
                "suggestion": "設定項目",
                "hit": "設定の束を選ぶ。",
            },
            {"kind": "usage", "label": USAGE, "suggestion": "理由を書く", "hit": None},
        ],
        "complaints": [{"word": WORD, "meaning": MEANING}],
        "declined": [{"kind": "usage", "word": USAGE, "meaning": MEANING}],
    }
    assert judge_input["kept_usages"] == [USAGE]


def test_scan_input_has_no_preferences(env: dict[str, str], tmp_path: Path) -> None:
    # Arrange
    cli_env = fake_cli(tmp_path, env, "[]")

    # Act
    result = invoke(cli_env, "scan")

    # Assert
    assert result.returncode == 0, result.stderr
    assert "preferences" not in read_json(Path(result.stdout.strip()))
    assert not (tmp_path / "argv").exists()


def test_a_word_adopted_after_a_decline_is_absent_from_declined_preferences() -> None:
    # Arrange
    adopted = {**choice(WORD, "flagged", "ban"), "decided_at": "2026-11-25T08:00:00Z"}
    declined = {**choice(WORD, "judged", "keep"), "decided_at": "2026-11-24T08:00:00Z"}

    # Act
    preferences = build_preferences([], [adopted, declined])

    # Assert
    assert preferences["declined"] == []
    assert preferences["complaints"] == [{"word": WORD, "meaning": MEANING}]


def test_a_word_declined_twice_has_one_preference_with_the_latest_meaning() -> None:
    # Arrange
    latest_meaning = "選択できる設定値を指します。"
    latest = {
        **choice(WORD, "flagged", "keep"),
        "decided_at": "2026-11-25T08:00:00Z",
        "meaning": latest_meaning,
    }
    earlier = {**choice(WORD, "judged", "keep"), "decided_at": "2026-11-24T08:00:00Z"}

    # Act
    preferences = build_preferences([], [latest, earlier])

    # Assert
    assert preferences["declined"] == [
        {"word": WORD, "meaning": latest_meaning, "kind": "flagged"}
    ]
