"""Build judge examples from rules and past candidate decisions."""

from collections.abc import Iterable
from typing import Any

from akapen.rules import Rule


def valid_example_text(value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def build_preferences(
    rules: Iterable[Rule], candidates: Iterable[dict[str, Any]]
) -> dict[str, list[dict[str, Any]]]:
    complaints: list[dict[str, Any]] = []
    declined: list[dict[str, Any]] = []
    for item in candidates:
        word, meaning = item.get("word"), item.get("meaning")
        if not valid_example_text(word) or not valid_example_text(meaning):
            continue
        kind, decision = item.get("kind"), item.get("decision")
        example = {"word": word, "meaning": meaning}
        if kind == "flagged" and decision in ("ban", "warn"):
            complaints.append(example)
        elif decision == "keep" and kind in ("flagged", "judged", "usage"):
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
