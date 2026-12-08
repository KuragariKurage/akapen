"""Count and preserve weekly rule matches in Japanese assistant replies."""

import re
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any

from akapen.matching import detecting, find_hits
from akapen.reports import read_object, report_lock, write_json
from akapen.rules import RuleSet
from akapen.transcripts import assistant_replies, japanese_prose

STATS_FILE = "stats.json"
DEFAULT_WEEKS = 8
DAYS_PER_WEEK = 7
WHITESPACE = re.compile(r"\s")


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


def update_stats(
    reports: Path, now: datetime, weeks: int, rule_set: RuleSet
) -> dict[str, Any]:
    counted = count_weeks(range_start(now, weeks), now, rule_set)
    reports.mkdir(parents=True, exist_ok=True)
    with report_lock(reports):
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
