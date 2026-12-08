"""Count and preserve weekly rule matches in Japanese assistant replies."""

import json
import os
import re
import sys
from collections.abc import Iterable
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from akapen.matching import detecting, find_hits
from akapen.reports import read_object, report_lock, write_json
from akapen.rules import Rule, RuleSet, load_rules
from akapen.transcripts import assistant_replies, japanese_prose

STATS_FILE = "stats.json"
DEFAULT_WEEKS = 8
SYSTEM_ZONE_FILE = "/etc/localtime"
DAYS_PER_WEEK = 7
WHITESPACE = re.compile(r"\s")
RATE_SCALE = 10_000
SPARSE_WEEK_DIVISOR = 10
TEXT_COLUMN_WIDTH = 7
EMPTY_MESSAGE = "集計できる返答がありません"


def local_time(when: datetime) -> datetime:
    zone_name = os.environ.get("TZ", SYSTEM_ZONE_FILE).removeprefix(":")
    if not zone_name:
        return when.astimezone()
    try:
        if Path(zone_name).is_absolute():
            with Path(zone_name).open("rb") as zone_file:
                zone = ZoneInfo.from_file(zone_file)
        else:
            zone = ZoneInfo(zone_name)
    except (OSError, ValueError, ZoneInfoNotFoundError):
        return when.astimezone()
    return when.astimezone(zone)


def week_of(when: datetime, now: datetime) -> str:
    day = when.astimezone(now.tzinfo).date()
    return (day - timedelta(days=day.weekday())).isoformat()


def range_start(now: datetime, weeks: int) -> datetime:
    day = now.date()
    days_back = day.weekday() + DAYS_PER_WEEK * (weeks - 1)
    monday = day - timedelta(days=min(days_back, day.toordinal() - 1))
    return datetime.combine(monday, time.min, tzinfo=now.tzinfo)


def count_weeks(
    since: datetime, now: datetime, rule_set: RuleSet
) -> dict[str, dict[str, Any]]:
    weeks: dict[str, dict[str, Any]] = {}
    word_rules = detecting(rule_set.words)
    usage_rules = detecting(rule_set.usages)
    zeros = dict.fromkeys((rule.label for rule in (*word_rules, *usage_rules)), 0)
    computed_at = now.isoformat()
    for reply in assistant_replies(since, now):
        if not (prose := japanese_prose(reply.text)):
            continue
        week = week_of(reply.when, now)
        if week not in weeks:
            weeks[week] = {
                "messages": 0,
                "characters": 0,
                "counts": zeros.copy(),
                "computed_at": computed_at,
            }
        bucket = weeks[week]
        bucket["messages"] += 1
        bucket["characters"] += len(WHITESPACE.sub("", prose))
        for hit in find_hits(reply.text, rules=word_rules, usage_rules=usage_rules):
            bucket["counts"][hit.label] += 1
    return weeks


def is_count(value: object) -> bool:
    return type(value) is int and value >= 0


def is_bucket(bucket: object) -> bool:
    return (
        isinstance(bucket, dict)
        and is_count(bucket.get("messages"))
        and is_count(bucket.get("characters"))
        and isinstance(bucket.get("computed_at"), str)
        and isinstance(counts := bucket.get("counts"), dict)
        and all(is_count(count) for count in counts.values())
    )


def read_stats(reports: Path) -> dict[str, Any]:
    path = reports / STATS_FILE
    try:
        path.lstat()
    except FileNotFoundError:
        return {"weeks": {}}
    try:
        stored = read_object(path)
    except (RecursionError, TypeError, ValueError) as error:
        raise ValueError(f"{path}: {error}") from error
    weeks = stored.get("weeks")
    if not isinstance(weeks, dict):
        raise ValueError(f"{path}: expected an object of weekly statistics")
    for week, bucket in weeks.items():
        if not is_bucket(bucket):
            raise ValueError(f"{path}: invalid statistics for week {week}")
    return stored


def update_stats_locked(
    reports: Path, now: datetime, weeks: int, rule_set: RuleSet
) -> dict[str, Any]:
    """Recount and persist while the caller holds the reports lock."""
    counted = count_weeks(range_start(now, weeks), now, rule_set)
    stored = read_stats(reports)
    previous = stored["weeks"]
    replacements = {
        week: bucket
        for week, bucket in counted.items()
        if week not in previous or bucket["messages"] >= previous[week]["messages"]
    }
    updated = {**stored, "weeks": {**previous, **replacements}}
    write_json(reports / STATS_FILE, updated)
    return updated


