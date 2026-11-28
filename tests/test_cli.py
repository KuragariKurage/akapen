import json
import subprocess
from importlib.resources import files
from pathlib import Path

import pytest
from support import (
    AKAPEN,
    CLAUDE,
    CLAUDE_BIN,
    DAY,
    blocks,
    candidate,
    claude,
    fake_cli,
    invoke,
    isolated_env,
    notice_context,
    read_json,
    reports_of,
    request,
    review,
    write_fake_claude,
    write_pending_candidates,
    write_review_candidates,
    write_transcript,
)


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    return isolated_env(tmp_path)


def test_unknown_subcommand_exits_with_status_2_and_usage_on_stderr(
    env: dict[str, str],
) -> None:
    # Arrange
    command = [*AKAPEN, "no-such-command"]

    # Act
    result = subprocess.run(
        command, env=env, capture_output=True, text=True, check=False, timeout=10
    )

    # Assert
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("usage: akapen")


def test_run_writes_candidates_from_transcripts_under_the_state_dir_reports(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    write_transcript(
        Path(env[CLAUDE]) / "project/chat.jsonl",
        claude("assistant", blocks("設定の束を更新しました。")),
        claude("user", "「設定の束」ってなに？"),
    )
    cli_env = fake_cli(tmp_path, env, json.dumps([candidate("設定の束")]))

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    path = reports_of(env) / DAY / "candidates.json"
    assert Path(result.stdout.strip()) == path
    assert [item["word"] for item in read_json(path)["candidates"]] == ["設定の束"]
    assert read_json(path.with_name("input.json"))["flags"][0]["source"] == "claude"


def test_notice_tells_the_user_to_run_akapen_review(env: dict[str, str]) -> None:
    # Arrange
    write_pending_candidates(reports_of(env), "項目群")

    # Act
    result = invoke(env, "notice")

    # Assert
    assert "akapen review" in notice_context(result)


def test_run_sends_the_packaged_judge_prompt_from_an_unrelated_directory(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    cli_env = fake_cli(tmp_path, env, "[]")
    packaged = files("akapen").joinpath("data/judge_prompt.md").read_text("utf-8")

    # Act
    result = invoke(cli_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    argv = (tmp_path / "argv").read_text(encoding="utf-8").split("\0")[:-1]
    assert argv[-1] == packaged


def test_review_serves_the_packaged_page_from_an_unrelated_directory(
    env: dict[str, str],
) -> None:
    # Arrange
    write_review_candidates(env)
    packaged = files("akapen").joinpath("data/review_page.html").read_bytes()

    # Act
    with review(env) as (_, url):
        status, _, page = request(url)

    # Assert
    assert status == 200
    assert page == packaged


def test_run_uses_the_claude_found_on_path_when_akapen_claude_bin_is_unset(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    bin_dir = tmp_path / "bin"
    write_fake_claude(bin_dir / "claude", tmp_path, "[]")
    path_env = {**env, "PATH": f"{bin_dir}:{env['PATH']}"}
    path_env.pop(CLAUDE_BIN, None)

    # Act
    result = invoke(path_env, "run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "argv").read_text(encoding="utf-8").startswith("-p\0")
