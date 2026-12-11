import os
import plistlib
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from support import NOW, invoke, isolated_env, reports_of, write_json

LABEL = "com.github.kuragarikurage.akapen"
GUI = f"gui/{os.getuid()}"


def executable(path: Path, body: str = "exit 0\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}", encoding="utf-8")
    path.chmod(0o700)
    return path


def manager(env: dict[str, str], name: str, script: str = "exit 0\n") -> Path:
    log = Path(env["HOME"]) / f"{name}.log"
    path = executable(
        Path(env["PATH"]) / name,
        f"printf '%s\\n' \"$*\" >> {shlex.quote(str(log))}\n{script}",
    )
    return path


def commands(env: dict[str, str], name: str) -> list[str]:
    log = Path(env["HOME"]) / f"{name}.log"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def plist_path(env: dict[str, str]) -> Path:
    return Path(env["HOME"]) / "Library/LaunchAgents" / f"{LABEL}.plist"


def units(env: dict[str, str]) -> tuple[Path, Path]:
    folder = Path(env["XDG_CONFIG_HOME"]) / "systemd/user"
    return folder / "akapen.service", folder / "akapen.timer"


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    path = tmp_path / "bin"
    executable(path / "akapen")
    result = {
        **isolated_env(tmp_path),
        "PATH": str(path),
        "AKAPEN_CONFIG_DIR": str(tmp_path / "akapen-config"),
        "XDG_CONFIG_HOME": str(tmp_path / "xdg"),
    }
    return {
        **result,
        "AKAPEN_LAUNCHCTL_BIN": str(manager(result, "launchctl")),
        "AKAPEN_SYSTEMCTL_BIN": str(manager(result, "systemctl")),
    }


