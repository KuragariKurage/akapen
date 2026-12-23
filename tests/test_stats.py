from datetime import datetime
from pathlib import Path

import pytest
from support import (
    CLAUDE,
    CODEX,
    NOW,
    OLDER,
    RECENT,
    blocks,
    claude,
    codex,
    invoke,
    isolated_env,
    read_json,
    reports_of,
    write_json,
    write_transcript,
)

from akapen.rules import RuleSet, load_rules
from akapen.stats import (
    STATS_FILE,
    build_report,
    count_weeks,
    local_time,
    range_start,
    read_stats,
    update_stats,
)

CLOCK = datetime.fromisoformat(NOW)
WORD_RULE = """[[word]]
label = "旧称"
pattern = "旧称"
suggestion = "名称"
hits = ["旧称"]

"""
WARN_RULE = """[[usage]]
label = "長い説明"
pattern = "説明"
suggestion = "短く書く"
hits = ["説明"]
level = "warn"

"""
LIST_RULE = """[[usage]]
label = "三文の項目"
check = "list-item-sentences"
threshold = 3
suggestion = "短く書く"
hits = ["- 一文です。二文です。三文です。"]

"""
GUIDANCE_RULE = """[[usage]]
label = "案内"
suggestion = "手順を書く"
"""


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    env = {**isolated_env(tmp_path), "AKAPEN_RULES": str(tmp_path / "rules.toml")}
    for name in (CLAUDE, CODEX, "AKAPEN_RULES", "AKAPEN_STATE_DIR"):
        monkeypatch.setenv(name, env[name])
    return env


def rules_for(env: dict[str, str], text: str = WORD_RULE) -> RuleSet:
    path = Path(env["AKAPEN_RULES"])
    path.write_text(text, encoding="utf-8")
    return load_rules()


def claude_path(env: dict[str, str]) -> Path:
    return Path(env[CLAUDE]) / "project/chat.jsonl"


def test_replies_in_two_weeks_give_two_buckets_keyed_by_their_mondays(
    env: dict[str, str],
) -> None:
    # Arrange
    rules = rules_for(env)
    write_transcript(
        claude_path(env),
        claude("assistant", blocks("旧称です。"), OLDER),
        claude("assistant", blocks("説明 です。"), RECENT),
        claude("assistant", blocks("はい。"), RECENT),
    )

    # Act
    weeks = count_weeks(range_start(CLOCK, 2), CLOCK, rules)

    # Assert
    assert weeks == {
        "2026-11-16": {
            "messages": 1,
            "characters": 5,
            "counts": {"旧称": 1},
            "agents": {
                "claude": {"messages": 1, "characters": 5, "counts": {"旧称": 1}}
            },
            "computed_at": NOW,
        },
        "2026-11-23": {
            "messages": 2,
            "characters": 8,
            "counts": {"旧称": 0},
            "agents": {
                "claude": {"messages": 2, "characters": 8, "counts": {"旧称": 0}}
            },
            "computed_at": NOW,
        },
    }


@pytest.mark.parametrize(
    ("clock", "zone", "sunday", "monday", "week_keys"),
    [
        pytest.param(
            CLOCK,
            None,
            "2026-11-22T14:59:00Z",
            "2026-11-22T15:00:00Z",
            ("2026-11-16", "2026-11-23"),
            id="explicit-offset",
        ),
        pytest.param(
            datetime.fromisoformat("2026-11-13T17:00:00-05:00"),
            "America/New_York",
            "2026-10-26T03:59:00Z",
            "2026-10-26T04:00:00Z",
            ("2026-10-19", "2026-10-26"),
            id="before-a-daylight-saving-transition",
        ),
    ],
)
def test_the_week_boundary_follows_the_time_zone_of_now(
    env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    clock: datetime,
    zone: str | None,
    sunday: str,
    monday: str,
    week_keys: tuple[str, str],
) -> None:
    # Arrange
    rules = rules_for(env)
    if zone is not None:
        monkeypatch.setenv("TZ", zone)
    now = local_time(clock) if zone is not None else clock
    write_transcript(
        claude_path(env),
        claude("assistant", blocks("日曜です。"), sunday),
        claude("assistant", blocks("月曜日です。"), monday),
    )

    # Act
    weeks = count_weeks(range_start(now, 4), now, rules)

    # Assert
    assert weeks.keys() == set(week_keys)
    assert weeks[week_keys[0]]["characters"] == 5
    assert weeks[week_keys[1]]["characters"] == 6
    assert all(bucket["messages"] == 1 for bucket in weeks.values())


