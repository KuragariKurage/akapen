import json
from pathlib import Path
from subprocess import CompletedProcess

import pytest
from support import (
    CLAUDE,
    CODEX,
    NOW,
    OAUTH_TOKEN,
    OLDER,
    blocks,
    candidate,
    claude,
    codex,
    fake_cli,
    invoke,
    isolated_env,
    read_json,
    reports_of,
    write_json,
    write_transcript,
)

from akapen.stats import STATS_FILE

EMPTY_MESSAGE = "集計できる返答がありません"


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    env = {**isolated_env(tmp_path), "AKAPEN_RULES": str(tmp_path / "rules.toml")}
    write_word_rules(env, "旧称")
    return env


def write_word_rules(
    env: dict[str, str], *labels: str, warnings: tuple[str, ...] = ()
) -> None:
    rules = "\n".join(
        f'[[word]]\nlabel = "{label}"\npattern = "{label}"\nlevel = "{level}"\n'
        f'suggestion = "名称"\nhits = ["{label}"]\n'
        for level, names in (("error", labels), ("warn", warnings))
        for label in names
    )
    Path(env["AKAPEN_RULES"]).write_text(rules, encoding="utf-8")


def stats_path(env: dict[str, str]) -> Path:
    return reports_of(env) / STATS_FILE


def reply_path(env: dict[str, str]) -> Path:
    return Path(env[CLAUDE]) / "project/chat.jsonl"


def bucket(counts: dict[str, int], characters: int = 1000) -> dict[str, object]:
    return {
        "messages": 3,
        "characters": characters,
        "counts": counts,
        "computed_at": NOW,
    }


def stats(env: dict[str, str], *options: str) -> CompletedProcess[str]:
    return invoke(env, "stats", "--now", NOW, *options)


def test_stats_json_lists_weeks_oldest_first_and_marks_the_current_week_partial(
    env: dict[str, str],
) -> None:
    # Arrange
    write_transcript(
        reply_path(env),
        claude("assistant", blocks("名称です。")),
        claude("assistant", blocks("旧称を選べます。"), OLDER),
    )

    # Act
    result = stats(env, "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == {
        "weeks": [
            {"week": "2026-11-16", "partial": False, "messages": 1, "characters": 8},
            {"week": "2026-11-23", "partial": True, "messages": 1, "characters": 5},
        ],
        "omitted_weeks": [],
        "unsplit_weeks": [],
        "totals": [
            {"level": "error", "rates": [1250.0, 0.0]},
            {"level": "warn", "rates": [0.0, 0.0]},
        ],
        "rules": [
            {
                "label": "旧称",
                "kind": "word",
                "level": "error",
                "counts": [1, 0],
                "rates": [1250.0, 0.0],
            }
        ],
    }


def test_totals_give_the_weekly_rate_of_each_level_in_a_fixed_order(
    env: dict[str, str],
) -> None:
    # Arrange
    write_word_rules(env, "旧称", "手順", warnings=("案内",))
    write_json(
        stats_path(env),
        {
            "weeks": {
                "2026-11-16": bucket(
                    {"旧称": 1, "手順": 1, "案内": 3, "廃止": 100}, characters=250_000
                ),
                "2026-11-23": bucket(
                    {"旧称": 2, "手順": 3, "案内": 4}, characters=2000
                ),
            }
        },
    )

    # Act
    result = stats(env, "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["totals"] == [
        {"level": "error", "rates": [0.1, 25.0]},
        {"level": "warn", "rates": [0.1, 20.0]},
    ]


