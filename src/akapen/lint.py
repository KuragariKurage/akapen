"""Check files and standard input against the configured writing rules."""

import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from akapen.matching import detecting, find_hits
from akapen.project_levels import rules_for_project
from akapen.rules import RulesError, RuleSet, load_rules


@dataclass(frozen=True)
class Report:
    path: str
    line: int
    level: str
    label: str
    matched: str
    excerpt: str
    advice: str


def lint_text(path: str, text: str, rule_set: RuleSet) -> list[Report]:
    by_label = {rule.label: rule for rule in rule_set.all}
    hits = find_hits(
        text, rules=detecting(rule_set.words), usage_rules=detecting(rule_set.usages)
    )
    return [
        Report(
            path=path,
            line=hit.line,
            level=by_label[hit.label].level,
            label=hit.label,
            matched=hit.matched,
            excerpt=hit.excerpt,
            advice=hit.advice or by_label[hit.label].suggestion,
        )
        for hit in hits
    ]


def read_input(path: str) -> str:
    try:
        if path == "-":
            return sys.stdin.buffer.read().decode("utf-8")
        return Path(path).read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise OSError(f"{path}: {error}") from error


def print_reports(reports: list[Report], counts: dict[str, int], as_json: bool) -> None:
    if as_json:
        print(
            json.dumps(
                {"reports": [asdict(report) for report in reports], "counts": counts},
                ensure_ascii=False,
            )
        )
        return
    for report in reports:
        print(
            f"{report.path}:{report.line} [{report.level}] 「{report.matched}」: "
            f"{report.excerpt} → {report.advice}"
        )
    print(f"error {counts['error']} 件、warn {counts['warn']} 件")


def lint(paths: list[str], rules: Path, as_json: bool, fail_on: str) -> int:
    try:
        rule_set = rules_for_project(load_rules(rules), os.curdir)
        inputs = [(path, read_input(path)) for path in paths or ["-"]]
    except (RulesError, OSError) as error:
        print(f"akapen lint: {error}", file=sys.stderr)
        return 2

    reports = [
        report for path, text in inputs for report in lint_text(path, text, rule_set)
    ]
    errors = sum(report.level == "error" for report in reports)
    counts = {"error": errors, "warn": len(reports) - errors}
    print_reports(reports, counts, as_json)
    return int(errors > 0 or (fail_on == "warn" and counts["warn"] > 0))