def test_each_matching_rule_is_counted_at_both_levels(env: dict[str, str]) -> None:
    # Arrange
    rules = rules_for(env, WORD_RULE + WARN_RULE + LIST_RULE)
    reply = "- 旧称です。説明します。更新します。"
    write_transcript(claude_path(env), claude("assistant", blocks(reply)))

    # Act
    weeks = count_weeks(range_start(CLOCK, 1), CLOCK, rules)

    # Assert
    assert weeks["2026-11-23"]["counts"] == {"旧称": 1, "長い説明": 1, "三文の項目": 1}


def test_a_word_in_a_code_span_or_a_quoted_line_is_not_counted(
    env: dict[str, str],
) -> None:
    # Arrange
    rules = rules_for(env)
    reply = "説明です。 `旧称`\n> 旧称です。\nhttps://example.test/旧称"
    write_transcript(claude_path(env), claude("assistant", blocks(reply)))

    # Act
    weeks = count_weeks(range_start(CLOCK, 1), CLOCK, rules)

    # Assert
    assert weeks["2026-11-23"]["counts"] == {"旧称": 0}
    assert weeks["2026-11-23"]["characters"] == 5


def test_non_japanese_user_and_sidechain_messages_are_not_counted(
    env: dict[str, str],
) -> None:
    # Arrange
    rules = rules_for(
        env, WORD_RULE.replace('pattern = "旧称"', 'pattern = "旧称|name"')
    )
    write_transcript(
        claude_path(env),
        claude("assistant", blocks("The name has changed.")),
        claude("user", "旧称ですか？"),
        claude("assistant", blocks("旧称です。"), isSidechain=True),
        claude("assistant", blocks("名称です。")),
    )

    # Act
    weeks = count_weeks(range_start(CLOCK, 1), CLOCK, rules)

    # Assert
    assert weeks["2026-11-23"] == {
        "messages": 1,
        "characters": 5,
        "counts": {"旧称": 0},
        "agents": {"claude": {"messages": 1, "characters": 5, "counts": {"旧称": 0}}},
        "computed_at": NOW,
    }


def test_a_codex_final_answer_is_counted(env: dict[str, str]) -> None:
    # Arrange
    rules = rules_for(env)
    write_transcript(
        Path(env[CODEX]) / "2026/11/chat.jsonl",
        codex("assistant", "旧称を調べます。", "commentary"),
        codex("assistant", "旧称です。", "final_answer"),
    )

    # Act
    weeks = count_weeks(range_start(CLOCK, 1), CLOCK, rules)

    # Assert
    assert weeks["2026-11-23"] == {
        "messages": 1,
        "characters": 5,
        "counts": {"旧称": 1},
        "agents": {"codex": {"messages": 1, "characters": 5, "counts": {"旧称": 1}}},
        "computed_at": NOW,
    }


def test_a_detecting_rule_without_a_match_has_a_zero_entry(env: dict[str, str]) -> None:
    # Arrange
    rules = rules_for(env, WORD_RULE + WARN_RULE)
    write_transcript(claude_path(env), claude("assistant", blocks("旧称です。")))

    # Act
    weeks = count_weeks(range_start(CLOCK, 1), CLOCK, rules)

    # Assert
    assert weeks["2026-11-23"]["counts"] == {"旧称": 1, "長い説明": 0}