def test_a_null_count_adds_nothing_to_a_total(env: dict[str, str]) -> None:
    # Arrange
    write_word_rules(env, "旧称", "手順", warnings=("案内",))
    write_json(
        stats_path(env),
        {"weeks": {"2026-11-16": bucket({"旧称": 2, "案内": 1})}},
    )

    # Act
    result = stats(env, "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    rows = {row["label"]: row for row in report["rules"]}
    assert rows["手順"]["counts"] == [None]
    assert report["totals"] == [
        {"level": "error", "rates": [20.0]},
        {"level": "warn", "rates": [10.0]},
    ]


def test_a_week_with_zero_characters_gives_null_totals(env: dict[str, str]) -> None:
    # Arrange
    write_word_rules(env, "旧称", warnings=("案内",))
    write_json(
        stats_path(env),
        {"weeks": {"2026-11-16": bucket({"旧称": 1, "案内": 2}, characters=0)}},
    )

    # Act
    result = stats(env, "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["totals"] == [
        {"level": "error", "rates": [None]},
        {"level": "warn", "rates": [None]},
    ]


def test_totals_are_empty_without_weeks(env: dict[str, str]) -> None:
    # Arrange
    write_json(stats_path(env), {"weeks": {"2026-09-28": bucket({"旧称": 1})}})

    # Act
    result = stats(env, "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "weeks": [],
        "omitted_weeks": [],
        "unsplit_weeks": [],
        "totals": [],
        "rules": [],
    }


def test_stats_json_carries_the_totals(env: dict[str, str]) -> None:
    # Arrange
    write_transcript(reply_path(env), claude("assistant", blocks("旧称です。")))

    # Act
    result = stats(env, "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert list(report) == [
        "weeks",
        "omitted_weeks",
        "unsplit_weeks",
        "totals",
        "rules",
    ]
    assert report["totals"] == [
        {"level": "error", "rates": [2000.0]},
        {"level": "warn", "rates": [0.0]},
    ]


def test_text_output_does_not_show_the_totals(env: dict[str, str]) -> None:
    # Arrange
    write_word_rules(env, "旧称", warnings=("案内",))
    write_json(
        stats_path(env),
        {"weeks": {"2026-11-23": bucket({"旧称": 1, "案内": 2})}},
    )

    # Act
    result = stats(env)

    # Assert
    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "週      11-23*\n"
        "返答         3\n"
        "文字数    1000\n"
        "1 万字あたりの検出件数\n"
        "warn      20.0  案内\n"
        "error     10.0  旧称\n"
        "* は集計中の週\n"
    )


