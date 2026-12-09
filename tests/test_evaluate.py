import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from support import (
    STATE,
    candidate,
    fake_cli,
    invoke,
    isolated_env,
    read_json,
    reports_of,
    write_json,
)

from akapen.evaluate import replay_input
from akapen.rules import load_rules

FIRST = "2026-11-20T170000"
SECOND = f"{FIRST}-2"
THIRD = f"{FIRST}-10"
NOW = "2026-12-09T10:00:00+09:00"
EVALUATION = "2026-12-09T100000"
WORD = "設定の束"
OLD_RULE = "進行状況"
NEW_RULE = "設定の枠"
OLD_USAGE = "理由を繰り返す"
NEW_USAGE = "理由を列挙する"
LINE = "設定を更新すると設定を更新できます。"


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    rules = tmp_path / "rules.toml"
    rules.write_text(
        f"""
[[word]]
label = "処理状況、{OLD_RULE}"
suggestion = "処理の状態"

[[word]]
label = "{NEW_RULE}"
suggestion = "設定の範囲"

[[usage]]
label = "{OLD_USAGE}"
suggestion = "理由は一度書く"

[[usage]]
label = "{NEW_USAGE}"
suggestion = "理由を一つ選ぶ"
""",
        encoding="utf-8",
    )
    return {**isolated_env(tmp_path), "AKAPEN_RULES": str(rules)}


@pytest.fixture
def prompt(tmp_path: Path) -> Path:
    path = tmp_path / "prompt.md"
    path.write_text("Return an array of Japanese wording candidates.", encoding="utf-8")
    return path


def snapshot() -> dict[str, Any]:
    return {"banned": [OLD_RULE], "banned_usages": [OLD_USAGE], "sample": [LINE]}


def item(word: str, kind: str = "judged", lane: str | None = "preference") -> dict:
    return {**candidate(word), "kind": kind, "lane": lane, "examples": [LINE]}


def decision(word: str, value: str, kind: str = "judged") -> dict:
    return {**item(word, kind), "id": word, "decision": value}


def save_run(
    env: dict[str, str],
    name: str,
    *entries: dict,
    data: dict[str, Any] | None = None,
) -> Path:
    path = reports_of(env) / name
    write_json(path / "input.json", snapshot() if data is None else data)
    write_json(path / "candidates.json", {"candidates": list(entries)})
    return path


def evaluate(
    env: dict[str, str], prompt: Path, *args: str
) -> subprocess.CompletedProcess[str]:
    return invoke(env, "eval-judge", "--prompt", str(prompt), "--now", NOW, *args)


def evaluation_dir(env: dict[str, str]) -> Path:
    return Path(env[STATE]) / "evaluations" / EVALUATION


def read_report(env: dict[str, str]) -> dict:
    return read_json(evaluation_dir(env) / "report.json")


def test_replay_uses_only_earlier_runs_for_kept_and_preferences(
    env: dict[str, str], tmp_path: Path, prompt: Path
) -> None:
    # Arrange
    save_run(
        env,
        FIRST,
        decision(WORD, "keep"),
        decision("結論を急ぐ", "keep", "usage"),
        decision("設定群", "warn", "flagged"),
    )
    target = save_run(
        env,
        SECOND,
        decision("工程群", "keep"),
        data={
            **snapshot(),
            "kept": ["保存済み"],
            "kept_usages": ["保存した習慣"],
            "preferences": {"complaints": [{"word": "保存した指摘"}]},
        },
    )
    save_run(
        env,
        "2026-11-21",
        decision("仕様群", "keep"),
        decision("理由を省く", "keep", "usage"),
        decision("手順群", "ban", "flagged"),
    )
    cli_env = fake_cli(tmp_path, env, "[]")

    # Act
    result = evaluate(cli_env, prompt, "--run", str(target))

    # Assert
    assert result.returncode == 0, result.stderr
    replay = read_json(evaluation_dir(env) / SECOND / "input.json")
    assert replay["kept"] == [WORD]
    assert replay["kept_usages"] == ["結論を急ぐ"]
    assert [entry["word"] for entry in replay["preferences"]["complaints"]] == [
        "設定群"
    ]
    assert [entry["word"] for entry in replay["preferences"]["declined"]] == [
        WORD,
        "結論を急ぐ",
    ]


def test_replay_leaves_out_rules_added_after_the_run(env: dict[str, str]) -> None:
    # Arrange
    run_dir = save_run(env, FIRST)
    rules = load_rules(Path(env["AKAPEN_RULES"]))

    # Act
    replay = replay_input(run_dir, [], rules)

    # Assert
    assert [rule["label"] for rule in replay["preferences"]["rules"]] == [
        f"処理状況、{OLD_RULE}",
        OLD_USAGE,
    ]


def test_a_candidate_adopted_in_a_later_run_is_labeled_adopted(
    env: dict[str, str], tmp_path: Path, prompt: Path
) -> None:
    # Arrange
    target = save_run(env, FIRST)
    save_run(env, SECOND, decision(WORD, "ban"))
    cli_env = fake_cli(tmp_path, env, json.dumps([item(WORD)]))

    # Act
    result = evaluate(cli_env, prompt, "--run", str(target))

    # Assert
    assert result.returncode == 0, result.stderr
    (call,) = read_report(env)["calls"]
    assert [entry["label"] for entry in call["candidates"]] == ["adopted"]