def test_a_guidance_only_rule_has_no_entry(env: dict[str, str]) -> None:
    # Arrange
    rules = rules_for(env, WORD_RULE + GUIDANCE_RULE)
    write_transcript(
        claude_path(env),
        claude("assistant", blocks("案内です。"), OLDER),
        claude("assistant", blocks("案内です。"), RECENT),
    )

    # Act
    weeks = count_weeks(range_start(CLOCK, 2), CLOCK, rules)

    # Assert
    assert len(weeks) == 2
    assert all(bucket["counts"] == {"旧称": 0} for bucket in weeks.values())


def test_replies_outside_the_range_or_after_now_are_not_counted(
    env: dict[str, str],
) -> None:
    # Arrange
    rules = rules_for(env)
    write_transcript(
        claude_path(env),
        claude("assistant", blocks("旧称です。"), "2026-11-22T14:59:59Z"),
        claude("assistant", blocks("名称です。"), "2026-11-22T15:00:00Z"),
        claude("assistant", blocks("名称です。"), "2026-11-27T08:00:00Z"),
        claude("assistant", blocks("旧称です。"), "2026-11-27T08:00:01Z"),
    )

    # Act
    weeks = count_weeks(range_start(CLOCK, 1), CLOCK, rules)

    # Assert
    assert weeks == {
        "2026-11-23": {
            "messages": 2,
            "characters": 10,
            "counts": {"旧称": 0},
            "agents": {
                "claude": {"messages": 2, "characters": 10, "counts": {"旧称": 0}}
            },
            "computed_at": NOW,
        }
    }


def test_the_first_update_creates_the_stored_file(env: dict[str, str]) -> None:
    # Arrange
    rules = rules_for(env)
    reports = reports_of(env)
    write_transcript(claude_path(env), claude("assistant", blocks("旧称です。")))

    # Act
    updated = update_stats(reports, CLOCK, 2, rules)

    # Assert
    assert (
        read_json(reports / STATS_FILE)
        == updated
        == {
            "weeks": {
                "2026-11-23": {
                    "messages": 1,
                    "characters": 5,
                    "counts": {"旧称": 1},
                    "agents": {
                        "claude": {
                            "messages": 1,
                            "characters": 5,
                            "counts": {"旧称": 1},
                        }
                    },
                    "computed_at": NOW,
                }
            }
        }
    )


def test_a_recount_with_as_many_messages_replaces_the_bucket_and_counts_a_new_rule(
    env: dict[str, str],
) -> None:
    # Arrange
    rules = rules_for(env)
    reports = reports_of(env)
    write_transcript(claude_path(env), claude("assistant", blocks("旧称の説明です。")))
    update_stats(reports, CLOCK, 2, rules)
    new_rules = rules_for(env, WORD_RULE + WARN_RULE)
    later = datetime.fromisoformat("2026-11-28T17:00:00+09:00")

    # Act
    update_stats(reports, later, 2, new_rules)

    # Assert
    assert read_stats(reports)["weeks"]["2026-11-23"] == {
        "messages": 1,
        "characters": 8,
        "counts": {"旧称": 1, "長い説明": 1},
        "agents": {
            "claude": {
                "messages": 1,
                "characters": 8,
                "counts": {"旧称": 1, "長い説明": 1},
            }
        },
        "computed_at": later.isoformat(),
    }


def test_a_recount_with_fewer_messages_keeps_the_stored_bucket(
    env: dict[str, str],
) -> None:
    # Arrange
    rules = rules_for(env)
    reports = reports_of(env)
    path = claude_path(env)
    surviving = claude("assistant", blocks("名称です。"))
    write_transcript(path, surviving, claude("assistant", blocks("旧称です。")))
    first = update_stats(reports, CLOCK, 1, rules)
    write_transcript(path, surviving)

    # Act
    update_stats(reports, CLOCK, 1, rules)

    # Assert
    assert read_stats(reports) == first
    assert first["weeks"]["2026-11-23"]["messages"] == 2


