"""Replay saved judge inputs and score the results against past decisions."""

import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from akapen.judge import run_judge
from akapen.paths import evaluations_dir, reports_dir
from akapen.preferences import build_preferences, valid_example_text
from akapen.reports import (
    kept_lists,
    read_object,
    run_candidates,
    run_order,
    write_json,
)
from akapen.rules import RuleSet, label_words, load_rules
from akapen.scan import new_run_directory

type Candidate = dict[str, Any]
type History = list[tuple[str, list[Candidate]]]
type Decisions = dict[tuple[str, str], str]
type Call = dict[str, Any]
type Summary = dict[str, dict[str, dict[str, int | float | None]]]


def replay_input(
    run_dir: Path, history: list[dict[str, Any]], rule_set: RuleSet
) -> dict[str, Any]:
    path = run_dir / "input.json"
    snapshot = read_object(path)
    for key in ("banned", "banned_usages", "sample"):
        values = snapshot.get(key)
        if not isinstance(values, list) or not all(
            isinstance(value, str) for value in values
        ):
            raise TypeError(f"{path}: expected an array of strings for {key}")
    banned = set(snapshot["banned"])
    banned_usages = set(snapshot["banned_usages"])
    rules = [
        rule for rule in rule_set.words if banned.intersection(label_words(rule.label))
    ] + [rule for rule in rule_set.usages if rule.label in banned_usages]
    kept = (
        item
        for item in history
        if item.get("decision") == "keep" and valid_example_text(item.get("word"))
    )
    return {
        **snapshot,
        **kept_lists(kept),
        "preferences": build_preferences(rules, history),
    }


def decision_key(kind: object, word: str) -> tuple[str, str]:
    if kind == "usage":
        return "usage", word
    return "word", word.strip().removeprefix("〜").strip()


def latest_decisions(history: History) -> Decisions:
    return {
        decision_key(item.get("kind"), word): decision
        for _, entries in history
        for item in entries
        if isinstance(word := item.get("word"), str)
        and (decision := item.get("decision")) in ("ban", "warn", "keep")
    }


def label_candidate(
    item: dict[str, Any],
    decided: dict[tuple[str, str], str],
    rule_set: RuleSet,
    snapshot: dict[str, Any],
) -> str:
    category, word = decision_key(item["kind"], item["word"])
    decision = decided.get((category, word))
    if decision in ("ban", "warn"):
        return "adopted"
    if decision == "keep":
        return "declined"
    if category == "usage":
        matches_rule = word not in snapshot["banned_usages"] and any(
            word == rule.label for rule in rule_set.usages
        )
    else:
        matches_rule = word not in snapshot["banned"] and any(
            word in label_words(rule.label) for rule in rule_set.words
        )
    return "adopted" if matches_rule else "unlabeled"


def default_runs(reports: Path) -> list[Path]:
    return [
        path.parent
        for path in reports.glob("*/input.json")
        if path.is_file() and path.with_name("candidates.json").is_file()
    ]


def replay_run(
    run_dir: Path,
    earlier: list[Candidate],
    rule_set: RuleSet,
    decided: Decisions,
    output: Path,
    reports: Path,
    prompt: str,
    repeats: int,
) -> list[Call]:
    name = run_dir.name
    input_path = output / name / "input.json"
    try:
        data = replay_input(run_dir, earlier, rule_set)
        input_path.parent.mkdir()
        write_json(input_path, data)
    except (OSError, RecursionError, TypeError, ValueError) as error:
        return [
            {"run": name, "repeat": repeat, "error": str(error), "candidates": []}
            for repeat in range(1, repeats + 1)
        ]

    calls: list[Call] = []
    for repeat in range(1, repeats + 1):
        candidates, error = run_judge(
            input_path, data, reports, prompt, strict_lane=False
        )
        calls.append(
            {
                "run": name,
                "repeat": repeat,
                "error": error if candidates is None else None,
                "candidates": [
                    {
                        **item,
                        "label": None
                        if item["kind"] == "flagged"
                        else label_candidate(item, decided, rule_set, data),
                    }
                    for item in candidates or []
                ],
            }
        )
    return calls