def test_a_candidate_matching_a_newer_rule_is_labeled_adopted(
    env: dict[str, str], tmp_path: Path, prompt: Path
) -> None:
    # Arrange
    save_run(env, FIRST)
    cli_env = fake_cli(
        tmp_path, env, json.dumps([item(NEW_RULE), item(NEW_USAGE, "usage")])
    )

    # Act
    result = evaluate(cli_env, prompt)

    # Assert
    assert result.returncode == 0, result.stderr
    (call,) = read_report(env)["calls"]
    assert [entry["label"] for entry in call["candidates"]] == ["adopted", "adopted"]


def test_a_kept_candidate_is_labeled_declined(
    env: dict[str, str], tmp_path: Path, prompt: Path
) -> None:
    # Arrange
    save_run(env, FIRST, decision(WORD, "keep"))
    cli_env = fake_cli(tmp_path, env, json.dumps([item(WORD)]))

    # Act
    result = evaluate(cli_env, prompt)

    # Assert
    assert result.returncode == 0, result.stderr
    (call,) = read_report(env)["calls"]
    assert [entry["label"] for entry in call["candidates"]] == ["declined"]


def test_the_latest_decision_wins(
    env: dict[str, str], tmp_path: Path, prompt: Path
) -> None:
    # Arrange
    target = save_run(env, FIRST)
    save_run(env, THIRD, decision(WORD, "ban"))
    save_run(env, SECOND, decision(WORD, "keep"))
    cli_env = fake_cli(tmp_path, env, json.dumps([item(WORD)]))

    # Act
    result = evaluate(cli_env, prompt, "--run", str(target))

    # Assert
    assert result.returncode == 0, result.stderr
    (call,) = read_report(env)["calls"]
    assert [entry["label"] for entry in call["candidates"]] == ["adopted"]


def test_words_match_after_trimming_space_and_a_leading_wave_dash(
    env: dict[str, str], tmp_path: Path, prompt: Path
) -> None:
    # Arrange
    save_run(env, FIRST, decision(WORD, "warn"))
    cli_env = fake_cli(tmp_path, env, json.dumps([item(f" 〜{WORD} ")]))

    # Act
    result = evaluate(cli_env, prompt)

    # Assert
    assert result.returncode == 0, result.stderr
    (call,) = read_report(env)["calls"]
    assert [entry["label"] for entry in call["candidates"]] == ["adopted"]


def test_a_usage_without_an_exact_name_match_is_unlabeled(
    env: dict[str, str], tmp_path: Path, prompt: Path
) -> None:
    # Arrange
    save_run(
        env,
        FIRST,
        decision("結論を繰り返す", "ban", "usage"),
        decision("〜結論を繰り返す", "ban"),
    )
    cli_env = fake_cli(tmp_path, env, json.dumps([item("〜結論を繰り返す", "usage")]))

    # Act
    result = evaluate(cli_env, prompt)

    # Assert
    assert result.returncode == 0, result.stderr
    (call,) = read_report(env)["calls"]
    assert [entry["label"] for entry in call["candidates"]] == ["unlabeled"]


def test_default_runs_are_every_directory_with_input_and_candidates(
    env: dict[str, str], tmp_path: Path, prompt: Path
) -> None:
    # Arrange
    save_run(env, THIRD)
    save_run(env, FIRST)
    write_json(reports_of(env) / SECOND / "input.json", snapshot())
    cli_env = fake_cli(tmp_path, env, "[]")

    # Act
    result = evaluate(cli_env, prompt)

    # Assert
    assert result.returncode == 0, result.stderr
    report = read_report(env)
    assert [call["run"] for call in report["calls"]] == [FIRST, THIRD]
    assert report["label"] == prompt.name
    assert report["prompt"] == str(prompt)
    assert report["created_at"] == NOW


def test_each_run_is_called_once_per_repeat(
    env: dict[str, str], tmp_path: Path, prompt: Path
) -> None:
    # Arrange
    first = save_run(env, FIRST)
    second = save_run(env, SECOND)
    cli_env = fake_cli(tmp_path, env, json.dumps([item(WORD)]))

    # Act
    result = evaluate(
        cli_env,
        prompt,
        "--run",
        str(second),
        "--run",
        str(first),
        "--run",
        str(second / ".." / SECOND),
        "--repeats",
        "2",
    )

    # Assert
    assert result.returncode == 0, result.stderr
    calls = read_report(env)["calls"]
    assert [(call["run"], call["repeat"], call["error"]) for call in calls] == [
        (FIRST, 1, None),
        (FIRST, 2, None),
        (SECOND, 1, None),
        (SECOND, 2, None),
    ]
    assert [[entry["word"] for entry in call["candidates"]] for call in calls] == [
        [WORD],
        [WORD],
        [WORD],
        [WORD],
    ]