def test_a_week_without_an_entry_for_a_rule_gives_null_count_and_rate(
    env: dict[str, str],
) -> None:
    # Arrange
    write_word_rules(env, "旧称", "案内")
    write_json(
        stats_path(env),
        {"weeks": {"2026-11-16": bucket({"旧称": 2, "廃止": 8})}},
    )
    write_transcript(reply_path(env), claude("assistant", blocks("案内です。")))

    # Act
    result = stats(env, "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    rows = {row["label"]: row for row in json.loads(result.stdout)["rules"]}
    assert rows.keys() == {"旧称", "案内"}
    assert rows["案内"]["counts"] == [None, 1]
    assert rows["案内"]["rates"] == [None, 2000.0]
    assert rows["旧称"]["counts"] == [2, 0]


def test_rules_are_ordered_by_latest_complete_rate_then_total_then_file_order(
    env: dict[str, str],
) -> None:
    # Arrange
    write_word_rules(env, "青", "白", "赤", "黄", "緑", "紫", "黒")
    path = Path(env["AKAPEN_RULES"])
    rules = (
        path.read_text(encoding="utf-8")
        .replace('[[word]]\nlabel = "赤"', '[[usage]]\nlabel = "赤"')
        .replace('[[word]]\nlabel = "紫"', '[[usage]]\nlabel = "紫"')
    )
    path.write_text(rules, encoding="utf-8")
    write_json(
        stats_path(env),
        {
            "weeks": {
                "2026-11-09": bucket({"白": 5}, characters=100_000),
                "2026-11-16": bucket(
                    {
                        "青": 10,
                        "白": 10,
                        "赤": 10,
                        "黄": 10,
                        "緑": 10,
                        "紫": 10,
                        "黒": 11,
                    },
                    characters=1_000_000,
                ),
                "2026-11-23": bucket({"青": 16, "赤": 3, "黄": 3, "緑": 3, "紫": 3}),
            }
        },
    )

    # Act
    result = stats(env, "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    rows = json.loads(result.stdout)["rules"]
    assert [row["label"] for row in rows] == ["黒", "青", "白", "黄", "緑", "赤", "紫"]
    assert [row["rates"][1] for row in rows] == [0.1] * 7


def test_text_output_marks_the_partial_week_and_names_rules_without_a_match(
    env: dict[str, str],
) -> None:
    # Arrange
    write_word_rules(env, "旧称", "案内", "説明")
    write_json(
        stats_path(env),
        {
            "weeks": {
                "2026-11-16": bucket({"案内": 0}),
                "2026-11-23": bucket({"旧称": 1, "案内": 0}, characters=600),
            }
        },
    )

    # Act
    result = stats(env)

    # Assert
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert [line.split() for line in lines[:3]] == [
        ["週", "11-16", "11-23*"],
        ["返答", "3", "3"],
        ["文字数", "1000", "600"],
    ]
    assert lines[3] == "1 万字あたりの検出件数"
    assert lines[4].split() == ["error", "-", "16.7", "旧称"]
    assert lines[5:] == ["検出なし 2 件: 案内、説明", "* は集計中の週"]


def test_weeks_option_limits_the_recount_and_the_listing(env: dict[str, str]) -> None:
    # Arrange
    old_bucket = bucket({"旧称": 0})
    write_json(stats_path(env), {"weeks": {"2026-10-26": old_bucket}})
    write_transcript(
        reply_path(env),
        *(
            claude("assistant", blocks("旧称です。"), "2026-11-01T14:59:59Z")
            for _ in range(4)
        ),
        claude("assistant", blocks("旧称です。"), "2026-11-01T15:00:00Z"),
        claude("assistant", blocks("旧称です。"), "2026-11-10T08:00:00Z"),
        claude("assistant", blocks("旧称です。"), OLDER),
        claude("assistant", blocks("旧称です。")),
    )

    # Act
    result = stats(env, "--weeks", "4", "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    weeks = ["2026-11-02", "2026-11-09", "2026-11-16", "2026-11-23"]
    assert [week["week"] for week in json.loads(result.stdout)["weeks"]] == weeks
    stored = read_json(stats_path(env))["weeks"]
    assert stored.keys() == {"2026-10-26", *weeks}
    assert stored["2026-10-26"] == old_bucket
    assert [stored[week]["counts"] for week in weeks] == [{"旧称": 1}] * 4


def test_stats_prints_the_empty_message_and_exits_0_without_replies(
    env: dict[str, str],
) -> None:
    # Arrange
    old_bucket = bucket({"旧称": 1})
    write_json(stats_path(env), {"weeks": {"2026-09-28": old_bucket}})
    write_transcript(reply_path(env), claude("user", "名称を教えてください。"))

    # Act
    result = stats(env)

    # Assert
    assert result.returncode == 0, result.stderr
    assert result.stdout == EMPTY_MESSAGE + "\n"
    assert result.stderr == ""
    assert read_json(stats_path(env)) == {"weeks": {"2026-09-28": old_bucket}}


def test_stats_exits_1_with_a_reason_when_the_rules_do_not_load(
    env: dict[str, str],
) -> None:
    # Arrange
    Path(env["AKAPEN_RULES"]).write_text("[[word", encoding="utf-8")

    # Act
    result = stats(env)

    # Assert
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.startswith("akapen stats: ")
    assert "invalid TOML" in result.stderr
    assert env["AKAPEN_RULES"] in result.stderr


def test_stats_exits_1_and_leaves_an_unparseable_stored_file_unchanged(
    env: dict[str, str],
) -> None:
    # Arrange
    path = stats_path(env)
    path.parent.mkdir(parents=True)
    content = b'{"weeks": '
    path.write_bytes(content)
    write_transcript(reply_path(env), claude("assistant", blocks("旧称です。")))

    # Act
    result = stats(env)

    # Assert
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.startswith("akapen stats: ")
    assert str(path) in result.stderr
    assert "Expecting value" in result.stderr
    assert path.read_bytes() == content


def test_run_updates_the_stored_file(env: dict[str, str], tmp_path: Path) -> None:
    # Arrange
    write_transcript(reply_path(env), claude("assistant", blocks("旧称です。"), OLDER))
    cli_env = fake_cli(tmp_path, {**env, OAUTH_TOKEN: "test-token"}, "[]")

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert read_json(stats_path(env)) == {
        "weeks": {
            "2026-11-16": {
                "messages": 1,
                "characters": 5,
                "counts": {"旧称": 1},
                "agents": {
                    "claude": {"messages": 1, "characters": 5, "counts": {"旧称": 1}}
                },
                "computed_at": NOW,
            }
        }
    }


def test_run_writes_candidates_and_exits_0_when_the_stats_update_fails(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    path = stats_path(env)
    path.parent.mkdir(parents=True)
    path.write_text("broken JSON", encoding="utf-8")
    output = json.dumps([candidate("設定群")])
    cli_env = fake_cli(tmp_path, {**env, OAUTH_TOKEN: "test-token"}, output)

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0
    assert result.stderr.startswith("run: stats: ")
    assert "Expecting value" in result.stderr
    assert path.read_text(encoding="utf-8") == "broken JSON"
    report = read_json(Path(result.stdout.strip()))
    assert [item["word"] for item in report["candidates"]] == ["設定群"]


def test_run_updates_the_stored_file_even_when_the_judge_fails(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    write_transcript(reply_path(env), claude("assistant", blocks("旧称です。")))
    cli_env = fake_cli(tmp_path, {**env, OAUTH_TOKEN: "test-token"}, "[]", status=7)

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 1
    assert read_json(stats_path(env))["weeks"]["2026-11-23"]["counts"] == {"旧称": 1}
    failure = read_json(reports_of(env) / "last_error.json")
    assert "Claude CLI exited with status 7" in Path(failure["path"]).read_text()


def test_scan_does_not_create_the_stored_file(env: dict[str, str]) -> None:
    # Arrange
    write_transcript(reply_path(env), claude("assistant", blocks("旧称です。")))

    # Act
    result = invoke(env, "scan")

    # Assert
    assert result.returncode == 0, result.stderr
    assert read_json(Path(result.stdout.strip()))["sample"] == ["旧称です。"]
    assert not stats_path(env).exists()


def test_a_stored_week_with_zero_characters_gives_null_rates(
    env: dict[str, str],
) -> None:
    # Arrange
    write_json(
        stats_path(env),
        {"weeks": {"2026-11-16": bucket({"旧称": 1}, characters=0)}},
    )

    # Act
    result = stats(env, "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["weeks"][0]["characters"] == 0
    assert report["rules"][0]["counts"] == [1]
    assert report["rules"][0]["rates"] == [None]


def test_stats_exits_0_with_the_empty_message_when_no_transcript_directory_exists(
    env: dict[str, str],
) -> None:
    # Arrange
    assert not Path(env[CLAUDE]).exists()
    assert not Path(env[CODEX]).exists()

    # Act
    result = stats(env)

    # Assert
    assert result.returncode == 0, result.stderr
    assert result.stdout == EMPTY_MESSAGE + "\n"
    assert result.stderr == ""
    assert read_json(stats_path(env)) == {"weeks": {}}


@pytest.mark.parametrize("invalid", ["0", "-1", "four"])
def test_weeks_must_be_a_positive_integer(env: dict[str, str], invalid: str) -> None:
    # Arrange
    options = ("--weeks", invalid)

    # Act
    result = stats(env, *options)

    # Assert
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("usage: akapen stats ")
    assert "argument --weeks:" in result.stderr


def test_a_week_with_under_a_tenth_of_the_largest_week_is_left_out(
    env: dict[str, str],
) -> None:
    # Arrange
    write_json(
        stats_path(env),
        {
            "weeks": {
                "2026-10-26": bucket({}, characters=100_000),
                "2026-11-16": bucket({}, characters=50),
                "2026-11-09": bucket({}, characters=1000),
                "2026-11-02": bucket({}, characters=99),
            }
        },
    )

    # Act
    result = stats(env, "--weeks", "4", "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert [week["week"] for week in report["weeks"]] == ["2026-11-09"]
    assert report["omitted_weeks"] == ["2026-11-02", "2026-11-16"]


def test_a_week_with_exactly_a_tenth_is_listed(env: dict[str, str]) -> None:
    # Arrange
    write_json(
        stats_path(env),
        {"weeks": {"2026-11-09": bucket({}, characters=100), "2026-11-16": bucket({})}},
    )

    # Act
    result = stats(env, "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert [week["week"] for week in report["weeks"]] == ["2026-11-09", "2026-11-16"]
    assert report["omitted_weeks"] == []


def test_a_small_partial_week_is_never_left_out(env: dict[str, str]) -> None:
    # Arrange
    write_json(
        stats_path(env),
        {
            "weeks": {
                "2026-11-09": bucket({}),
                "2026-11-16": bucket({}),
                "2026-11-23": bucket({}, characters=1),
            }
        },
    )

    # Act
    result = stats(env, "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["weeks"][-1] == {
        "week": "2026-11-23",
        "partial": True,
        "messages": 3,
        "characters": 1,
    }
    assert report["omitted_weeks"] == []


def test_a_single_complete_week_is_not_left_out(env: dict[str, str]) -> None:
    # Arrange
    write_json(
        stats_path(env),
        {
            "weeks": {
                "2026-11-16": bucket({}, characters=0),
                "2026-11-23": bucket({}),
            }
        },
    )

    # Act
    result = stats(env, "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert [(week["week"], week["partial"]) for week in report["weeks"]] == [
        ("2026-11-16", False),
        ("2026-11-23", True),
    ]
    assert report["omitted_weeks"] == []


def test_a_left_out_week_does_not_shape_rates_totals_or_order(
    env: dict[str, str],
) -> None:
    # Arrange
    write_word_rules(env, "旧称", "手順", "説明", warnings=("案内",))
    write_json(
        stats_path(env),
        {
            "weeks": {
                "2026-11-02": bucket({"旧称": 1, "手順": 2, "説明": 1, "案内": 0}),
                "2026-11-09": bucket({"旧称": 3, "手順": 3, "説明": 2, "案内": 0}),
                "2026-11-16": bucket(
                    {"旧称": 20, "手順": 0, "説明": 20, "案内": 20}, characters=99
                ),
            }
        },
    )

    # Act
    result = stats(env, "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert [(row["label"], row["counts"], row["rates"]) for row in report["rules"]] == [
        ("手順", [2, 3], [20.0, 30.0]),
        ("旧称", [1, 3], [10.0, 30.0]),
        ("説明", [1, 2], [10.0, 20.0]),
        ("案内", [0, 0], [0.0, 0.0]),
    ]
    assert report["totals"] == [
        {"level": "error", "rates": [40.0, 80.0]},
        {"level": "warn", "rates": [0.0, 0.0]},
    ]


@pytest.mark.parametrize(
    ("weeks", "omitted"),
    [
        ({}, []),
        (
            {"2026-11-09": bucket({}, characters=99), "2026-11-16": bucket({})},
            ["2026-11-09"],
        ),
    ],
)
def test_stats_json_carries_the_left_out_weeks(
    env: dict[str, str], weeks: dict[str, dict[str, object]], omitted: list[str]
) -> None:
    # Arrange
    write_json(stats_path(env), {"weeks": weeks})

    # Act
    result = stats(env, "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["omitted_weeks"] == omitted


def test_text_output_names_the_left_out_weeks(env: dict[str, str]) -> None:
    # Arrange
    write_json(
        stats_path(env),
        {
            "weeks": {
                "2026-11-02": bucket({}, characters=60),
                "2026-11-09": bucket({}, characters=80),
                "2026-11-16": bucket({"旧称": 1}),
                "2026-11-23": bucket({"旧称": 1}),
            }
        },
    )

    # Act
    result = stats(env)

    # Assert
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-2:] == [
        "返答の少ない週 2 件を省略: 11-02、11-09",
        "* は集計中の週",
    ]


def test_text_output_has_no_left_out_line_without_sparse_weeks(
    env: dict[str, str],
) -> None:
    # Arrange
    write_transcript(
        reply_path(env),
        claude("assistant", blocks("旧称です。"), OLDER),
        claude("assistant", blocks("名称です。")),
    )

    # Act
    result = stats(env)

    # Assert
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-1] == "* は集計中の週"
    assert "返答の少ない週" not in result.stdout


def test_the_stored_file_keeps_a_left_out_week(env: dict[str, str]) -> None:
    # Arrange
    write_transcript(
        reply_path(env),
        claude("assistant", blocks("旧称です。"), "2026-11-10T08:00:00Z"),
        claude("assistant", blocks("名称です。" * 20), OLDER),
    )

    # Act
    result = stats(env, "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["omitted_weeks"] == ["2026-11-09"]
    assert read_json(stats_path(env))["weeks"]["2026-11-09"] == {
        "messages": 1,
        "characters": 5,
        "counts": {"旧称": 1},
        "agents": {"claude": {"messages": 1, "characters": 5, "counts": {"旧称": 1}}},
        "computed_at": NOW,
    }


@pytest.fixture
def mixed_replies(env: dict[str, str]) -> dict[str, str]:
    write_word_rules(env, "旧称", warnings=("案内",))
    write_transcript(
        reply_path(env),
        claude("assistant", blocks("旧称です。")),
        claude("assistant", blocks("名称です。")),
    )
    write_transcript(
        Path(env[CODEX]) / "2026/11/chat.jsonl",
        codex("assistant", "案内します。", "final_answer"),
    )
    return env


def test_stats_json_for_claude_uses_only_claude_replies_with_both_agents_present(
    mixed_replies: dict[str, str],
) -> None:
    # Arrange
    env = mixed_replies

    # Act
    result = stats(env, "--agent", "claude", "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["weeks"] == [
        {"week": "2026-11-23", "partial": True, "messages": 2, "characters": 10}
    ]
    assert [(row["label"], row["counts"], row["rates"]) for row in report["rules"]] == [
        ("旧称", [1], [1000.0]),
        ("案内", [0], [0.0]),
    ]
    assert report["totals"] == [
        {"level": "error", "rates": [1000.0]},
        {"level": "warn", "rates": [0.0]},
    ]
    persisted = read_json(stats_path(env))["weeks"]["2026-11-23"]
    assert persisted["messages"] == 3
    assert persisted["counts"] == {"旧称": 1, "案内": 1}


def test_stats_json_for_codex_uses_only_codex_replies_with_both_agents_present(
    mixed_replies: dict[str, str],
) -> None:
    # Arrange
    env = mixed_replies

    # Act
    result = stats(env, "--agent", "codex", "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["weeks"] == [
        {"week": "2026-11-23", "partial": True, "messages": 1, "characters": 6}
    ]
    assert [(row["label"], row["counts"], row["rates"]) for row in report["rules"]] == [
        ("案内", [1], [1666.7]),
        ("旧称", [0], [0.0]),
    ]
    assert report["totals"] == [
        {"level": "error", "rates": [0.0]},
        {"level": "warn", "rates": [1666.7]},
    ]


def split_bucket(claude_chars: int = 0, codex_chars: int = 0) -> dict[str, object]:
    agents = {
        agent: {"messages": 1, "characters": characters, "counts": {"旧称": 1}}
        for agent, characters in (("claude", claude_chars), ("codex", codex_chars))
        if characters
    }
    return {
        "messages": len(agents),
        "characters": claude_chars + codex_chars,
        "counts": {"旧称": len(agents)},
        "agents": agents,
        "computed_at": NOW,
    }


def test_a_week_without_the_selected_agents_replies_is_neither_listed_nor_unsplit(
    env: dict[str, str],
) -> None:
    # Arrange
    write_json(
        stats_path(env),
        {"weeks": {"2026-11-16": split_bucket(codex_chars=1000)}},
    )
    write_transcript(reply_path(env), claude("assistant", blocks("旧称です。")))

    # Act
    result = stats(env, "--agent", "claude", "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert [week["week"] for week in report["weeks"]] == ["2026-11-23"]
    assert report["unsplit_weeks"] == []


def test_an_agent_report_names_legacy_weeks_oldest_first_without_listing_them(
    env: dict[str, str],
) -> None:
    # Arrange
    write_json(
        stats_path(env),
        {
            "weeks": {
                "2026-11-16": bucket({"旧称": 1}),
                "2026-09-28": bucket({"旧称": 1}),
                "2026-11-09": bucket({"旧称": 1}),
                "2026-11-23": split_bucket(claude_chars=500),
            }
        },
    )

    # Act
    result = stats(env, "--agent", "claude", "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert [week["week"] for week in report["weeks"]] == ["2026-11-23"]
    assert report["unsplit_weeks"] == ["2026-11-09", "2026-11-16"]
    assert report["omitted_weeks"] == []


def test_a_week_sparse_only_for_the_selected_agent_is_omitted(
    env: dict[str, str],
) -> None:
    # Arrange
    write_json(
        stats_path(env),
        {
            "weeks": {
                "2026-11-09": split_bucket(claude_chars=99, codex_chars=901),
                "2026-11-16": split_bucket(claude_chars=1000),
            }
        },
    )

    # Act
    selected = stats(env, "--agent", "claude", "--json")
    combined = stats(env, "--json")

    # Assert
    assert selected.returncode == 0, selected.stderr
    assert combined.returncode == 0, combined.stderr
    report = json.loads(selected.stdout)
    assert report["omitted_weeks"] == ["2026-11-09"]
    assert [week["week"] for week in report["weeks"]] == ["2026-11-16"]
    assert json.loads(combined.stdout)["omitted_weeks"] == []


def test_stats_json_without_agent_lists_a_legacy_week_with_no_unsplit_weeks(
    env: dict[str, str],
) -> None:
    # Arrange
    write_json(stats_path(env), {"weeks": {"2026-11-16": bucket({"旧称": 2})}})

    # Act
    result = stats(env, "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["weeks"] == [
        {"week": "2026-11-16", "partial": False, "messages": 3, "characters": 1000}
    ]
    assert report["unsplit_weeks"] == []


def test_agent_text_starts_with_the_agent_and_names_unsplit_weeks_before_the_partial_note(
    env: dict[str, str],
) -> None:
    # Arrange
    write_json(
        stats_path(env),
        {
            "weeks": {
                "2026-11-02": split_bucket(claude_chars=50),
                "2026-11-09": bucket({"旧称": 1}),
                "2026-11-16": split_bucket(claude_chars=1000),
                "2026-11-23": split_bucket(claude_chars=500),
            }
        },
    )

    # Act
    result = stats(env, "--agent", "claude")

    # Assert
    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "エージェント: claude\n"
        "週       11-16  11-23*\n"
        "返答         1       1\n"
        "文字数    1000     500\n"
        "1 万字あたりの検出件数\n"
        "error     10.0    20.0  旧称\n"
        "返答の少ない週 1 件を省略: 11-02\n"
        "エージェント別の集計がない週 1 件を省略: 11-09\n"
        "* は集計中の週\n"
    )


def test_text_without_agent_has_no_agent_or_unsplit_line_with_legacy_weeks(
    env: dict[str, str],
) -> None:
    # Arrange
    write_json(stats_path(env), {"weeks": {"2026-11-16": bucket({"旧称": 1})}})

    # Act
    result = stats(env)

    # Assert
    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "週       11-16\n"
        "返答         3\n"
        "文字数    1000\n"
        "1 万字あたりの検出件数\n"
        "error     10.0  旧称\n"
    )


def test_agent_text_with_only_unsplit_weeks_names_them_and_exits_zero(
    env: dict[str, str],
) -> None:
    # Arrange
    write_json(
        stats_path(env),
        {
            "weeks": {
                "2026-11-16": bucket({"旧称": 1}),
                "2026-11-09": bucket({"旧称": 1}),
            }
        },
    )

    # Act
    result = stats(env, "--agent", "codex")
    json_result = stats(env, "--agent", "codex", "--json")

    # Assert
    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "エージェント: codex\n"
        "集計できる返答がありません\n"
        "エージェント別の集計がない週 2 件を省略: 11-09、11-16\n"
    )
    assert json_result.returncode == 0, json_result.stderr
    assert json.loads(json_result.stdout) == {
        "weeks": [],
        "omitted_weeks": [],
        "unsplit_weeks": ["2026-11-09", "2026-11-16"],
        "totals": [],
        "rules": [],
    }


def test_stats_rejects_an_unknown_agent_with_a_usage_error(env: dict[str, str]) -> None:
    # Arrange
    options = ("--agent", "other")

    # Act
    result = stats(env, *options)

    # Assert
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("usage: akapen stats ")
    assert "argument --agent: invalid choice: 'other'" in result.stderr
