import json
import subprocess
from pathlib import Path

import pytest
from support import (
    AKAPEN,
    DAY,
    candidate,
    fake_cli,
    invoke,
    isolated_env,
    notice_context,
    read_json,
    reports_of,
    request,
    review,
    write_review_candidates,
)

MORNING = "2026-11-27T09:00:00+09:00"
EVENING = "2026-11-27T17:30:05+09:00"


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    return isolated_env(tmp_path)


def run_at(env: dict[str, str], now: str) -> Path:
    result = subprocess.run(
        [*AKAPEN, "run", "--now", now],
        env=env,
        cwd=env["HOME"],
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    return Path(result.stdout.strip())


def test_two_runs_on_the_same_day_write_separate_directories(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    cli_env = fake_cli(tmp_path, env, json.dumps([candidate("項目群")]))
    first = run_at(cli_env, MORNING)
    first_bytes = first.read_bytes()

    # Act
    second = run_at(cli_env, EVENING)

    # Assert
    reports = reports_of(env)
    assert first.parent == reports / "2026-11-27T090000"
    assert second.parent == reports / "2026-11-27T173005"
    assert first.read_bytes() == first_bytes
    assert read_json(reports / "latest.json") == {"path": str(second)}


def test_a_second_run_with_the_identical_timestamp_gets_a_numbered_directory(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    cli_env = fake_cli(tmp_path, env, "[]")
    first = run_at(cli_env, MORNING)

    # Act
    second = run_at(cli_env, MORNING)

    # Assert
    assert first.parent.name == "2026-11-27T090000"
    assert second.parent.name == "2026-11-27T090000-2"


def test_notice_decisions_and_review_follow_a_date_only_report_directory(
    env: dict[str, str],
) -> None:
    # Arrange
    pending = {**candidate("項目群"), "id": "p1"}
    banned = {**candidate("束"), "id": "b1", "decision": "ban"}
    path = write_review_candidates(env, pending, banned)

    # Act
    notice = invoke(env, "notice")
    decisions = invoke(env, "decisions")
    with review(env) as (_, url):
        status, _, payload = request(url, "candidates")

    # Assert
    assert path.parent == reports_of(env) / DAY
    assert notice_context(notice).startswith("未選別の言葉の候補が 1 件あります。")
    assert [item["id"] for item in json.loads(decisions.stdout)] == ["b1"]
    assert status == 200
    assert json.loads(payload)["week"] == DAY