def update_stats(
    reports: Path, now: datetime, weeks: int, rule_set: RuleSet
) -> dict[str, Any]:
    reports.mkdir(parents=True, exist_ok=True)
    with report_lock(reports):
        return update_stats_locked(reports, now, weeks, rule_set)


def rate_for(count: int | None, characters: int) -> float | None:
    if count is None or not characters:
        return None
    return round(count * RATE_SCALE / characters, 1)


def rule_row(rule: Rule, buckets: list[dict[str, Any]]) -> dict[str, Any]:
    counts = [bucket["counts"].get(rule.label) for bucket in buckets]
    return {
        "label": rule.label,
        "kind": rule.kind,
        "level": rule.level,
        "counts": counts,
        "rates": [
            rate_for(count, bucket["characters"])
            for count, bucket in zip(counts, buckets, strict=True)
        ],
    }


def level_totals(
    rows: list[dict[str, Any]], buckets: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    return [
        {
            "level": level,
            "rates": [
                rate_for(
                    sum(
                        row["counts"][index] or 0
                        for row in rows
                        if row["level"] == level
                    ),
                    bucket["characters"],
                )
                for index, bucket in enumerate(buckets)
            ],
        }
        for level in ("error", "warn")
    ]


def build_report(
    stored: dict[str, Any], now: datetime, weeks: int, rule_set: RuleSet
) -> dict[str, Any]:
    start = range_start(now, weeks).date().isoformat()
    current = week_of(now, now)
    in_range = [
        (week, bucket)
        for week, bucket in sorted(stored["weeks"].items())
        if start <= week <= current
    ]
    if not in_range:
        return {"weeks": [], "omitted_weeks": [], "totals": [], "rules": []}
    largest_complete = max(
        (bucket["characters"] for week, bucket in in_range if week != current),
        default=0,
    )
    omitted = {
        week
        for week, bucket in in_range
        if week != current
        and bucket["characters"] * SPARSE_WEEK_DIVISOR < largest_complete
    }
    listed = [(week, bucket) for week, bucket in in_range if week not in omitted]
    columns = [
        {
            "week": week,
            "partial": week == current,
            "messages": bucket["messages"],
            "characters": bucket["characters"],
        }
        for week, bucket in listed
    ]
    buckets = [bucket for _, bucket in listed]
    latest = max(0, len(columns) - (2 if columns[-1]["partial"] else 1))
    rows = [rule_row(rule, buckets) for rule in detecting(rule_set.all)]
    rows.sort(
        key=lambda row: (
            # All rules share the denominator, so counts preserve the unrounded order.
            (row["counts"][latest] or 0) if buckets[latest]["characters"] else 0,
            sum(count or 0 for count in row["counts"]),
        ),
        reverse=True,
    )
    return {
        "weeks": columns,
        "omitted_weeks": sorted(omitted),
        "totals": level_totals(rows, buckets),
        "rules": rows,
    }


def text_columns(values: Iterable[object]) -> str:
    return "".join(f" {str(value):>{TEXT_COLUMN_WIDTH}}" for value in values)


def format_report(report: dict[str, Any]) -> str:
    weeks = report["weeks"]
    if not weeks:
        return EMPTY_MESSAGE
    dates = [week["week"][5:] + ("*" if week["partial"] else "") for week in weeks]
    lines = [
        "週    " + text_columns(dates),
        "返答  " + text_columns([week["messages"] for week in weeks]),
        "文字数" + text_columns([week["characters"] for week in weeks]),
        "1 万字あたりの検出件数",
    ]
    unmatched = []
    for rule in report["rules"]:
        if any(rule["counts"]):
            rates = ["-" if rate is None else f"{rate:.1f}" for rate in rule["rates"]]
            lines.append(f"{rule['level']:<6}{text_columns(rates)}  {rule['label']}")
        else:
            unmatched.append(rule["label"])
    if unmatched:
        lines.append(f"検出なし {len(unmatched)} 件: {'、'.join(unmatched)}")
    if omitted := report["omitted_weeks"]:
        dates = "、".join(week[5:] for week in omitted)
        lines.append(f"返答の少ない週 {len(omitted)} 件を省略: {dates}")
    if any(week["partial"] for week in weeks):
        lines.append("* は集計中の週")
    return "\n".join(lines)


def stats_command(
    reports: Path, rules: Path, now: datetime, weeks: int, as_json: bool
) -> int:
    try:
        rule_set = load_rules(rules)
        stored = update_stats(reports, now, weeks, rule_set)
        report = build_report(stored, now, weeks, rule_set)
        print(
            json.dumps(report, ensure_ascii=False) if as_json else format_report(report)
        )
    except (OSError, OverflowError, ValueError) as error:
        print(f"akapen stats: {error}", file=sys.stderr)
        return 1
    return 0
