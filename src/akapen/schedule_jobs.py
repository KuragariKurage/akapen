"""Manage the platform jobs that start scheduled scans."""

import argparse
import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from glob import escape
from pathlib import Path
from time import sleep

from akapen.paths import (
    CLAUDE_BIN_ENV,
    akapen_log_path,
    claude_bin,
    config_dir,
    launch_agents_dir,
    launchctl_bin,
    reports_dir,
    systemctl_bin,
    systemd_user_dir,
)
from akapen.reports import atomic_write, read_scan_state
from akapen.schedule import ScheduleError, load_schedule

LABEL = "com.github.kuragarikurage.akapen"
SERVICE = "akapen.service"
TIMER = "akapen.timer"
START_INTERVAL_SECONDS = 900
BOOTSTRAP_ATTEMPTS = 5
BOOTSTRAP_RETRY_DELAY_SECONDS = 0.2
JOB_ARGS = ("run", "--if-due")
SYSTEM_PATH = "/usr/bin:/bin"
SYSTEMCTL_MISSING = "systemctl が見つかりません。"
NO_JOB = "akapen の定期実行ジョブは登録されていません。"
SYSTEMD_WORD = re.compile(r"[a-zA-Z0-9_./:=+-]+")


class JobError(Exception):
    """The schedule job could not be managed."""


def akapen_executable() -> str:
    invoked = Path(sys.argv[0]).absolute()
    if invoked.name == "akapen" and invoked.is_file():
        return str(invoked)
    found = shutil.which("akapen")
    if found is None:
        raise JobError("akapen の実行ファイルが見つかりません。")
    return str(Path(found).absolute())


def job_environment() -> dict[str, str]:
    claude = claude_bin()
    if os.environ.get(CLAUDE_BIN_ENV) or claude.exists():
        return {CLAUDE_BIN_ENV: str(claude), "PATH": f"{claude.parent}:{SYSTEM_PATH}"}
    print("claude が見つかりません。", file=sys.stderr)
    return {"PATH": SYSTEM_PATH}


def manager_command(
    command: list[str], *, dry_run: bool = False, ignore_failure: bool = False
) -> bool:
    if dry_run:
        print(shlex.join(command))
        return True
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError:
        if ignore_failure:
            return False
        raise
    if result.returncode and not ignore_failure:
        reason = result.stderr.rstrip() or f"終了コード {result.returncode}"
        raise JobError(f"{shlex.join(command)} の実行に失敗しました。\n{reason}")
    return result.returncode == 0


def write_job_file(path: Path, content: str, *, dry_run: bool) -> None:
    if dry_run:
        print(f"書き込み {path}")
        print(content, end="")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, content)


def remove_job_file(path: Path, *, dry_run: bool) -> None:
    if dry_run:
        print(f"削除 {path}")
    else:
        path.unlink(missing_ok=True)


def bootstrap_launchd(command: list[str], *, retry: bool, dry_run: bool) -> None:
    attempts = BOOTSTRAP_ATTEMPTS if retry else 1
    for attempt in range(1, attempts + 1):
        try:
            manager_command(command, dry_run=dry_run)
        except JobError:
            if attempt == attempts:
                raise
            sleep(BOOTSTRAP_RETRY_DELAY_SECONDS)
        else:
            return


def launchd_job(action: str, *, dry_run: bool) -> None:
    plist = launch_agents_dir() / f"{LABEL}.plist"
    if action == "uninstall" and not plist.exists():
        print(NO_JOB)
        return
    domain = f"gui/{os.getuid()}"
    launchctl = launchctl_bin()
    bootout = [launchctl, "bootout", f"{domain}/{LABEL}"]
    if action == "uninstall":
        manager_command(bootout, dry_run=dry_run, ignore_failure=True)
        remove_job_file(plist, dry_run=dry_run)
        return

    log = akapen_log_path()
    content = plistlib.dumps(
        {
            "Label": LABEL,
            "ProgramArguments": [akapen_executable(), *JOB_ARGS],
            "StartInterval": START_INTERVAL_SECONDS,
            "RunAtLoad": True,
            "StandardOutPath": str(log),
            "StandardErrorPath": str(log),
            "EnvironmentVariables": job_environment(),
        }
    ).decode("utf-8")
    unloaded = manager_command(bootout, dry_run=dry_run, ignore_failure=True)
    if not dry_run:
        log.parent.mkdir(parents=True, exist_ok=True)
    write_job_file(plist, content, dry_run=dry_run)
    bootstrap_launchd(
        [launchctl, "bootstrap", domain, str(plist)], retry=unloaded, dry_run=dry_run
    )


