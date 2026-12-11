from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from akapen.schedule import ScheduleError, load_schedule, parse_cron


def test_latest_includes_the_exact_friday_start() -> None:
    # Arrange
    now = datetime.fromisoformat("2026-12-11T17:00:00+09:00")
    cron = parse_cron("0 17 * * 5")

    # Act
    latest = cron.latest_at_or_before(now)

    # Assert
    assert latest == now


def test_latest_before_friday_start_is_the_previous_friday() -> None:
    # Arrange
    now = datetime.fromisoformat("2026-12-11T16:59:00+09:00")
    cron = parse_cron("0 17 * * 5")

    # Act
    latest = cron.latest_at_or_before(now)

    # Assert
    assert latest == datetime.fromisoformat("2026-12-04T17:00:00+09:00")


def test_next_excludes_the_exact_friday_start() -> None:
    # Arrange
    now = datetime.fromisoformat("2026-12-11T17:00:00+09:00")
    cron = parse_cron("0 17 * * 5")

    # Act
    following = cron.next_after(now)

    # Assert
    assert following == datetime.fromisoformat("2026-12-18T17:00:00+09:00")


@pytest.mark.parametrize("day", [7, 8, 9])
def test_quarter_hours_match_only_in_the_configured_hours_on_monday_and_wednesday(
    day: int,
) -> None:
    # Arrange
    cron = parse_cron("*/15 9-10 * * 1,3")
    start = datetime.fromisoformat(f"2026-12-{day:02}T08:45:00+09:00")
    expected = (
        [
            start.replace(hour=hour, minute=minute)
            for hour in (9, 10)
            for minute in (0, 15, 30, 45)
        ]
        if day != 8
        else []
    )

    # Act
    matches = []
    current = cron.next_after(start.replace(minute=44))
    while current <= start.replace(hour=11, minute=0):
        matches.append(current)
        current = cron.next_after(current)

    # Assert
    assert matches == expected


def test_weekday_seven_and_zero_both_match_sunday() -> None:
    # Arrange
    saturday = datetime.fromisoformat("2026-12-12T00:00:00+09:00")
    sunday = saturday.replace(day=13)

    # Act
    next_times = [parse_cron(f"0 0 * * {day}").next_after(saturday) for day in (0, 7)]

    # Assert
    assert next_times == [sunday, sunday]


def test_restricted_day_fields_match_either_the_first_or_a_monday() -> None:
    # Arrange
    cron = parse_cron("0 0 1 * 1")
    monday = datetime.fromisoformat("2026-11-30T00:00:00+09:00")
    first = datetime.fromisoformat("2026-12-01T00:00:00+09:00")

    # Act
    next_after_monday = cron.next_after(monday)
    next_after_first = cron.next_after(first)

    # Assert
    assert next_after_monday == first
    assert next_after_first == first.replace(day=7)


def test_wildcard_day_of_month_matches_mondays_only() -> None:
    # Arrange
    cron = parse_cron("0 0 * * 1")
    monday = datetime.fromisoformat("2026-11-30T00:00:00+09:00")

    # Act
    following = cron.next_after(monday)

    # Assert
    assert following == datetime.fromisoformat("2026-12-07T00:00:00+09:00")


@pytest.mark.parametrize(
    ("expression", "field"),
    [
        ("0 0 * *", "5"),
        ("0 0 * * * *", "5"),
        ("", "5"),
        ("60 * * * *", "分"),
        ("* 24 * * *", "時"),
        ("* * 0 * *", "日"),
        ("* * * 13 *", "月"),
        ("* * * * 8", "曜日"),
        ("*/0 * * * *", "分"),
        ("5-1 * * * *", "分"),
        ("* * * * MON", "曜日"),
        ("@weekly", "5"),
        ("* * L * *", "日"),
    ],
)
def test_invalid_cron_reports_the_field_or_problem(expression: str, field: str) -> None:
    # Arrange
    prefix = "schedule.cron"

    # Act
    with pytest.raises(ScheduleError) as error:
        parse_cron(expression)

    # Assert
    assert str(error.value).startswith(prefix)
    assert field in str(error.value)


def test_cron_without_a_possible_match_reports_a_schedule_error() -> None:
    # Arrange
    now = datetime.fromisoformat("2026-12-11T17:00:00+09:00")

    # Act
    with pytest.raises(ScheduleError) as error:
        parse_cron("0 0 31 2 *").latest_at_or_before(now)

    # Assert
    assert "一致する時刻" in str(error.value)


@pytest.mark.parametrize("content", [None, "[other]\nvalue = 1\n"])
def test_missing_config_or_schedule_uses_the_enabled_friday_default(
    tmp_path: Path, content: str | None
) -> None:
    # Arrange
    path = tmp_path / "config.toml"
    if content is not None:
        path.write_text(content, encoding="utf-8")

    # Act
    config = load_schedule(path)

    # Assert
    assert config.enabled is True
    assert config.cron.expression == "0 17 * * 5"


def test_disabled_config_keeps_the_default_cron(tmp_path: Path) -> None:
    # Arrange
    path = tmp_path / "config.toml"
    path.write_text("[schedule]\nenabled = false\n", encoding="utf-8")

    # Act
    config = load_schedule(path)

    # Assert
    assert config.enabled is False
    assert config.cron.expression == "0 17 * * 5"


def test_invalid_toml_reports_a_schedule_error(tmp_path: Path) -> None:
    # Arrange
    path = tmp_path / "config.toml"
    path.write_text("[schedule\n", encoding="utf-8")

    # Act
    with pytest.raises(ScheduleError) as error:
        load_schedule(path)

    # Assert
    assert "config.toml" in str(error.value)
    assert "TOML" in str(error.value)


@pytest.mark.parametrize(
    ("content", "field"),
    [
        ('[schedule]\nenabled = "yes"\n', "schedule.enabled"),
        ("[schedule]\ncron = 5\n", "schedule.cron"),
        ("schedule = []\n", "schedule"),
    ],
)
def test_config_with_the_wrong_type_names_the_field(
    tmp_path: Path, content: str, field: str
) -> None:
    # Arrange
    path = tmp_path / "config.toml"
    path.write_text(content, encoding="utf-8")

    # Act
    with pytest.raises(ScheduleError) as error:
        load_schedule(path)

    # Assert
    assert field in str(error.value)


def test_daily_schedule_finds_a_real_occurrence_across_the_spring_clock_change() -> (
    None
):
    # Arrange
    zone = ZoneInfo("America/New_York")
    cron = parse_cron("30 2 * * *")
    now = datetime(2026, 3, 8, 3, tzinfo=zone)

    # Act
    latest = cron.latest_at_or_before(now)
    following = cron.next_after(now)

    # Assert
    assert latest == datetime(2026, 3, 7, 2, 30, tzinfo=zone)
    assert following == datetime(2026, 3, 9, 2, 30, tzinfo=zone)
