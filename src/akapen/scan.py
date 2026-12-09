"""Scan transcripts, run the judge, and tell new sessions about pending candidates."""

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from akapen.judge import run_judge
from akapen.paths import reports_dir
from akapen.preferences import build_preferences
from akapen.reports import (
    atomic_write,
    candidate_entries,
    kept_candidates,
    kept_lists,
    latest_candidate_path,
    read_object,
    run_candidates,
    write_json,
)
from akapen.rules import load_rules
from akapen.transcripts import parse_time, scan_transcripts

RUN_DIRECTORY_FORMAT = "%Y-%m-%dT%H%M%S"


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
    now = args.now or datetime.now().astimezone()
    state_path = reports / "state.json"
    state = read_object(state_path) if state_path.exists() else {}
    last_run = state.get("last_run")
    since = args.since or (
        parse_time(last_run) if last_run is not None else now - timedelta(days=7)
    )
    directory = new_run_directory(reports, now)
    data = scan_transcripts(since, now)
    input_path = directory / "input.json"
    if args.command == "scan":
        write_json(input_path, data)
        print(input_path)
        return 0
    kept = list(kept_candidates(reports))
    data = {
        **data,
        **kept_lists(kept),
        "preferences": build_preferences(
            load_rules().all,
            (item for _, entries in run_candidates(reports) for item in entries),
        ),
    }
    write_json(input_path, data)
    update_run_stats(reports, now, use_local_zone=args.now is None)
    last_error_path = reports / "last_error.json"
    candidates, error = run_judge(input_path, data, reports)
    if candidates is None:
        log = directory / "error.log"
        atomic_write(log, error)
        write_json(last_error_path, {"path": str(log), "at": now.isoformat()})
        return 1

    kept_ids = {item["id"] for item in kept}
    path = directory / "candidates.json"
    write_json(
        path,
        {
            "period": data["period"],
            "created_at": now.isoformat(),
            "candidates": [item for item in candidates if item["id"] not in kept_ids],
        },
    )
    write_json(reports / "latest.json", {"path": str(path)})
    write_json(state_path, {**state, "last_run": now.isoformat()})
    last_error_path.unlink(missing_ok=True)
    print(path)
    return 0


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
