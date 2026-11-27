import json
import subprocess
import sys
from pathlib import Path

import pytest
from ja_words_weekly_test_support import (
    JUDGE_MARKER,
    KEYCHAIN_TOKEN,
    NOTICE_COMMAND,
    OAUTH_TOKEN,
    SCRIPTS,
    candidate,
    fake_cli,
    fake_security,
    invoke,
    isolated_env,
    read_json,
)


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    return isolated_env(tmp_path)


def test_settings_register_the_wrapped_session_start_hook_once() -> None:
    # Arrange
    template = SCRIPTS.parent / "modify_settings.json.tmpl"
    test_script = SCRIPTS / "test_modify_settings.py"
    notice = {"type": "command", "command": NOTICE_COMMAND, "timeout": 5}
    existing = {"hooks": {"SessionStart": [{"matcher": "", "hooks": [notice, notice]}]}}

    # Act
    suite = subprocess.run(
        [sys.executable, str(test_script), str(template)],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    rendered = [
        subprocess.run(
            [sys.executable, str(template)],
            input=json.dumps(settings),
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        for settings in ({}, existing)
    ]

    # Assert
    assert suite.returncode == 0, suite.stderr
    for result in rendered:
        assert result.returncode == 0, result.stderr
        settings = json.loads(result.stdout)
        assert result.stdout.count("session.ja_words_notice.v1") == 1
        assert settings["hooks"]["SessionStart"] == [{"matcher": "", "hooks": [notice]}]


def test_run_starts_the_judge_without_tools_mcp_user_settings_or_saved_session(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    cli_env = fake_cli(tmp_path, env, "[]")

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    argv = (tmp_path / "argv").read_text(encoding="utf-8").split("\0")[:-1]
    assert argv[:3] == ["-p", "--output-format", "text"]
    options = argv[3:-1]
    assert options[options.index("--tools") + 1] == ""
    assert json.loads(options[options.index("--mcp-config") + 1]) == {"mcpServers": {}}
    assert options[options.index("--setting-sources") + 1] == "project"
    assert {
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--no-session-persistence",
    } <= set(options)
    assert argv[-1].splitlines()[0] == JUDGE_MARKER


def test_run_uses_the_keychain_token(env: dict[str, str], tmp_path: Path) -> None:
    # Arrange
    fake_security(tmp_path)
    item = {**candidate("項目群"), "examples": [KEYCHAIN_TOKEN]}
    cli_env = fake_cli(tmp_path, env, json.dumps([item]))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "received-token").read_text(encoding="utf-8") == KEYCHAIN_TOKEN
    report = read_json(Path(result.stdout.strip()))
    assert report["candidates"][0]["examples"] == ["[redacted]"]


def test_run_succeeds_without_a_token_when_the_keychain_item_is_missing(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    cli_env = fake_cli(tmp_path, env, "[]")

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "security-called").exists()
    assert not (tmp_path / "received-token").exists()


def test_run_uses_an_existing_oauth_token_without_accessing_the_keychain(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    token = " provided-oauth-token "
    cli_env = fake_cli(tmp_path, {**env, OAUTH_TOKEN: token}, "[]")

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "security-called").exists()
    assert (tmp_path / "received-token").read_text(encoding="utf-8") == token