def write_config(env: dict[str, str], data: str) -> None:
    folder = Path(env["AKAPEN_CONFIG_DIR"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "config.toml").write_text(data, encoding="utf-8")


def test_macos_install_writes_plist_and_bootstraps_the_job(
    env: dict[str, str],
) -> None:
    # Arrange
    plist = plist_path(env)
    exe = Path(env["PATH"]) / "akapen"
    log = Path(env["HOME"]) / "Library/Logs/akapen.log"
    claude = executable(Path(env["PATH"]) / "claude")

    # Act
    result = invoke(env, "schedule", "install", "--platform", "darwin")

    # Assert
    assert result.returncode == 0, result.stderr
    assert plistlib.loads(plist.read_bytes()) == {
        "Label": LABEL,
        "ProgramArguments": [str(exe), "run", "--if-due"],
        "StartInterval": 900,
        "RunAtLoad": True,
        "StandardOutPath": str(log),
        "StandardErrorPath": str(log),
        "EnvironmentVariables": {
            "AKAPEN_CLAUDE_BIN": str(claude),
            "PATH": f"{claude.parent}:/usr/bin:/bin",
        },
    }
    assert commands(env, "launchctl") == [
        f"bootout {GUI}/{LABEL}",
        f"bootstrap {GUI} {plist}",
    ]


def test_macos_reinstall_replaces_existing_plist_even_when_bootout_fails(
    env: dict[str, str],
) -> None:
    # Arrange
    plist = plist_path(env)
    plist.parent.mkdir(parents=True)
    plist.write_bytes(plistlib.dumps({"Label": "old"}))
    manager(env, "launchctl", '[ "$1" != bootout ]\n')

    # Act
    result = invoke(env, "schedule", "install", "--platform", "darwin")

    # Assert
    assert result.returncode == 0, result.stderr
    assert plistlib.loads(plist.read_bytes())["Label"] == LABEL
    assert commands(env, "launchctl") == [
        f"bootout {GUI}/{LABEL}",
        f"bootstrap {GUI} {plist}",
    ]


def test_macos_install_dry_run_prints_plist_and_commands_without_side_effects(
    env: dict[str, str],
) -> None:
    # Arrange
    plist = plist_path(env)

    # Act
    result = invoke(env, "schedule", "install", "--platform", "darwin", "--dry-run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert str(plist) in result.stdout
    assert "<key>ProgramArguments</key>" in result.stdout
    assert f"bootout {GUI}/{LABEL}" in result.stdout
    assert f"bootstrap {GUI} {plist}" in result.stdout
    assert not plist.parent.exists()
    assert not (Path(env["HOME"]) / "Library/Logs").exists()
    assert commands(env, "launchctl") == []


@pytest.mark.parametrize("installed", [True, False])
def test_macos_uninstall_removes_installed_plist_or_reports_no_job(
    env: dict[str, str], installed: bool
) -> None:
    # Arrange
    plist = plist_path(env)
    if installed:
        plist.parent.mkdir(parents=True)
        plist.touch()
    manager(env, "launchctl", "exit 5\n")

    # Act
    result = invoke(env, "schedule", "uninstall", "--platform", "darwin")

    # Assert
    assert result.returncode == 0, result.stderr
    assert not plist.exists()
    if installed:
        assert commands(env, "launchctl") == [f"bootout {GUI}/{LABEL}"]
    else:
        assert commands(env, "launchctl") == []
        assert "登録されていません" in result.stdout


def test_linux_install_writes_units_and_enables_timer(env: dict[str, str]) -> None:
    # Arrange
    service, timer = units(env)
    exe = Path(env["PATH"]) / "akapen"
    claude = executable(Path(env["PATH"]) / "claude")
    linux_env = {
        key: value for key, value in env.items() if key != "AKAPEN_SYSTEMCTL_BIN"
    }

    # Act
    result = invoke(linux_env, "schedule", "install", "--platform", "linux")

    # Assert
    assert result.returncode == 0, result.stderr
    assert service.read_text(encoding="utf-8").splitlines() == [
        "[Service]",
        "Type=oneshot",
        f"ExecStart={exe} run --if-due",
        f"Environment=AKAPEN_CLAUDE_BIN={claude}",
        f"Environment=PATH={claude.parent}:/usr/bin:/bin",
        f"EnvironmentFile=-{Path(env['AKAPEN_CONFIG_DIR']) / 'schedule.env'}",
    ]
    assert timer.read_text(encoding="utf-8").splitlines() == [
        "[Timer]",
        "OnCalendar=*:0/15",
        "Unit=akapen.service",
        "",
        "[Install]",
        "WantedBy=timers.target",
    ]
    assert commands(env, "systemctl") == [
        "--user daemon-reload",
        "--user enable --now akapen.timer",
    ]


@pytest.mark.parametrize("installed", [True, False])
def test_linux_uninstall_disables_timer_and_removes_any_units_even_if_disable_fails(
    env: dict[str, str], installed: bool
) -> None:
    # Arrange
    service, timer = units(env)
    if installed:
        service.parent.mkdir(parents=True)
        service.touch()
        timer.touch()
    manager(env, "systemctl", '[ "$2" != disable ]\n')

    # Act
    result = invoke(env, "schedule", "uninstall", "--platform", "linux")

    # Assert
    assert result.returncode == 0, result.stderr
    assert not service.exists() and not timer.exists()
    assert commands(env, "systemctl") == [
        "--user disable --now akapen.timer",
        "--user daemon-reload",
    ]


def test_linux_without_systemctl_prints_crontab_line_and_writes_no_units(
    env: dict[str, str],
) -> None:
    # Arrange
    binary = Path(env["AKAPEN_SYSTEMCTL_BIN"])
    binary.unlink()
    linux_env = {
        key: value for key, value in env.items() if key != "AKAPEN_SYSTEMCTL_BIN"
    }

    # Act
    result = invoke(linux_env, "schedule", "install", "--platform", "linux")

    # Assert
    assert result.returncode == 1
    assert "systemctl" in result.stderr and "見つかりません" in result.stderr
    assert f"*/15 * * * * {Path(env['PATH']) / 'akapen'} run --if-due" in result.stderr
    assert not any(path.exists() for path in units(env))


def test_install_fails_without_writing_when_akapen_cannot_be_found(
    env: dict[str, str],
) -> None:
    # Arrange
    (Path(env["PATH"]) / "akapen").unlink()

    # Act
    result = invoke(env, "schedule", "install", "--platform", "darwin")

    # Assert
    assert result.returncode == 1
    assert "akapen" in result.stderr and "見つかりません" in result.stderr
    assert not plist_path(env).exists()
    assert commands(env, "launchctl") == []


@pytest.mark.parametrize("source", ["override", "path", "home", "missing"])
def test_job_uses_the_available_claude_path_or_warns_when_claude_is_missing(
    env: dict[str, str], source: str
) -> None:
    # Arrange
    claude = {
        "override": Path(env["HOME"]) / "custom/claude",
        "path": Path(env["PATH"]) / "claude",
        "home": Path(env["HOME"]) / ".local/bin/claude",
    }.get(source)
    if claude is not None:
        executable(claude)
    if source == "override":
        executable(Path(env["PATH"]) / "claude")
        env = {**env, "AKAPEN_CLAUDE_BIN": str(claude)}

    # Act
    result = invoke(env, "schedule", "install", "--platform", "darwin")

    # Assert
    assert result.returncode == 0, result.stderr
    job_env = plistlib.loads(plist_path(env).read_bytes())["EnvironmentVariables"]
    if claude is None:
        assert job_env == {"PATH": "/usr/bin:/bin"}
        assert "claude" in result.stderr and "見つかりません" in result.stderr
    else:
        assert job_env == {
            "AKAPEN_CLAUDE_BIN": str(claude),
            "PATH": f"{claude.parent}:/usr/bin:/bin",
        }
        assert result.stderr == ""


def test_macos_bootstrap_failure_returns_the_launchctl_error(
    env: dict[str, str],
) -> None:
    # Arrange
    manager(
        env,
        "launchctl",
        '[ "$1" != bootout ] || exit 5\nprintf "bootstrap refused\\n" >&2\nexit 5\n',
    )

    # Act
    result = invoke(env, "schedule", "install", "--platform", "darwin")

    # Assert
    assert result.returncode == 1
    assert "bootstrap refused" in result.stderr
    assert commands(env, "launchctl") == [
        f"bootout {GUI}/{LABEL}",
        f"bootstrap {GUI} {plist_path(env)}",
    ]


@pytest.mark.parametrize(
    ("failed_attempts", "expected_attempts", "expected_exit"),
    [(1, 2, 0), (5, 5, 1)],
)
def test_macos_retries_bootstrap_after_successful_bootout(
    env: dict[str, str],
    tmp_path: Path,
    failed_attempts: int,
    expected_attempts: int,
    expected_exit: int,
) -> None:
    # Arrange
    counter = shlex.quote(str(tmp_path / "attempt-count"))
    executable(Path(env["PATH"]) / "claude")
    manager(
        env,
        "launchctl",
        '[ "$1" != bootout ] || exit 0\n'
        "attempt=0\n"
        f"if [ -f {counter} ]; then read -r attempt < {counter}; fi\n"
        "attempt=$((attempt+1))\n"
        f'printf "%s\\n" "$attempt" > {counter}\n'
        f'if [ "$attempt" -le {failed_attempts} ]; then\n'
        '  printf "Bootstrap failed: 5: Input/output error (attempt %s)\\n" "$attempt" >&2\n'
        "  exit 5\n"
        "fi\n",
    )

    # Act
    result = invoke(env, "schedule", "install", "--platform", "darwin")

    # Assert
    assert result.returncode == expected_exit, result.stderr
    assert commands(env, "launchctl") == [
        f"bootout {GUI}/{LABEL}",
        *[f"bootstrap {GUI} {plist_path(env)}"] * expected_attempts,
    ]
    if expected_exit:
        assert result.stderr.endswith(
            f"Input/output error (attempt {expected_attempts})\n"
        )
    else:
        assert result.stderr == ""


@pytest.mark.parametrize(
    ("platform", "binary", "status_command"),
    [
        ("darwin", "launchctl", f"print {GUI}/{LABEL}"),
        ("linux", "systemctl", "--user is-active akapen.timer"),
    ],
)
def test_status_prints_next_time_both_previous_times_and_registered_job(
    env: dict[str, str], platform: str, binary: str, status_command: str
) -> None:
    # Arrange
    attempt = "2026-11-27T17:15:00+09:00"
    write_config(env, '[schedule]\ncron = """0 17\n* * 5"""\n')
    write_json(
        reports_of(env) / "state.json", {"last_run": NOW, "last_attempt": attempt}
    )

    # Act
    result = invoke(env, "schedule", "status", "--platform", platform, "--now", NOW)

    # Assert
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "有効: はい",
        "cron: 0 17 * * 5",
        "次の予定: 2026-12-04 17:00 +09:00",
        f"前回の実行: {NOW}",
        f"前回の試行: {attempt}",
        "ジョブ: 登録済み",
    ]
    assert commands(env, binary) == [status_command]


def test_disabled_status_has_no_next_time_and_reports_the_unloaded_job(
    env: dict[str, str],
) -> None:
    # Arrange
    write_config(env, "[schedule]\nenabled = false\n")
    manager(env, "systemctl", "exit 3\n")

    # Act
    result = invoke(env, "schedule", "--platform", "linux", "status", "--now", NOW)

    # Assert
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "有効: いいえ",
        "cron: 0 17 * * 5",
        "次の予定: なし（無効）",
        "前回の実行: なし",
        "前回の試行: なし",
        "ジョブ: 未登録",
    ]