def test_a_stored_week_outside_the_range_is_untouched(env: dict[str, str]) -> None:
    # Arrange
    rules = rules_for(env)
    reports = reports_of(env)
    write_transcript(claude_path(env), claude("assistant", blocks("旧称です。"), OLDER))
    first = update_stats(reports, CLOCK, 2, rules)
    write_transcript(claude_path(env), claude("assistant", blocks("名称です。")))

    # Act
    update_stats(reports, CLOCK, 1, rules)

    # Assert
    weeks = read_stats(reports)["weeks"]
    assert weeks.keys() == {"2026-11-16", "2026-11-23"}
    assert weeks["2026-11-16"] == first["weeks"]["2026-11-16"]
    assert weeks["2026-11-23"]["counts"] == {"旧称": 0}


def test_a_broken_transcript_line_is_skipped_and_other_replies_are_counted(
    env: dict[str, str],
) -> None:
    # Arrange
    rules = rules_for(env)
    path = claude_path(env)
    undated = claude("assistant", blocks("旧称です。"))
    del undated["timestamp"]
    write_transcript(
        path,
        claude("assistant", blocks("旧称です。")),
        undated,
        claude("assistant", blocks("名称です。")),
    )
    first, rest = path.read_text(encoding="utf-8").split("\n", 1)
    path.write_text(f"{first}\n{{broken json\n{rest}", encoding="utf-8")

    # Act
    weeks = count_weeks(range_start(CLOCK, 1), CLOCK, rules)

    # Assert
    assert weeks["2026-11-23"] == {
        "messages": 2,
        "characters": 10,
        "counts": {"旧称": 1},
        "agents": {"claude": {"messages": 2, "characters": 10, "counts": {"旧称": 1}}},
        "computed_at": NOW,
    }


def test_a_week_without_japanese_replies_gets_no_bucket(env: dict[str, str]) -> None:
    # Arrange
    rules = rules_for(env)
    write_transcript(
        claude_path(env),
        claude("assistant", blocks("The name has changed."), OLDER),
        claude("assistant", blocks("名称です。"), RECENT),
    )

    # Act
    weeks = count_weeks(range_start(CLOCK, 2), CLOCK, rules)

    # Assert
    assert weeks.keys() == {"2026-11-23"}


def test_replies_from_both_agents_are_stored_with_their_combined_sums(
    env: dict[str, str],
) -> None:
    # Arrange
    rules = rules_for(env)
    reports = reports_of(env)
    write_transcript(
        claude_path(env),
        claude("assistant", blocks("旧称です。")),
        claude("assistant", blocks("はい。")),
    )
    write_transcript(
        Path(env[CODEX]) / "2026/11/chat.jsonl",
        codex("assistant", "旧称を使います。", "final_answer"),
    )

    # Act
    update_stats(reports, CLOCK, 1, rules)

    # Assert
    assert read_json(reports / STATS_FILE) == {
        "weeks": {
            "2026-11-23": {
                "messages": 3,
                "characters": 16,
                "counts": {"旧称": 2},
                "agents": {
                    "claude": {"messages": 2, "characters": 8, "counts": {"旧称": 1}},
                    "codex": {"messages": 1, "characters": 8, "counts": {"旧称": 1}},
                },
                "computed_at": NOW,
            }
        }
    }


def test_a_week_with_counted_replies_from_one_agent_stores_only_that_agent(
    env: dict[str, str],
) -> None:
    # Arrange
    rules = rules_for(env)
    reports = reports_of(env)
    write_transcript(claude_path(env), claude("assistant", blocks("旧称です。")))
    write_transcript(
        Path(env[CODEX]) / "2026/11/chat.jsonl",
        codex("assistant", "The name has changed.", "final_answer"),
    )

    # Act
    update_stats(reports, CLOCK, 1, rules)

    # Assert
    assert read_json(reports / STATS_FILE)["weeks"]["2026-11-23"]["agents"] == {
        "claude": {"messages": 1, "characters": 5, "counts": {"旧称": 1}}
    }


def test_a_rule_that_matches_only_the_other_agent_has_a_zero_count(
    env: dict[str, str],
) -> None:
    # Arrange
    rules = rules_for(env, WORD_RULE + WARN_RULE)
    reports = reports_of(env)
    write_transcript(claude_path(env), claude("assistant", blocks("旧称です。")))
    write_transcript(
        Path(env[CODEX]) / "2026/11/chat.jsonl",
        codex("assistant", "説明します。", "final_answer"),
    )

    # Act
    update_stats(reports, CLOCK, 1, rules)

    # Assert
    agents = read_json(reports / STATS_FILE)["weeks"]["2026-11-23"]["agents"]
    assert agents["claude"]["counts"] == {"旧称": 1, "長い説明": 0}
    assert agents["codex"]["counts"] == {"旧称": 0, "長い説明": 1}


