"""Build judge examples from rules and past candidate decisions."""

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any, TypeGuard

from akapen.rules import Rule
from akapen.transcripts import parse_time

EARLIEST_DECISION = datetime.min.replace(tzinfo=UTC)


def valid_example_text(value: object) -> TypeGuard[str]:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def decision_time(item: dict[str, Any]) -> datetime | None:
    value = item.get("decided_at")
    if not isinstance(value, str):
        return None
    try:
        return parse_time(value)
    except ValueError:
        return None


def decision_order(item: dict[str, Any]) -> tuple[bool, datetime]:
    when = decision_time(item)
    return when is not None, when or EARLIEST_DECISION


def latest_decisions(
    candidates: Iterable[dict[str, Any]],
) -> Iterable[dict[str, Any]]:
    latest: dict[tuple[bool, str], dict[str, Any]] = {}
    for item in candidates:
        word, kind, decision = item.get("word"), item.get("kind"), item.get("decision")
        if (
            not valid_example_text(word)
            or kind not in ("flagged", "judged", "usage")
            or decision not in ("keep", "ban", "warn")
        ):
            continue
        key = (kind == "usage", word)
        previous = latest.get(key)
        if previous is None or decision_order(item) >= decision_order(previous):
            latest[key] = item
    return latest.values()


def build_preferences(
    rules: Iterable[Rule], candidates: Iterable[dict[str, Any]]
) -> dict[str, list[dict[str, Any]]]:
    complaints: list[dict[str, Any]] = []
    declined: list[dict[str, Any]] = []
    for item in latest_decisions(candidates):
        word, meaning = item["word"], item.get("meaning")
        if not valid_example_text(meaning):
            continue
        kind, decision = item["kind"], item["decision"]
        example = {"word": word, "meaning": meaning}
        if kind == "flagged" and decision in ("ban", "warn"):
            complaints.append(example)
        elif decision == "keep":
            declined.append({**example, "kind": kind})
    return {
        "rules": [
            {
                "kind": rule.kind,
                "label": rule.label,
                "suggestion": rule.suggestion,
                "hit": rule.hits[0] if rule.hits else None,
            }
            for rule in rules
        ],
        "complaints": complaints,
        "declined": declined,
    }
