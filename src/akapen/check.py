"""Run every rule's hits and misses examples against the matcher."""

import sys
from dataclasses import dataclass
from pathlib import Path

from akapen.matching import detecting, find_hits
from akapen.project_levels import load_project_levels
from akapen.rules import Rule, RulesError, RuleSet, load_rules


@dataclass(frozen=True)
class Failure:
    label: str
    sentence: str
    expected_hit: bool


def reported_labels(text: str, rule_set: RuleSet) -> set[str]:
    hits = find_hits(
        text,
        rules=detecting(rule_set.words),
        usage_rules=detecting(rule_set.usages),
    )
    return {hit.label for hit in hits}


def entry_failures(entry: Rule, rule_set: RuleSet) -> list[Failure]:
    if not entry.detects:
        return []
    missed = [
        Failure(entry.label, sentence, expected_hit=True)
        for sentence in entry.hits
        if entry.label not in reported_labels(sentence, rule_set)
    ]
    reported = [
        Failure(entry.label, sentence, expected_hit=False)
        for sentence in entry.misses
        if entry.label in reported_labels(sentence, rule_set)
    ]
    return [*missed, *reported]


def describe(failure: Failure) -> str:
    if failure.expected_hit:
        return f"- {failure.label}: hits の「{failure.sentence}」が検出されません"
    return f"- {failure.label}: misses の「{failure.sentence}」が検出されます"


def check_project_levels(rule_set: RuleSet) -> Path | None:
    project = load_project_levels(Path.cwd())
    if project is None:
        return None
    path, levels = project
    unknown = sorted(levels.keys() - {rule.label for rule in rule_set.all})
    if unknown:
        labels = ", ".join(repr(label) for label in unknown)
        raise RulesError(f"{path}: unknown rule label(s) {labels}")
    return path


def check_rules(path: Path) -> int:
    try:
        rule_set = load_rules(path)
    except RulesError as error:
        print(f"akapen check: {error}", file=sys.stderr)
        return 1
    failures = [
        failure for entry in rule_set.all for failure in entry_failures(entry, rule_set)
    ]
    if failures:
        print(f"akapen check: {path} の例文 {len(failures)} 件が期待と違います")
        print("\n".join(describe(failure) for failure in failures))
        return 1
    try:
        project = check_project_levels(rule_set)
    except (OSError, RulesError) as error:
        print(f"akapen check: {error}", file=sys.stderr)
        return 1
    examples = sum(len(entry.hits) + len(entry.misses) for entry in rule_set.all)
    project_detail = f"（プロジェクト設定 {project}）" if project is not None else ""
    print(
        f"akapen check: {path} の {len(rule_set.all)} 件、例文 {examples} 件はすべて期待どおりです"
        f"{project_detail}"
    )
    return 0