def summarize(calls: list[Call]) -> tuple[Summary, list[dict[str, Any]]]:
    grouped: dict[str, dict[str, Counter[str]]] = {}
    unlabeled: list[dict[str, Any]] = []
    for call in calls:
        for item in call["candidates"]:
            if item["kind"] == "flagged":
                continue
            counts = grouped.setdefault(item["lane"], {}).setdefault(
                item["kind"], Counter()
            )
            counts[item["label"]] += 1
            if item["label"] == "unlabeled":
                unlabeled.append(
                    {
                        "run": call["run"],
                        "repeat": call["repeat"],
                        **{
                            key: item[key]
                            for key in ("lane", "kind", "word", "meaning")
                        },
                        "example": next(iter(item["examples"]), None),
                    }
                )
    summary: Summary = {}
    for lane, kinds in grouped.items():
        summary[lane] = {}
        for kind, counts in kinds.items():
            labeled = counts["adopted"] + counts["declined"]
            summary[lane][kind] = {
                "candidates": counts.total(),
                "adopted": counts["adopted"],
                "declined": counts["declined"],
                "unlabeled": counts["unlabeled"],
                "adoption_rate": counts["adopted"] / labeled if labeled else None,
            }
    return summary, unlabeled


def print_results(label: str, path: Path, calls: list[Call], summary: Summary) -> int:
    successes = 0
    for call in calls:
        if call["error"] is None:
            successes += 1
        else:
            reason = call["error"].splitlines()[0]
            print(
                f"eval-judge: {call['run']} repeat {call['repeat']}: {reason}",
                file=sys.stderr,
            )
    if not calls:
        print("eval-judge: no saved runs to replay", file=sys.stderr)
    print(f"{label} — {successes}/{len(calls)} judge calls succeeded")
    for lane, kinds in summary.items():
        for kind, counts in kinds.items():
            rate = counts["adoption_rate"]
            adoption = f"{rate:.1%}" if rate is not None else "n/a"
            print(
                f"{lane}/{kind}: {counts['candidates']} candidates, "
                f"{counts['adopted']} adopted, {counts['declined']} declined, "
                f"{counts['unlabeled']} unlabeled, {adoption} adoption among labeled"
            )
    print(path)
    return 0 if successes else 1


def replay_runs(
    selected: list[Path],
    rule_set: RuleSet,
    output: Path,
    reports: Path,
    prompt: str,
    repeats: int,
) -> list[Call]:
    history = list(run_candidates(reports))
    decided = latest_decisions(history)
    calls: list[Call] = []
    for run_dir in sorted(selected, key=lambda path: run_order(path.name)):
        boundary = run_order(run_dir.name)
        earlier = [
            item
            for name, entries in history
            if run_order(name) < boundary
            for item in entries
        ]
        calls.extend(
            replay_run(
                run_dir, earlier, rule_set, decided, output, reports, prompt, repeats
            )
        )
    return calls


def evaluate_command(
    prompt: Path,
    label: str | None,
    runs: list[Path] | None,
    repeats: int,
    now: datetime,
) -> int:
    try:
        prompt = prompt.expanduser().absolute()
        prompt_text = prompt.read_text(encoding="utf-8")
        rule_set = load_rules()
        reports = reports_dir()
        selected = (
            default_runs(reports)
            if runs is None
            else list(dict.fromkeys(path.expanduser().resolve() for path in runs))
        )
        root = evaluations_dir()
        if root.resolve().is_relative_to(reports.resolve()):
            raise ValueError("Evaluation output must be outside the reports directory")
        root.mkdir(parents=True, exist_ok=True)
        output = new_run_directory(root, now)
        calls = replay_runs(selected, rule_set, output, reports, prompt_text, repeats)
        summary, unlabeled = summarize(calls)
        path = output / "report.json"
        name = prompt.name if label is None else label
        write_json(
            path,
            {
                "label": name,
                "prompt": str(prompt),
                "created_at": now.isoformat(),
                "calls": calls,
                "summary": summary,
                "unlabeled": unlabeled,
            },
        )
    except (OSError, RecursionError, TypeError, ValueError) as error:
        print(f"eval-judge: {error}", file=sys.stderr)
        return 1
    return print_results(name, path, calls, summary)
