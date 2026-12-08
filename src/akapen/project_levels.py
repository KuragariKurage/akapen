"""Read the rule levels from the nearest project file."""

import os
import tomllib
from dataclasses import replace
from pathlib import Path
from typing import Literal

from akapen.rules import Rule, RulesError, RuleSet

PROJECT_FILE = Path(".akapen/rules.toml")
type Level = Literal["error", "warn"]


def read_levels(path: Path) -> dict[str, Level]:
    try:
        if not path.is_file():
            raise RulesError(f"{path}: project configuration must be a regular file")
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise RulesError(f"cannot read project file {path}: {error}") from error
    try:
        data = tomllib.loads(text)
    except (ValueError, RecursionError) as error:
        raise RulesError(f"invalid TOML in {path}: {error}") from error

    if unknown := sorted(data.keys() - {"levels"}):
        raise RulesError(f"{path}: unknown top-level key(s) {', '.join(unknown)}")
    levels = data.get("levels", {})
    if not isinstance(levels, dict):
        raise RulesError(f"{path}: 'levels' must be a table")
    for label, level in levels.items():
        if level not in ("error", "warn"):
            raise RulesError(f"{path}: level for {label!r} must be 'error' or 'warn'")
    return levels


def load_project_levels(directory: str | Path) -> tuple[Path, dict[str, Level]] | None:
    cwd = Path(os.path.abspath(directory))
    for parent in (cwd, *cwd.parents):
        path = parent / PROJECT_FILE
        try:
            path.lstat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as error:
            raise RulesError(f"cannot access project file {path}: {error}") from error
        return path, read_levels(path)
    return None


def rules_for_project(rule_set: RuleSet, directory: str | Path) -> RuleSet:
    project = load_project_levels(directory)
    if project is None:
        return rule_set
    _, levels = project
    if not levels:
        return rule_set

    def with_level(rule: Rule) -> Rule:
        level = levels.get(rule.label)
        return replace(rule, level=level) if level is not None else rule

    return RuleSet(
        words=tuple(with_level(rule) for rule in rule_set.words),
        usages=tuple(with_level(rule) for rule in rule_set.usages),
    )
