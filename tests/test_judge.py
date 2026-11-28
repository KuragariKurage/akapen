import json
from pathlib import Path

import pytest
from support import (
    JUDGE_MARKER,
    KEYCHAIN_TOKEN,
    OAUTH_TOKEN,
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
