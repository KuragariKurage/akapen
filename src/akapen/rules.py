"""Load and validate the banned-word rules file."""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from akapen.paths import rules_path

KINDS = ("word", "usage")
KNOWN_FILTERS = frozenset({"standalone-noun"})
ALLOWED_KEYS = frozenset(
    {"level", "label", "pattern", "excludes", "filter", "suggestion", "hits", "misses"}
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


def compile_pattern(entry: dict[str, object], where: str) -> re.Pattern[str] | None:
    if "pattern" not in entry:
        return None
    source = required_string(entry, "pattern", where)
    try:
        return re.compile(source)
    except re.error as error:
        raise RulesError(f"{where}: pattern does not compile: {error}") from error


def parse_filter(entry: dict[str, object], where: str) -> str | None:
    if "filter" not in entry:
        return None
    name = required_string(entry, "filter", where)
    if name not in KNOWN_FILTERS:
        raise RulesError(f"{where}: unknown filter '{name}'")
    return name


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
    pattern = compile_pattern(entry, where)
    hits = string_list(entry, "hits", where)
    if pattern is None and hits:
        raise RulesError(f"{where}: 'hits' requires 'pattern'")
    if pattern is not None and not hits:
        raise RulesError(f"{where}: 'pattern' requires at least one 'hits' example")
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
