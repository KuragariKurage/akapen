"""Command-line interface for akapen."""

import argparse
import json
import sys
from datetime import UTC, datetime
from math import isfinite
from pathlib import Path

from akapen.paths import reports_dir, rules_path
from akapen.transcripts import AGENT_SOURCES, parse_time

HOOK_MODES = ("prompt", "pre-tool", "post-edit", "stop")
DEFAULT_IDLE_TIMEOUT = 1800


def positive_seconds(value: str) -> float:
    seconds = float(value)
    if not isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("Expected a finite positive number of seconds")
    return seconds


def positive_integer(value: str) -> int:
    try:
        number = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Expected a positive integer") from error
    if number < 1:
        raise argparse.ArgumentTypeError("Expected a positive integer")
    return number


def add_hook_parser(commands: argparse._SubParsersAction) -> None:
    hook = commands.add_parser("hook", help="run as a Claude Code or Codex hook")
    # Unknown modes print nothing instead of failing, so a misconfigured hook never blocks.
    hook.add_argument("mode", metavar="{" + ",".join(HOOK_MODES) + "}")
    hook.add_argument(
        "--doc", default=None, help="rule document named in reminders and reasons"
    )


def add_render_parser(commands: argparse._SubParsersAction) -> None:
    render = commands.add_parser("render", help="render the Markdown rule tables")
    render.add_argument("--rules", type=Path, default=None)
    render.add_argument("--output", type=Path, required=True)
    render.add_argument(
        "--check", action="store_true", help="fail if the Markdown is out of date"
    )


def add_lint_parser(commands: argparse._SubParsersAction) -> None:
    lint = commands.add_parser("lint", help="check files or standard input")
    lint.add_argument("--rules", type=Path, default=None)
    lint.add_argument("--json", action="store_true")
    lint.add_argument("--fail-on", choices=("error", "warn"), default="error")
    lint.add_argument("paths", nargs="*", metavar="PATH")


def add_setup_parsers(commands: argparse._SubParsersAction) -> None:
    init = commands.add_parser("init", help="copy the rules template")
    init.add_argument("--force", action="store_true", help="overwrite an existing file")
    check = commands.add_parser("check", help="run every rule's hits and misses")
    check.add_argument("--rules", type=Path, default=None)
    install = commands.add_parser("install", help="write the rule document and hooks")
    install.add_argument("--agent", choices=("claude", "codex"), required=True)
    install.add_argument("--dry-run", action="store_true")
    install.add_argument(
        "--force", action="store_true", help="skip rule document ownership checks"
    )
    install.add_argument("--settings", type=Path, default=None)
    install.add_argument("--doc", type=Path, default=None)


def add_weekly_parsers(commands: argparse._SubParsersAction) -> None:
    for command in ("scan", "run"):
        options = commands.add_parser(command)
        options.add_argument("--since", type=parse_time)
        options.add_argument("--now", type=parse_time, help=argparse.SUPPRESS)
        if command == "run":
            options.add_argument("--if-due", action="store_true")
    evaluate = commands.add_parser("eval-judge")
    evaluate.add_argument("--prompt", required=True, type=Path, metavar="FILE")
    evaluate.add_argument("--label", metavar="NAME")
    evaluate.add_argument("--run", action="append", type=Path, metavar="DIR")
    evaluate.add_argument("--repeats", type=positive_integer, default=1, metavar="N")
    evaluate.add_argument("--now", type=parse_time, help=argparse.SUPPRESS)
    stats = commands.add_parser("stats", help="report weekly rule matches")
    stats.add_argument("--weeks", type=positive_integer, metavar="N")
    stats.add_argument("--agent", choices=AGENT_SOURCES)
    stats.add_argument("--json", action="store_true")
    stats.add_argument("--now", type=parse_time, help=argparse.SUPPRESS)
    commands.add_parser("notice")
    local_review = commands.add_parser(
        "review", help="choose required rules, advisory rules or skip"
    )
    local_review.add_argument("--path", type=Path)
    local_review.add_argument("--no-open", action="store_true")
    local_review.add_argument(
        "--idle-timeout", type=positive_seconds, default=DEFAULT_IDLE_TIMEOUT
    )
    commands.add_parser(
        "decisions", help="export pending required and advisory rules with their levels"
    ).add_argument("--path", type=Path)
    apply = commands.add_parser("mark-applied")
    apply.add_argument("--path", type=Path)
    apply.add_argument("ids", nargs="+")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="akapen", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    add_hook_parser(commands)
    add_render_parser(commands)
    add_setup_parsers(commands)
    add_lint_parser(commands)
    add_weekly_parsers(commands)
    add_schedule_parser(commands)
    return parser


