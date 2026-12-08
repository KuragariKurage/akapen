"""Load and validate the banned-word rules file."""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from akapen.paths import rules_path

KINDS = ("word", "usage")
KNOWN_FILTERS = frozenset({"standalone-noun"})
SENTENCE_LENGTH = "sentence-length"
KNOWN_CHECKS = frozenset({"list-item-sentences", "list-length-ratio", SENTENCE_LENGTH})
ALLOWED_KEYS = frozenset(
    {
        "level",
        "label",
        "pattern",
        "excludes",
        "filter",
        "suggestion",
        "hits",
        "misses",
        "check",
        "threshold",
        "min_length",
        "reason_pattern",
        "reason_suggestion",
    }
)
QUALIFIER = re.compile(r"（[^）]*）")


class RulesError(ValueError):
    pass


@dataclass(frozen=True)
class Rule:
    kind: str
    label: str
    suggestion: str
    pattern: re.Pattern[str] | None = None
    excludes: tuple[str, ...] = ()
    filter: str | None = None
    hits: tuple[str, ...] = ()
    misses: tuple[str, ...] = ()
    level: Literal["error", "warn"] = "error"
    check: str | None = None
    threshold: float | None = None
    min_length: int = 0
    reason_pattern: re.Pattern[str] | None = None
    reason_suggestion: str | None = None

    @property
    def detects(self) -> bool:
        return self.pattern is not None or self.check is not None


@dataclass(frozen=True)
class RuleSet:
    words: tuple[Rule, ...] = ()
    usages: tuple[Rule, ...] = ()

    @property
    def required(self) -> "RuleSet":
        return RuleSet(
            words=tuple(rule for rule in self.words if rule.level == "error"),
            usages=tuple(rule for rule in self.usages if rule.level == "error"),
        )

    @property
    def all(self) -> tuple[Rule, ...]:
        return (*self.words, *self.usages)


def label_words(label: str) -> list[str]:
    return [
        part.strip().removeprefix("〜") for part in QUALIFIER.sub("", label).split("、")
    ]


