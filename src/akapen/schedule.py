"""Parse and evaluate local scan schedules."""

import re
import tomllib
from bisect import bisect_right
from calendar import monthrange
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from pathlib import Path

from akapen.paths import config_dir
from akapen.transcripts import parse_time

DEFAULT_CRON = "0 17 * * 5"
SEARCH_YEARS = 10
LEAP_YEAR = 2000
MINUTES_PER_HOUR = 60
DAYS_PER_WEEK = 7
FIELDS = (("分", 0, 59), ("時", 0, 23), ("日", 1, 31), ("月", 1, 12), ("曜日", 0, 7))
FIELD_ITEM = re.compile(
    r"(?P<start>\*|[0-9]+)(?:-(?P<end>[0-9]+))?(?:/(?P<step>[0-9]+))?"
)
NO_MATCH = "schedule.cron: 10 年以内に一致する時刻がありません。"


class ScheduleError(ValueError):
    """The scan schedule configuration is invalid."""


@dataclass(frozen=True)
class CronSchedule:
    expression: str
    minutes_of_day: tuple[int, ...]
    days: frozenset[int] | None
    months: frozenset[int]
    weekdays: frozenset[int] | None

    def latest_at_or_before(self, moment: datetime) -> datetime:
        return self._find(moment, forward=False)

    def next_after(self, moment: datetime) -> datetime:
        return self._find(moment, forward=True)

    def _matches_day(self, day: date) -> bool:
        if day.month not in self.months:
            return False
        weekday = (day.weekday() + 1) % DAYS_PER_WEEK
        if self.days is None:
            return self.weekdays is None or weekday in self.weekdays
        return day.day in self.days or (
            self.weekdays is not None and weekday in self.weekdays
        )

    def _find(self, moment: datetime, *, forward: bool) -> datetime:
        zone = moment.tzinfo
        if zone is None or moment.utcoffset() is None:
            raise ScheduleError(
                "cron の検索にはタイムゾーン付きの時刻を指定してください。"
            )
        limit = search_limit(moment, forward=forward)
        first_day = moment.toordinal()
        direction = 1 if forward else -1
        minute = moment.hour * MINUTES_PER_HOUR + moment.minute
        boundary = bisect_right(self.minutes_of_day, minute)
        for ordinal in range(first_day, limit.toordinal() + direction, direction):
            day = date.fromordinal(ordinal)
            if not self._matches_day(day):
                continue
            minutes = self.minutes_of_day
            if ordinal == first_day:
                minutes = minutes[boundary:] if forward else minutes[:boundary]
            for offset in minutes if forward else reversed(minutes):
                hour, minute = divmod(offset, MINUTES_PER_HOUR)
                match = datetime.combine(day, time(hour, minute), tzinfo=zone)
                if (forward and match > limit) or (not forward and match < limit):
                    break
                # Round-tripping skips wall times that do not exist during a clock change.
                try:
                    if match.astimezone(UTC).astimezone(zone) == match:
                        return match
                except OverflowError:
                    continue
        raise ScheduleError(NO_MATCH)


def search_limit(moment: datetime, *, forward: bool) -> datetime:
    year = moment.year + (SEARCH_YEARS if forward else -SEARCH_YEARS)
    if year < datetime.min.year:
        return datetime.min.replace(tzinfo=moment.tzinfo)
    if year > datetime.max.year:
        return datetime.max.replace(tzinfo=moment.tzinfo)
    day = min(moment.day, monthrange(year, moment.month)[1])
    return moment.replace(year=year, day=day)


def item_range(item: str, lower: int, upper: int) -> range:
    match = FIELD_ITEM.fullmatch(item)
    if match is None:
        raise ValueError
    start, end, step = match.groups()
    stride = int(step) if step else 1
    if start == "*":
        if end is not None:
            raise ValueError
        first, last = lower, upper
    else:
        first = int(start)
        last = int(end) if end else (upper if step else first)
    if not lower <= first <= last <= upper or stride < 1:
        raise ValueError
    return range(first, last + 1, stride)


def parse_field(field: str, name: str, lower: int, upper: int) -> frozenset[int]:
    try:
        return frozenset(
            value
            for item in field.split(",")
            for value in item_range(item, lower, upper)
        )
    except ValueError as error:
        raise ScheduleError(f"schedule.cron の「{name}」が無効です。") from error


def parse_cron(expression: str) -> CronSchedule:
    fields = expression.split()
    if len(fields) != len(FIELDS):
        raise ScheduleError(
            "schedule.cron は分、時、日、月、曜日の 5 項目で指定してください。"
        )
    minutes, hours, days, months, weekdays = (
        parse_field(field, *limits)
        for field, limits in zip(fields, FIELDS, strict=True)
    )
    day_field = None if fields[2] == "*" else days
    weekday_field = (
        None if fields[4] == "*" else frozenset(day % DAYS_PER_WEEK for day in weekdays)
    )
    if weekday_field is None and not any(
        min(days) <= monthrange(LEAP_YEAR, month)[1] for month in months
    ):
        raise ScheduleError(NO_MATCH)
    minutes_of_day = tuple(
        hour * MINUTES_PER_HOUR + minute
        for hour in sorted(hours)
        for minute in sorted(minutes)
    )
    return CronSchedule(
        " ".join(fields), minutes_of_day, day_field, months, weekday_field
    )


@dataclass(frozen=True)
class ScheduleConfig:
    enabled: bool
    cron: CronSchedule


def load_schedule(path: Path | None = None) -> ScheduleConfig:
    path = path if path is not None else config_dir() / "config.toml"
    try:
        with path.open("rb") as stream:
            data = tomllib.load(stream)
    except FileNotFoundError:
        data = {}
    except (tomllib.TOMLDecodeError, UnicodeError) as error:
        raise ScheduleError(f"{path}: TOML の構文が無効です。") from error
    except OSError as error:
        raise ScheduleError(f"{path}: 設定を読み込めません。") from error

    schedule = data.get("schedule", {})
    if not isinstance(schedule, dict):
        raise ScheduleError(
            "config.toml の schedule は [schedule] として指定してください。"
        )
    enabled = schedule.get("enabled", True)
    expression = schedule.get("cron", DEFAULT_CRON)
    if not isinstance(enabled, bool):
        raise ScheduleError(
            "schedule.enabled は true または false で指定してください。"
        )
    if not isinstance(expression, str):
        raise ScheduleError("schedule.cron は文字列で指定してください。")
    return ScheduleConfig(enabled, parse_cron(expression))


def is_due(
    config: ScheduleConfig,
    moment: datetime,
    last_run: str | None,
    last_attempt: str | None,
) -> bool:
    if not config.enabled:
        return False
    latest = config.cron.latest_at_or_before(moment).astimezone(UTC)
    previous = (
        parse_time(value).astimezone(UTC)
        for value in (last_run, last_attempt)
        if value is not None
    )
    return all(latest > when for when in previous)
