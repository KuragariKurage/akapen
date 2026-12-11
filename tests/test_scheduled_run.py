from pathlib import Path

import pytest
from support import (
    NOW,
    fake_cli,
    invoke,
    isolated_env,
    notice_context,
    read_json,
    reports_of,
    write_json,
)

PREVIOUS = "2026-11-20T17:00:00+09:00"
AFTER_START = "2026-11-27T17:15:00+09:00"
NEXT_FRIDAY = "2026-12-04T17:00:00+09:00"


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    return {
        **fake_cli(tmp_path, isolated_env(tmp_path), "[]"),
        "AKAPEN_CONFIG_DIR": str(tmp_path / "config"),
    }


def configure(env: dict[str, str], settings: str) -> None:
    config = Path(env["AKAPEN_CONFIG_DIR"]) / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(f"[schedule]\n{settings}\n", encoding="utf-8")


def judge_calls(tmp_path: Path) -> int:
    log = tmp_path / "judge-calls"
    return len(log.read_text(encoding="utf-8").splitlines()) if log.exists() else 0


def run_directories(reports: Path) -> int:
    return sum(entry.is_dir() for entry in reports.iterdir()) if reports.exists() else 0


def test_first_scheduled_run_invokes_judge_and_records_both_times(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    state = reports_of(env) / "state.json"

    # Act
    result = invoke(env, "run", "--if-due")

    # Assert
    assert result.returncode == 0, result.stderr
    assert judge_calls(tmp_path) == 1
    assert read_json(state) == {"last_run": NOW, "last_attempt": NOW}


def test_recent_success_skips_silently_without_a_run_or_stats(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    reports = reports_of(env)
    previous = {"last_run": AFTER_START}
    write_json(reports / "state.json", previous)

    # Act
    result = invoke(env, "run", "--if-due", now="2026-11-27T17:30:00+09:00")

    # Assert
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    assert judge_calls(tmp_path) == run_directories(reports) == 0
    assert not (reports / "stats.json").exists()
    assert read_json(reports / "state.json") == previous


def test_new_scheduled_time_invokes_judge_and_advances_last_run(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    state = reports_of(env) / "state.json"
    write_json(state, {"last_run": PREVIOUS})

    # Act
    result = invoke(env, "run", "--if-due")

    # Assert
    assert result.returncode == 0, result.stderr
    assert judge_calls(tmp_path) == 1
    assert read_json(state)["last_run"] == NOW


def test_three_missed_daily_times_produce_one_run(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    configure(env, 'cron = "0 17 * * *"')
    reports = reports_of(env)
    write_json(reports / "state.json", {"last_run": "2026-11-24T17:00:00+09:00"})

    # Act
    result = invoke(env, "run", "--if-due")

    # Assert
    assert result.returncode == 0, result.stderr
    assert judge_calls(tmp_path) == run_directories(reports) == 1


@pytest.mark.parametrize("state_contents", [f'{{"last_run": "{PREVIOUS}"}}', "{"])
def test_disabled_schedule_skips_a_due_run(
    env: dict[str, str], tmp_path: Path, state_contents: str
) -> None:
    # Arrange
    configure(env, "enabled = false")
    reports = reports_of(env)
    reports.mkdir(parents=True)
    state = reports / "state.json"
    state.write_text(state_contents, encoding="utf-8")

    # Act
    result = invoke(env, "run", "--if-due")

    # Assert
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    assert judge_calls(tmp_path) == run_directories(reports) == 0
    assert state.read_text(encoding="utf-8") == state_contents


def test_failed_scheduled_run_waits_until_after_the_next_scheduled_time(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    failing = fake_cli(tmp_path, env, "[]", status=7)
    state = reports_of(env) / "state.json"
    write_json(state, {"last_run": PREVIOUS})

    # Act
    failure = invoke(failing, "run", "--if-due")
    failed_state = read_json(state)
    skipped = invoke(failing, "run", "--if-due", now=AFTER_START)
    calls_before_next = judge_calls(tmp_path)
    next_attempt = "2026-12-04T17:15:00+09:00"
    retried = invoke(failing, "run", "--if-due", now=next_attempt)

    # Assert
    assert failure.returncode == 1
    assert failed_state == {"last_run": PREVIOUS, "last_attempt": NOW}
    assert (skipped.returncode, skipped.stdout, skipped.stderr) == (0, "", "")
    assert calls_before_next == 1
    assert retried.returncode == 1
    assert judge_calls(tmp_path) == 2
    assert read_json(state) == {"last_run": PREVIOUS, "last_attempt": next_attempt}


def test_manual_run_records_an_attempt_even_when_the_schedule_is_disabled(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    configure(env, "enabled = false")

    # Act
    result = invoke(env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert judge_calls(tmp_path) == 1
    assert read_json(reports_of(env) / "state.json")["last_attempt"] == NOW


def test_manual_run_after_the_scheduled_time_satisfies_that_occurrence(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    reports = reports_of(env)
    write_json(reports / "state.json", {"last_run": PREVIOUS})

    # Act
    manual = invoke(env, "run", now=AFTER_START)
    scheduled = invoke(env, "run", "--if-due", now="2026-12-04T16:59:00+09:00")

    # Assert
    assert manual.returncode == 0, manual.stderr
    assert (scheduled.returncode, scheduled.stdout, scheduled.stderr) == (0, "", "")
    assert judge_calls(tmp_path) == run_directories(reports) == 1
    assert read_json(reports / "state.json") == {
        "last_run": AFTER_START,
        "last_attempt": AFTER_START,
    }


@pytest.mark.parametrize("state_contents", [None, "{"])
def test_invalid_cron_is_logged_and_reported_in_notice_without_calling_judge(
    env: dict[str, str], tmp_path: Path, state_contents: str | None
) -> None:
    # Arrange
    configure(env, 'cron = "0 0 31 2 *"')
    reports = reports_of(env)
    log = reports / "schedule_error.log"
    state = reports / "state.json"
    if state_contents is not None:
        reports.mkdir(parents=True)
        state.write_text(state_contents, encoding="utf-8")

    # Act
    result = invoke(env, "run", "--if-due")
    notice = invoke(env, "notice")

    # Assert
    assert result.returncode == 1
    assert result.stdout == ""
    assert "schedule.cron" in result.stderr
    assert log.read_text(encoding="utf-8") == result.stderr
    assert read_json(reports / "last_error.json") == {"path": str(log), "at": NOW}
    assert str(log) in notice_context(notice)
    assert judge_calls(tmp_path) == run_directories(reports) == 0
    if state_contents is None:
        assert not state.exists()
    else:
        assert state.read_text(encoding="utf-8") == state_contents
    assert not (reports / "stats.json").exists()


def test_fixed_config_clears_the_schedule_error_even_when_not_due(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    configure(env, 'cron = "invalid"')
    reports = reports_of(env)
    write_json(reports / "state.json", {"last_run": NOW})
    failure = invoke(env, "run", "--if-due")
    notice_existed = (reports / "last_error.json").exists()
    configure(env, 'cron = "0 17 * * 5"')

    # Act
    result = invoke(env, "run", "--if-due")

    # Assert
    assert failure.returncode == 1 and notice_existed
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    assert not (reports / "last_error.json").exists()
    assert judge_calls(tmp_path) == 0


def test_valid_config_keeps_the_judge_failure_notice_when_not_due(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    failing = fake_cli(tmp_path, env, "[]", status=7)
    failure = invoke(failing, "run", now=AFTER_START)
    error = reports_of(env) / "last_error.json"
    previous = read_json(error)

    # Act
    result = invoke(failing, "run", "--if-due", now="2026-12-04T16:59:00+09:00")

    # Assert
    assert failure.returncode == 1
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    assert read_json(error) == previous
    assert judge_calls(tmp_path) == 1


def test_scan_rejects_the_run_only_if_due_flag(env: dict[str, str]) -> None:
    # Arrange
    reports = reports_of(env)

    # Act
    result = invoke(env, "scan", "--if-due")

    # Assert
    assert result.returncode == 2
    assert "--if-due" in result.stderr
    assert not reports.exists()