def required_string(entry: dict[str, object], key: str, where: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value:
        raise RulesError(f"{where}: '{key}' must be a non-empty string")
    return value


def string_list(entry: dict[str, object], key: str, where: str) -> tuple[str, ...]:
    value = entry.get(key, [])
    if not isinstance(value, list) or not all(
        isinstance(item, str) and item for item in value
    ):
        raise RulesError(f"{where}: '{key}' must be a list of non-empty strings")
    return tuple(value)


def compile_pattern(
    entry: dict[str, object], where: str, key: str = "pattern"
) -> re.Pattern[str] | None:
    if key not in entry:
        return None
    source = required_string(entry, key, where)
    try:
        return re.compile(source)
    except re.error as error:
        raise RulesError(f"{where}: {key} does not compile: {error}") from error


def parse_filter(entry: dict[str, object], where: str) -> str | None:
    if "filter" not in entry:
        return None
    name = required_string(entry, "filter", where)
    if name not in KNOWN_FILTERS:
        raise RulesError(f"{where}: unknown filter '{name}'")
    return name


def parse_check(
    entry: dict[str, object], kind: str, where: str
) -> tuple[str | None, float | None, int]:
    if "check" not in entry:
        if "threshold" in entry:
            raise RulesError(f"{where}: 'threshold' requires 'check'")
        if "min_length" in entry:
            raise RulesError(f"{where}: 'min_length' requires 'list-length-ratio'")
        return None, None, 0
    if kind != "usage":
        raise RulesError(f"{where}: 'check' is only valid in usage rules")
    name = required_string(entry, "check", where)
    if name not in KNOWN_CHECKS:
        raise RulesError(f"{where}: unknown check '{name}'")
    for key in ("pattern", "excludes", "filter"):
        if key in entry:
            raise RulesError(f"{where}: '{key}' cannot be used with 'check'")
    threshold = entry.get("threshold")
    if (
        not isinstance(threshold, (int, float))
        or isinstance(threshold, bool)
        or not threshold > 0
    ):
        raise RulesError(f"{where}: 'threshold' must be a positive number")
    if "min_length" in entry and name != "list-length-ratio":
        raise RulesError(f"{where}: 'min_length' requires 'list-length-ratio'")
    min_length = entry.get("min_length", 0)
    if type(min_length) is not int or min_length < 0:
        raise RulesError(f"{where}: 'min_length' must be a non-negative integer")
    return name, threshold, min_length


def parse_reason(
    entry: dict[str, object], check: str | None, where: str
) -> tuple[re.Pattern[str] | None, str | None]:
    has_pattern = "reason_pattern" in entry
    if has_pattern != ("reason_suggestion" in entry):
        raise RulesError(
            f"{where}: 'reason_pattern' and 'reason_suggestion' must be provided together"
        )
    if not has_pattern:
        return None, None
    if check is None:
        raise RulesError(f"{where}: 'reason_pattern' requires 'check'")
    return (
        compile_pattern(entry, where, "reason_pattern"),
        required_string(entry, "reason_suggestion", where),
    )


def parse_rule(kind: str, index: int, entry: object) -> Rule:
    where = f"{kind}[{index}]"
    if not isinstance(entry, dict):
        raise RulesError(f"{where}: entry must be a table")
    if unknown := sorted(set(entry) - ALLOWED_KEYS):
        raise RulesError(f"{where}: unknown key(s) {', '.join(unknown)}")
    label = required_string(entry, "label", where)
    where = f"{where} '{label}'"
    level = entry.get("level", "error")
    if level not in ("error", "warn"):
        raise RulesError(f"{where}: 'level' must be 'error' or 'warn'")
    check, threshold, min_length = parse_check(entry, kind, where)
    reason_pattern, reason_suggestion = parse_reason(entry, check, where)
    pattern = compile_pattern(entry, where)
    hits = string_list(entry, "hits", where)
    detector = (
        "check" if check is not None else "pattern" if pattern is not None else None
    )
    if detector is None and hits:
        raise RulesError(f"{where}: 'hits' requires 'pattern' or 'check'")
    if detector is not None and not hits:
        raise RulesError(f"{where}: '{detector}' requires at least one 'hits' example")
    return Rule(
        kind=kind,
        label=label,
        level=level,
        suggestion=required_string(entry, "suggestion", where),
        pattern=pattern,
        excludes=string_list(entry, "excludes", where),
        filter=parse_filter(entry, where),
        hits=hits,
        misses=string_list(entry, "misses", where),
        check=check,
        threshold=threshold,
        min_length=min_length,
        reason_pattern=reason_pattern,
        reason_suggestion=reason_suggestion,
    )


def parse_rules(data: dict[str, object]) -> RuleSet:
    if unknown := sorted(set(data) - set(KINDS)):
        raise RulesError(f"unknown top-level key(s) {', '.join(unknown)}")
    parsed: dict[str, tuple[Rule, ...]] = {}
    for kind in KINDS:
        entries = data.get(kind, [])
        if not isinstance(entries, list):
            raise RulesError(f"'{kind}' must be an array of tables")
        parsed[kind] = tuple(
            parse_rule(kind, index, entry) for index, entry in enumerate(entries)
        )
    rule_set = RuleSet(words=parsed["word"], usages=parsed["usage"])
    seen: set[str] = set()
    for entry in rule_set.all:
        if entry.label in seen:
            raise RulesError(f"duplicate label '{entry.label}'")
        seen.add(entry.label)
    return rule_set


def load_rules(path: Path | None = None) -> RuleSet:
    source = path or rules_path()
    try:
        data = tomllib.loads(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise RulesError(f"cannot read rules file {source}: {error}") from error
    except tomllib.TOMLDecodeError as error:
        raise RulesError(f"invalid TOML in {source}: {error}") from error
    return parse_rules(data)