def legacy_week(messages: int) -> dict[str, object]:
    return {
        "messages": messages,
        "characters": 100,
        "counts": {"旧称": 2},
        "computed_at": "2026-11-25T17:00:00+09:00",
    }


def test_a_stored_week_without_agents_is_read_and_keeps_its_combined_report(
    env: dict[str, str],
) -> None:
    # Arrange
    rules = rules_for(env)
    reports = reports_of(env)
    stored = {"weeks": {"2026-11-23": legacy_week(3)}}
    write_json(reports / STATS_FILE, stored)

    # Act
    loaded = read_stats(reports)
    report = build_report(loaded, CLOCK, 1, rules)

    # Assert
    assert loaded == stored
    assert report == {
        "weeks": [
            {"week": "2026-11-23", "partial": True, "messages": 3, "characters": 100}
        ],
        "omitted_weeks": [],
        "unsplit_weeks": [],
        "totals": [
            {"level": "error", "rates": [200.0]},
            {"level": "warn", "rates": [0.0]},
        ],
        "rules": [
            {
                "label": "旧称",
                "kind": "word",
                "level": "error",
                "counts": [2],
                "rates": [200.0],
            }
        ],
    }


@pytest.mark.parametrize(
    "agents",
    [
        pytest.param([], id="agents-is-not-an-object"),
        pytest.param({"claude": []}, id="entry-is-not-an-object"),
        pytest.param(
            {"claude": {"messages": 1, "characters": 5, "counts": {"旧称": -1}}},
            id="negative-rule-count",
        ),
    ],
)
def test_stats_rejects_a_broken_agents_bucket_and_leaves_the_file_unchanged(
    env: dict[str, str],
    agents: object,
) -> None:
    # Arrange
    rules_for(env)
    path = reports_of(env) / STATS_FILE
    write_json(path, {"weeks": {"2026-11-23": {**legacy_week(1), "agents": agents}}})
    original = path.read_bytes()
    write_transcript(claude_path(env), claude("assistant", blocks("旧称です。")))

    # Act
    result = invoke(env, "stats", "--now", NOW)

    # Assert
    assert result.returncode == 1
    assert result.stdout == ""
    assert (
        result.stderr
        == f"akapen stats: {path}: invalid statistics for week 2026-11-23\n"
    )
    assert path.read_bytes() == original


def test_a_recount_with_as_many_replies_replaces_a_legacy_bucket_with_agents(
    env: dict[str, str],
) -> None:
    # Arrange
    rules = rules_for(env)
    reports = reports_of(env)
    write_json(reports / STATS_FILE, {"weeks": {"2026-11-23": legacy_week(1)}})
    write_transcript(claude_path(env), claude("assistant", blocks("名称です。")))

    # Act
    update_stats(reports, CLOCK, 1, rules)

    # Assert
    assert read_json(reports / STATS_FILE)["weeks"]["2026-11-23"] == {
        "messages": 1,
        "characters": 5,
        "counts": {"旧称": 0},
        "agents": {"claude": {"messages": 1, "characters": 5, "counts": {"旧称": 0}}},
        "computed_at": NOW,
    }


def test_a_recount_with_fewer_replies_keeps_a_legacy_bucket_without_agents(
    env: dict[str, str],
) -> None:
    # Arrange
    rules = rules_for(env)
    reports = reports_of(env)
    stored = {"weeks": {"2026-11-23": legacy_week(2)}}
    write_json(reports / STATS_FILE, stored)
    write_transcript(claude_path(env), claude("assistant", blocks("名称です。")))

    # Act
    update_stats(reports, CLOCK, 1, rules)

    # Assert
    assert read_json(reports / STATS_FILE) == stored
