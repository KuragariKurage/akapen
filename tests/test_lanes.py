import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from support import (
    CLAUDE,
    JUDGE_MARKER,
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

from akapen import judge


@pytest.fixture
def scan_data() -> dict[str, list[str]]:
    return {"banned": [], "banned_usages": [], "sample": []}


def without_lane(word: str, kind: str) -> dict[str, Any]:
    return {
        **{key: value for key, value in candidate(word).items() if key != "lane"},
        "kind": kind,
        "examples": [],
    }


def test_run_stores_the_lane_of_judged_and_usage_candidates(tmp_path: Path) -> None:
    # Arrange
    env = isolated_env(tmp_path)
    line = "設定項目を設定一覧から選び直します。"
    write_transcript(
        Path(env[CLAUDE]) / "project/chat.jsonl", claude("assistant", blocks(line))
    )
    items = [
        {**candidate("設定の束"), "lane": "preference"},
        {**candidate("修正の歩幅"), "lane": "exploration"},
        {
            **without_lane("結論を繰り返す", "usage"),
            "lane": "preference",
            "examples": [line],
        },
        {
            **without_lane("同じ動詞を重ねる", "usage"),
            "lane": "exploration",
            "examples": [line],
        },
    ]
    cli_env = fake_cli(tmp_path, env, json.dumps(items))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    candidates = read_json(Path(result.stdout.strip()))["candidates"]
    assert [(item["word"], item["kind"], item["lane"]) for item in candidates] == [
        ("設定の束", "judged", "preference"),
        ("修正の歩幅", "judged", "exploration"),
        ("結論を繰り返す", "usage", "preference"),
        ("同じ動詞を重ねる", "usage", "exploration"),
    ]


def test_flagged_candidates_are_accepted_without_a_lane(
    scan_data: dict[str, list[str]],
) -> None:
    # Arrange
    items = [
        {**without_lane("設定の束", "flagged"), "lane": None},
        without_lane("修正の歩幅", "flagged"),
    ]

    # Act
    parsed = judge.parse_candidates(json.dumps(items), scan_data, "")

    # Assert
    assert [(item["word"], item["lane"]) for item in parsed] == [
        ("設定の束", None),
        ("修正の歩幅", None),
    ]


def test_a_flagged_candidate_with_a_lane_is_dropped(
    scan_data: dict[str, list[str]],
) -> None:
    # Arrange
    item = {**without_lane("設定の束", "flagged"), "lane": "preference"}

    # Act
    parsed = judge.parse_candidates(json.dumps([item]), scan_data, "")

    # Assert
    assert parsed == []


def test_judged_or_usage_candidates_without_a_known_lane_are_dropped(
    scan_data: dict[str, list[str]],
) -> None:
    # Arrange
    items = [
        without_lane("設定の束", "judged"),
        {**without_lane("修正の歩幅", "judged"), "lane": None},
        {**without_lane("確認の足場", "judged"), "lane": "other"},
        without_lane("結論を繰り返す", "usage"),
        {**without_lane("同じ動詞を重ねる", "usage"), "lane": None},
        {**without_lane("理由を列挙する", "usage"), "lane": "other"},
    ]

    # Act
    parsed = judge.parse_candidates(json.dumps(items), scan_data, "")

    # Assert
    assert parsed == []


def test_lenient_parsing_records_an_unknown_lane_as_none(
    scan_data: dict[str, list[str]],
) -> None:
    # Arrange
    items = [
        without_lane("設定の束", "judged"),
        {**without_lane("結論を繰り返す", "usage"), "lane": "other"},
    ]

    # Act
    parsed = judge.parse_candidates(json.dumps(items), scan_data, "", strict_lane=False)

    # Assert
    assert [(item["kind"], item["lane"]) for item in parsed] == [
        ("judged", "none"),
        ("usage", "none"),
    ]


def test_run_judge_sends_the_given_prompt_instead_of_the_packaged_one(
    tmp_path: Path,
    scan_data: dict[str, list[str]],
) -> None:
    # Arrange
    env = fake_cli(tmp_path, isolated_env(tmp_path), "[]")
    reports = reports_of(env)
    input_path = reports / "input.json"
    write_json(input_path, scan_data)
    prompt = "Return an empty array for this evaluation."
    script = """
import sys
from pathlib import Path

from akapen.judge import run_judge
from akapen.reports import read_object

input_path, reports = map(Path, sys.argv[1:3])
candidates, error = run_judge(input_path, read_object(input_path), reports, sys.argv[3])
assert candidates == [], error
"""

    # Act
    result = subprocess.run(
        [sys.executable, "-c", script, str(input_path), str(reports), prompt],
        env=env,
        cwd=env["HOME"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )

    # Assert
    assert result.returncode == 0, result.stderr
    argv = (tmp_path / "argv").read_bytes().split(b"\0")
    assert argv[-2].decode() == prompt


def test_the_packaged_prompt_starts_with_the_judge_marker_and_names_both_lanes() -> (
    None
):
    # Arrange
    expected_terms = ("preference", "exploration", "preferences")

    # Act
    prompt = judge.judge_prompt()

    # Assert
    assert prompt.splitlines()[0] == JUDGE_MARKER
    assert all(term in prompt for term in expected_terms)