def systemd_word(value: str, *, path_pattern: bool = False) -> str:
    if SYSTEMD_WORD.fullmatch(value):
        return value
    escaped = value.replace("%", "%%")
    if not path_pattern:
        return json.dumps(escaped, ensure_ascii=False)
    if "\n" in value or "\r" in value:
        raise JobError("設定ディレクトリのパスに改行は使えません。")
    # EnvironmentFile treats quotes as literal filename characters.
    return escape(escaped.replace("\\", "\\\\"))


def systemd_install(systemctl: str | None, *, dry_run: bool) -> None:
    executable = akapen_executable()
    if systemctl is None:
        cron_job = shlex.join([executable, *JOB_ARGS]).replace("%", r"\%")
        raise JobError(
            f"{SYSTEMCTL_MISSING} crontab にこの行を追加してください。\n*/15 * * * * {cron_job}"
        )

    escaped = systemd_word(executable)
    if "$" in executable:
        escaped = ":" + escaped
    environment = "\n".join(
        f"Environment={systemd_word(f'{name}={value}')}"
        for name, value in job_environment().items()
    )
    env_file = systemd_word(str(config_dir() / "schedule.env"), path_pattern=True)
    service = (
        f"[Service]\nType=oneshot\nExecStart={escaped} {' '.join(JOB_ARGS)}\n"
        f"{environment}\nEnvironmentFile=-{env_file}\n"
    )
    timer = f"[Timer]\nOnCalendar=*:0/15\nUnit={SERVICE}\n\n[Install]\nWantedBy=timers.target\n"
    folder = systemd_user_dir()
    write_job_file(folder / SERVICE, service, dry_run=dry_run)
    write_job_file(folder / TIMER, timer, dry_run=dry_run)
    manager_command([systemctl, "--user", "daemon-reload"], dry_run=dry_run)
    manager_command([systemctl, "--user", "enable", "--now", TIMER], dry_run=dry_run)


def systemd_uninstall(systemctl: str | None, *, dry_run: bool) -> None:
    folder = systemd_user_dir()
    service, timer = folder / SERVICE, folder / TIMER
    if systemctl is None and not service.exists() and not timer.exists():
        print(NO_JOB)
        return
    if systemctl is None and dry_run:
        systemctl = "systemctl"
    if systemctl is not None:
        manager_command(
            [systemctl, "--user", "disable", "--now", TIMER],
            dry_run=dry_run,
            ignore_failure=True,
        )
    remove_job_file(service, dry_run=dry_run)
    remove_job_file(timer, dry_run=dry_run)
    if systemctl is None:
        raise JobError(f"{SYSTEMCTL_MISSING} ファイルは削除しました。")
    manager_command([systemctl, "--user", "daemon-reload"], dry_run=dry_run)


def job_registered(platform: str) -> bool:
    if platform == "darwin":
        command = [launchctl_bin(), "print", f"gui/{os.getuid()}/{LABEL}"]
    elif (systemctl := systemctl_bin()) is not None:
        command = [systemctl, "--user", "is-active", TIMER]
    else:
        return False
    return manager_command(command, ignore_failure=True)


def print_status(platform: str, now: datetime | None) -> None:
    from akapen.stats import local_time

    config = load_schedule()
    state = read_scan_state(reports_dir())
    following = "なし（無効）"
    if config.enabled:
        next_time = config.cron.next_after(now or local_time(datetime.now(UTC)))
        following = next_time.strftime("%Y-%m-%d %H:%M %:z")
    enabled = "はい" if config.enabled else "いいえ"
    job = "登録済み" if job_registered(platform) else "未登録"
    print(f"有効: {enabled}")
    print(f"cron: {config.cron.expression}")
    print(f"次の予定: {following}")
    print(f"前回の実行: {state.get('last_run') or 'なし'}")
    print(f"前回の試行: {state.get('last_attempt') or 'なし'}")
    print(f"ジョブ: {job}")


def schedule_command(args: argparse.Namespace) -> int:
    try:
        if args.schedule_action == "status":
            print_status(args.platform, args.now)
        elif args.platform == "darwin":
            launchd_job(args.schedule_action, dry_run=args.dry_run)
        elif args.schedule_action == "install":
            systemd_install(systemctl_bin(), dry_run=args.dry_run)
        else:
            systemd_uninstall(systemctl_bin(), dry_run=args.dry_run)
    except (JobError, ScheduleError) as error:
        print(error, file=sys.stderr)
        return 1
    except (OSError, TypeError, ValueError) as error:
        print(f"定期実行の処理に失敗しました。\n{error}", file=sys.stderr)
        return 1
    return 0