def test_status_reports_invalid_config_on_stderr(env: dict[str, str]) -> None:
    # Arrange
    write_config(env, "[schedule]\ncron = 5\n")

    # Act
    result = invoke(env, "schedule", "status", "--platform", "darwin", "--now", NOW)

    # Assert
    assert result.returncode == 1
    assert result.stdout == ""
    assert "schedule.cron" in result.stderr
    assert commands(env, "launchctl") == []


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_uninstall_dry_run_prints_paths_and_commands_without_deleting_or_disabling(
    env: dict[str, str], platform: str
) -> None:
    # Arrange
    paths = (plist_path(env),) if platform == "darwin" else units(env)
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("installed", encoding="utf-8")

    # Act
    result = invoke(env, "schedule", "uninstall", "--platform", platform, "--dry-run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert all(str(path) in result.stdout for path in paths)
    assert all(path.read_text(encoding="utf-8") == "installed" for path in paths)
    command = (
        f"bootout {GUI}/{LABEL}"
        if platform == "darwin"
        else "disable --now akapen.timer"
    )
    assert command in result.stdout
    assert commands(env, "launchctl") == commands(env, "systemctl") == []


def test_linux_install_dry_run_prints_both_units_without_creating_or_enabling_them(
    env: dict[str, str],
) -> None:
    # Arrange
    service, timer = units(env)

    # Act
    result = invoke(env, "schedule", "install", "--platform", "linux", "--dry-run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert str(service) in result.stdout and "Type=oneshot" in result.stdout
    assert str(timer) in result.stdout and "OnCalendar=*:0/15" in result.stdout
    assert (
        "daemon-reload" in result.stdout
        and "enable --now akapen.timer" in result.stdout
    )
    assert not service.parent.exists()
    assert commands(env, "systemctl") == []


def test_install_uses_the_invoked_akapen_symlink_without_resolving_it(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    entrypoint = tmp_path / "akapen"
    entrypoint.symlink_to(Path(sys.executable).parent / "akapen")
    assert entrypoint.is_file()

    # Act
    result = subprocess.run(
        [str(entrypoint), "schedule", "install", "--platform", "darwin"],
        env=env,
        cwd=env["HOME"],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )

    # Assert
    assert result.returncode == 0, result.stderr
    assert plistlib.loads(plist_path(env).read_bytes())["ProgramArguments"][0] == str(
        entrypoint
    )


def test_schedule_rejects_an_unsupported_platform_with_a_japanese_message(
    env: dict[str, str],
) -> None:
    # Arrange
    platform = "win32"

    # Act
    result = invoke(env, "schedule", "install", "--platform", platform)

    # Assert
    assert result.returncode == 1
    assert "対応していません" in result.stderr and platform in result.stderr
    assert not plist_path(env).exists() and not any(
        path.exists() for path in units(env)
    )


def test_linux_service_quotes_paths_with_spaces_and_percent_signs(
    env: dict[str, str],
    tmp_path: Path,
) -> None:
    # Arrange
    bin_dir = tmp_path / "scan tools %s"
    exe = executable(bin_dir / "akapen")
    claude = executable(bin_dir / "claude")
    config = tmp_path / "scan config %s"
    job_env = {**env, "PATH": str(bin_dir), "AKAPEN_CONFIG_DIR": str(config)}

    # Act
    result = invoke(job_env, "schedule", "install", "--platform", "linux")

    # Assert
    assert result.returncode == 0, result.stderr
    service, _ = units(env)
    text = service.read_text(encoding="utf-8")
    assert f'ExecStart="{str(exe).replace("%", "%%")}" run --if-due' in text
    assert f'Environment="AKAPEN_CLAUDE_BIN={str(claude).replace("%", "%%")}"' in text
    assert (
        f"EnvironmentFile=-{str(config).replace('%', '%%')}/schedule.env"
        in text.splitlines()
    )
