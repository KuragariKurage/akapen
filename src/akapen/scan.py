"""Scan transcripts, run the judge, and tell new sessions about pending candidates."""

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from akapen.judge import run_judge
from akapen.paths import reports_dir
from akapen.preferences import (
    build_preferences,
    decision_order,
    decision_time,
    valid_example_text,
)
from akapen.reports import (
    STATE_FILE,
    atomic_write,
    candidate_entries,
    kept_candidates,
    kept_lists,
    latest_candidate_path,
    read_object,
    read_scan_state,
    run_candidates,
    write_json,
)
from akapen.rules import load_rules
from akapen.schedule import ScheduleError, is_due, load_schedule
from akapen.transcripts import parse_time, scan_transcripts

RUN_DIRECTORY_FORMAT = "%Y-%m-%dT%H%M%S"
SCHEDULE_ERROR_LOG = "schedule_error.log"


def new_run_directory(reports: Path, now: datetime) -> Path:
    name = now.strftime(RUN_DIRECTORY_FORMAT)
    suffix = 1
    while True:
        directory = reports / (name if suffix == 1 else f"{name}-{suffix}")
        try:
            directory.mkdir()
        except FileExistsError:
            suffix += 1
            continue
        return directory


def update_run_stats(reports: Path, now: datetime, *, use_local_zone: bool) -> None:
    from akapen.stats import DEFAULT_WEEKS, local_time, update_stats_locked

    try:
        stats_now = local_time(now) if use_local_zone else now
        update_stats_locked(reports, stats_now, DEFAULT_WEEKS, load_rules())
    except (OSError, ValueError) as error:
        print(f"run: stats: {error}", file=sys.stderr)


def scan_or_run(args: argparse.Namespace, reports: Path) -> int:
    from akapen.stats import local_time

    now = args.now or datetime.now().astimezone()
    try:
        state = (
            due_run_state(reports, args.now or local_time(now))
            if args.command == "run" and args.if_due
            else read_scan_state(reports)
        )
    except ScheduleError as error:
        log = reports / SCHEDULE_ERROR_LOG
        atomic_write(log, f"{error}\n")
        write_json(
            reports / "last_error.json", {"path": str(log), "at": now.isoformat()}
        )
        print(error, file=sys.stderr)
        return 1
    if state is None:
        return 0
    if args.command == "run":
        state = {**state, "last_attempt": now.isoformat()}
        write_json(reports / STATE_FILE, state)
    last_run = state.get("last_run")
    since = args.since or (
        parse_time(last_run) if last_run is not None else now - timedelta(days=7)
    )
    directory = new_run_directory(reports, now)
    data = scan_transcripts(since, now)
    if args.command == "scan":
        input_path = directory / "input.json"
        write_json(input_path, data)
        print(input_path)
        return 0
    return judge_scan(
        reports, directory, data, state, now, use_local_zone=args.now is None
    )


def due_run_state(reports: Path, now: datetime) -> dict[str, Any] | None:
    config = load_schedule()
    error_path = reports / "last_error.json"
    if read_notice_report(error_path).get("path") == str(reports / SCHEDULE_ERROR_LOG):
        error_path.unlink(missing_ok=True)
    if not config.enabled:
        return None
    state = read_scan_state(reports)
    if is_due(config, now, state.get("last_run"), state.get("last_attempt")):
        return state
    return None


def judge_scan(
    reports: Path,
    directory: Path,
    data: dict[str, Any],
    state: dict[str, Any],
    now: datetime,
    *,
    use_local_zone: bool,
) -> int:
    kept = list(kept_candidates(reports))
    judge_input = {
        **data,
        **kept_lists(kept),
        "preferences": build_preferences(
            load_rules().all,
            (item for _, entries in run_candidates(reports) for item in entries),
        ),
    }
    input_path = directory / "input.json"
    write_json(input_path, judge_input)
    update_run_stats(reports, now, use_local_zone=use_local_zone)
    last_error_path = reports / "last_error.json"
    candidates, error = run_judge(input_path, judge_input, reports)
    if candidates is None:
        log = directory / "error.log"
        atomic_write(log, error)
        write_json(last_error_path, {"path": str(log), "at": now.isoformat()})
        return 1

    path = directory / "candidates.json"
    write_json(
        path,
        {
            "period": data["period"],
            "created_at": now.isoformat(),
            "candidates": drop_declined(candidates, kept, data["flags"]),
        },
    )
    write_json(reports / "latest.json", {"path": str(path)})
    write_json(reports / STATE_FILE, {**state, "last_run": now.isoformat()})
    last_error_path.unlink(missing_ok=True)
    print(path)
    return 0


def drop_declined(
    candidates: list[dict[str, Any]],
    kept: list[dict[str, Any]],
    flags: list[dict[str, str]],
) -> list[dict[str, Any]]:
    latest = {item["id"]: item for item in sorted(kept, key=decision_order)}
    complaints = [(parse_time(flag["ts"]), flag["text"]) for flag in flags]
    published: list[dict[str, Any]] = []
    for item in candidates:
        decline = latest.get(item["id"])
        if decline is None:
            published.append(item)
            continue
        if item["kind"] != "flagged":
            continue
        decided_at = decision_time(decline)
        if any(
            (decided_at is None or when > decided_at) and item["word"] in text
            for when, text in complaints
        ):
            meaning = decline.get("meaning")
            published.append(
                {
                    **item,
                    "previous_decline": {
                        "decided_at": decline["decided_at"] if decided_at else None,
                        "meaning": meaning if valid_example_text(meaning) else None,
                    },
                }
            )
    return published


def read_notice_report(path: Path) -> dict[str, Any]:
    try:
        return read_object(path)
    except (OSError, RecursionError, TypeError, ValueError):
        return {}


def pending_candidates_notice(reports: Path) -> str:
    try:
        candidates = candidate_entries(read_object(latest_candidate_path(reports)))
    except (OSError, RecursionError, TypeError, ValueError):
        return ""
    count = sum(
        item.get("decision") is None and item.get("status", "open") == "open"
        for item in candidates
    )
    if not count:
        return ""
    return (
        f"未選別の言葉の候補が {count} 件あります。"
        "最初の返答でユーザーに一言知らせ、了承を得てから "
        "akapen review で選別ページを開いてください。"
    )


def last_error_notice(reports: Path) -> str:
    report = read_notice_report(reports / "last_error.json")
    path, at = report.get("path"), report.get("at")
    if (
        not isinstance(path, str)
        or not path.strip()
        or "\0" in path
        or not isinstance(at, str)
    ):
        return ""
    try:
        path.encode("utf-8")
        parse_time(at)
    except ValueError:
        return ""
    return (
        f"言葉の週次スキャンが失敗しました（{path}）。"
        "最初の返答でユーザーに一言知らせてください。"
        "ログインが切れているときは akapen-review スキルの"
        "references/scheduling.md にある「無人実行のログイン」の手順を案内してください。"
        "akapen run を手動で実行すると再試行できることも伝えてください。"
    )


def notice() -> int:
    try:
        reports = reports_dir()
    except (OSError, RuntimeError, ValueError):
        return 0
    context = "\n".join(
        filter(None, (pending_candidates_notice(reports), last_error_notice(reports)))
    )
    if context:
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "SessionStart",
                        "additionalContext": context,
                    },
                },
                ensure_ascii=False,
            )
        )
    return 0