def add_schedule_parser(commands: argparse._SubParsersAction) -> None:
    schedule = commands.add_parser("schedule", help="manage scheduled scans")
    schedule.add_argument("--platform", default=sys.platform, help=argparse.SUPPRESS)
    actions = schedule.add_subparsers(dest="schedule_action", required=True)
    for action in ("install", "uninstall", "status"):
        options = actions.add_parser(action)
        options.add_argument(
            "--platform", default=argparse.SUPPRESS, help=argparse.SUPPRESS
        )
        if action == "status":
            options.add_argument("--now", type=parse_time, help=argparse.SUPPRESS)
        else:
            options.add_argument("--dry-run", action="store_true")


def review_command(args: argparse.Namespace, reports: Path) -> int:
    from akapen.reports import decisions, latest_candidate_path, mark_applied
    from akapen.review import review

    path = (args.path or latest_candidate_path(reports)).expanduser().resolve()
    if args.command == "decisions":
        print(json.dumps(decisions(path), ensure_ascii=False))
        return 0
    report_dir = reports.resolve()
    lock_dir = report_dir if path.is_relative_to(report_dir) else path.parent
    if args.command == "mark-applied":
        mark_applied(path, lock_dir, args.ids)
        return 0
    return review(path, lock_dir, args.idle_timeout, args.no_open, report_dir)


def weekly_command(args: argparse.Namespace) -> int:
    from akapen.reports import report_lock
    from akapen.scan import scan_or_run

    try:
        reports = reports_dir()
        if args.command not in ("scan", "run"):
            return review_command(args, reports)
        reports.mkdir(parents=True, exist_ok=True)
        with report_lock(reports):
            return scan_or_run(args, reports)
    except (ImportError, OSError, RecursionError, TypeError, ValueError) as error:
        print(f"{args.command}: {error}", file=sys.stderr)
        return 1


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    # Imports stay inside each branch so the hook starts without loading the server.
    if args.command == "hook":
        from akapen.hook import run

        return run(args.mode, sys.stdin, args.doc)
    if args.command == "init":
        from akapen.initialize import init_rules

        return init_rules(rules_path(), args.force)
    if args.command == "check":
        from akapen.check import check_rules

        return check_rules(args.rules or rules_path())
    if args.command == "lint":
        from akapen.lint import lint

        return lint(args.paths, args.rules or rules_path(), args.json, args.fail_on)
    if args.command == "install":
        from akapen.install import install

        return install(
            args.agent, rules_path(), args.doc, args.settings, args.dry_run, args.force
        )
    if args.command == "render":
        from akapen.render import render_file

        return render_file(args.rules or rules_path(), args.output, args.check)
    if args.command == "notice":
        from akapen.scan import notice

        return notice()
    if args.command == "schedule":
        if args.platform not in ("darwin", "linux"):
            print(f"この OS には対応していません（{args.platform}）。", file=sys.stderr)
            return 1
        from akapen.schedule_jobs import schedule_command

        return schedule_command(args)
    if args.command == "eval-judge":
        from akapen.evaluate import evaluate_command

        now = args.now or datetime.now().astimezone()
        return evaluate_command(args.prompt, args.label, args.run, args.repeats, now)
    if args.command == "stats":
        from akapen.stats import DEFAULT_WEEKS, local_time, stats_command

        now = args.now or local_time(datetime.now(UTC))
        weeks = args.weeks or DEFAULT_WEEKS
        return stats_command(
            reports_dir(), rules_path(), now, weeks, args.json, agent=args.agent
        )
    return weekly_command(args)