def test_baseline_output_without_lanes_is_summarized_under_none(
    env: dict[str, str], tmp_path: Path, prompt: Path
) -> None:
    # Arrange
    save_run(env, FIRST)
    baseline = {key: value for key, value in item(WORD).items() if key != "lane"}
    cli_env = fake_cli(tmp_path, env, json.dumps([baseline]))

    # Act
    result = evaluate(cli_env, prompt, "--label", "baseline")

    # Assert
    assert result.returncode == 0, result.stderr
    report = read_report(env)
    assert report["label"] == "baseline"
    assert report["summary"]["none"]["judged"]["unlabeled"] == 1
    assert report["calls"][0]["candidates"][0]["lane"] == "none"


def test_summary_counts_labels_and_rate_per_lane_and_kind(
    env: dict[str, str], tmp_path: Path, prompt: Path
) -> None:
    # Arrange
    save_run(env, FIRST, decision(WORD, "ban"), decision("設定群", "keep"))
    items = [
        item(WORD),
        item("設定群"),
        item("修正の歩幅"),
        item("結論を急ぐ", "usage", "exploration"),
        item("処理群", "flagged", None),
    ]
    cli_env = fake_cli(tmp_path, env, json.dumps(items))

    # Act
    result = evaluate(cli_env, prompt)

    # Assert
    assert result.returncode == 0, result.stderr
    report = read_report(env)
    assert report["summary"] == {
        "preference": {
            "judged": {
                "candidates": 3,
                "adopted": 1,
                "declined": 1,
                "unlabeled": 1,
                "adoption_rate": 0.5,
            }
        },
        "exploration": {
            "usage": {
                "candidates": 1,
                "adopted": 0,
                "declined": 0,
                "unlabeled": 1,
                "adoption_rate": None,
            }
        },
    }
    assert report["calls"][0]["candidates"][-1]["label"] is None
    assert report["unlabeled"] == [
        {
            "run": FIRST,
            "repeat": 1,
            "lane": entry["lane"],
            "kind": entry["kind"],
            "word": entry["word"],
            "meaning": entry["meaning"],
            "example": LINE,
        }
        for entry in items[2:4]
    ]


def test_exit_status_is_1_when_every_call_fails(
    env: dict[str, str], tmp_path: Path, prompt: Path
) -> None:
    # Arrange
    save_run(env, FIRST)
    cli_env = fake_cli(tmp_path, env, "[]", status=7)

    # Act
    result = evaluate(cli_env, prompt, "--repeats", "2")

    # Assert
    assert result.returncode == 1
    assert result.stderr.startswith("eval-judge: ")
    calls = read_report(env)["calls"]
    assert [call["repeat"] for call in calls] == [1, 2]
    assert all(
        "status 7" in call["error"] and call["candidates"] == [] for call in calls
    )


def test_a_run_without_input_is_recorded_as_an_error_and_others_continue(
    env: dict[str, str], tmp_path: Path, prompt: Path
) -> None:
    # Arrange
    valid = save_run(env, SECOND)
    missing = reports_of(env) / FIRST
    write_json(missing / "candidates.json", {"candidates": []})
    cli_env = fake_cli(tmp_path, env, json.dumps([item(WORD)]))

    # Act
    result = evaluate(cli_env, prompt, "--run", str(missing), "--run", str(valid))

    # Assert
    assert result.returncode == 0, result.stderr
    failed, succeeded = read_report(env)["calls"]
    assert failed["run"] == FIRST
    assert "input.json" in failed["error"]
    assert failed["candidates"] == []
    assert succeeded["run"] == SECOND
    assert succeeded["error"] is None
    assert [entry["word"] for entry in succeeded["candidates"]] == [WORD]


def test_a_missing_prompt_exits_1_before_any_call(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    save_run(env, FIRST)
    cli_env = fake_cli(tmp_path, env, "[]")
    missing = tmp_path / "missing-prompt.md"

    # Act
    result = evaluate(cli_env, missing)

    # Assert
    assert result.returncode == 1
    assert result.stderr.startswith("eval-judge: ")
    assert missing.name in result.stderr
    assert not (tmp_path / "argv").exists()
    assert not evaluation_dir(env).parent.exists()


def test_evaluation_leaves_the_reports_directory_unchanged(
    env: dict[str, str], tmp_path: Path, prompt: Path
) -> None:
    # Arrange
    save_run(env, FIRST, decision(WORD, "keep"))
    second = save_run(env, SECOND)
    reports = reports_of(env)
    write_json(reports / "state.json", {"last_run": NOW})
    write_json(reports / "latest.json", {"path": str(second / "candidates.json")})
    before = {path: path.read_bytes() for path in reports.rglob("*") if path.is_file()}
    cli_env = fake_cli(tmp_path, env, json.dumps([item(WORD)]))

    # Act
    result = evaluate(cli_env, prompt)

    # Assert
    assert result.returncode == 0, result.stderr
    assert (evaluation_dir(env) / "report.json").is_file()
    assert {
        path: path.read_bytes() for path in reports.rglob("*") if path.is_file()
    } == before
