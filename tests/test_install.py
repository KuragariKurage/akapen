import json
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from support import TEMPLATE_MARKDOWN, TEMPLATE_RULES, invoke, isolated_env

from akapen.render import render

CLAUDE_EVENTS = {
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "Stop",
}
CODEX_EVENTS = {"PostToolUse", "PreToolUse", "Stop", "UserPromptSubmit"}
UNRELATED_GROUP = {
    "matcher": "Bash",
    "hooks": [{"type": "command", "command": "echo unrelated", "timeout": 3}],
}


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "akapen"
    fake.write_text(
        f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -m akapen "$@"\n',
        encoding="utf-8",
    )
    fake.chmod(0o755)
    base = isolated_env(tmp_path)
    return {**base, "PATH": f"{bin_dir}:{base['PATH']}"}


def home(env: dict[str, str]) -> Path:
    return Path(env["HOME"])


def fake_akapen(env: dict[str, str]) -> str:
    return str(Path(env["PATH"].split(":")[0]) / "akapen")


def claude_settings(env: dict[str, str]) -> Path:
    return home(env) / ".claude/settings.json"


def claude_doc(env: dict[str, str]) -> Path:
    return home(env) / ".claude/rules/ja-banned-words.md"


def codex_agents(env: dict[str, str]) -> Path:
    return home(env) / ".codex/AGENTS.md"


def expected_document() -> str:
    return render(TEMPLATE_MARKDOWN.read_text(encoding="utf-8"), TEMPLATE_RULES)


def write_settings(path: Path, settings: object) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(settings, indent=4) + "\n"
    path.write_text(text, encoding="utf-8")
    return text


def install(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return invoke(env, "install", *args)


def outside_block(text: str) -> tuple[str, str]:
    before, _, rest = text.partition("<!-- akapen:begin -->")
    return before, rest.partition("<!-- akapen:end -->")[2]


def commands(settings: dict, event: str) -> list[str]:
    return [
        handler["command"]
        for group in settings["hooks"][event]
        for handler in group["hooks"]
    ]


def snapshot(directory: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(directory)): path.read_bytes()
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def test_install_claude_creates_settings_with_five_events_and_writes_the_doc(
    env: dict[str, str],
) -> None:
    # Arrange
    settings_path, doc = claude_settings(env), claude_doc(env)

    # Act
    result = install(env, "--agent", "claude")

    # Assert
    assert result.returncode == 0, result.stderr
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    assert set(settings["hooks"]) == CLAUDE_EVENTS
    assert commands(settings, "SessionStart") == [f"{fake_akapen(env)} notice"]
    assert commands(settings, "UserPromptSubmit") == [
        f"{fake_akapen(env)} hook prompt --doc {doc}"
    ]
    assert settings["hooks"]["PostToolUse"][0]["matcher"] == "Edit|Write"
    assert doc.read_text(encoding="utf-8") == expected_document()


def test_install_claude_preserves_unrelated_hooks_permissions_and_env(
    env: dict[str, str],
) -> None:
    # Arrange
    original = {
        "permissions": {"allow": ["Bash(ls:*)"]},
        "hooks": {
            "PreToolUse": [UNRELATED_GROUP],
            "Notification": [UNRELATED_GROUP],
        },
        "env": {"FOO": "bar"},
    }
    write_settings(claude_settings(env), original)

    # Act
    result = install(env, "--agent", "claude")

    # Assert
    assert result.returncode == 0, result.stderr
    settings = json.loads(claude_settings(env).read_text(encoding="utf-8"))
    assert list(settings) == ["permissions", "hooks", "env"]
    assert settings["permissions"] == original["permissions"]
    assert settings["env"] == original["env"]
    assert settings["hooks"]["Notification"] == [UNRELATED_GROUP]
    assert settings["hooks"]["PreToolUse"][0] == UNRELATED_GROUP
    assert len(settings["hooks"]["PreToolUse"]) == 2
    assert set(settings["hooks"]) == CLAUDE_EVENTS | {"Notification"}
    backup = claude_settings(env).with_name("settings.json.bak")
    assert json.loads(backup.read_text(encoding="utf-8")) == original


def test_installing_twice_leaves_files_byte_identical_without_a_new_backup(
    env: dict[str, str],
) -> None:
    # Arrange
    write_settings(claude_settings(env), {"hooks": {"Notification": [UNRELATED_GROUP]}})
    first = install(env, "--agent", "claude")
    after_first = snapshot(home(env))

    # Act
    second = install(env, "--agent", "claude")

    # Assert
    assert first.returncode == second.returncode == 0, second.stderr
    assert snapshot(home(env)) == after_first


def test_install_replaces_an_old_managed_handler_and_keeps_its_unmanaged_neighbor(
    env: dict[str, str],
) -> None:
    # Arrange
    unmanaged = {"type": "command", "command": "echo keep"}
    write_settings(
        claude_settings(env),
        {
            "hooks": {
                "UserPromptSubmit": [
                    {
                        "hooks": [
                            {
                                "type": "command",
                                "command": "/old/path/akapen hook prompt",
                            },
                            unmanaged,
                        ]
                    }
                ]
            }
        },
    )

    # Act
    result = install(env, "--agent", "claude")

    # Assert
    assert result.returncode == 0, result.stderr
    groups = json.loads(claude_settings(env).read_text("utf-8"))["hooks"][
        "UserPromptSubmit"
    ]
    assert groups[0] == {"hooks": [unmanaged]}
    assert len(groups) == 2
    assert groups[1]["hooks"][0]["command"].startswith(
        f"{fake_akapen(env)} hook prompt"
    )


@pytest.mark.parametrize(
    "content", ["{not json", json.dumps({"hooks": ["not", "an", "object"]})]
)
def test_install_fails_and_leaves_invalid_settings_untouched(
    env: dict[str, str], content: str
) -> None:
    # Arrange
    path = claude_settings(env)
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")

    # Act
    result = install(env, "--agent", "claude")

    # Assert
    assert result.returncode == 1
    assert str(path) in result.stderr
    assert path.read_text(encoding="utf-8") == content
    assert not claude_doc(env).exists()


def test_install_fails_when_an_event_value_is_not_a_list(env: dict[str, str]) -> None:
    # Arrange
    content = write_settings(claude_settings(env), {"hooks": {"Stop": {"a": 1}}})

    # Act
    result = install(env, "--agent", "claude")

    # Assert
    assert result.returncode == 1
    assert claude_settings(env).read_text(encoding="utf-8") == content


def test_install_dry_run_writes_nothing(env: dict[str, str]) -> None:
    # Arrange
    write_settings(claude_settings(env), {"env": {"FOO": "bar"}})
    before = snapshot(home(env))

    # Act
    result = install(env, "--agent", "claude", "--dry-run")

    # Assert
    assert result.returncode == 0, result.stderr
    assert snapshot(home(env)) == before
    assert "hook prompt" in result.stdout


def test_install_codex_appends_then_replaces_only_the_managed_block(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    agents = codex_agents(env)
    agents.parent.mkdir(parents=True)
    agents.write_text("# My agents\n\nKeep this.", encoding="utf-8")
    first = install(env, "--agent", "codex")
    after_first = agents.read_text(encoding="utf-8")
    edited = after_first.replace("Keep this.", "Keep this, edited.") + "\nTail.\n"
    agents.write_text(edited, encoding="utf-8")
    rules = tmp_path / "more-rules.toml"
    extra = '\n[[word]]\nlabel = "追加した語"\nsuggestion = "別の語"\n'
    rules.write_text(TEMPLATE_RULES.read_text(encoding="utf-8") + extra, "utf-8")

    # Act
    second = install({**env, "AKAPEN_RULES": str(rules)}, "--agent", "codex")

    # Assert
    assert first.returncode == second.returncode == 0, second.stderr
    assert after_first.startswith(
        "# My agents\n\nKeep this.\n\n<!-- akapen:begin -->\n"
    )
    assert expected_document().rstrip("\n") in after_first
    final = agents.read_text(encoding="utf-8")
    assert "| 追加した語 | 別の語 |" in final
    assert outside_block(final) == outside_block(edited)
    hooks = json.loads((home(env) / ".codex/hooks.json").read_text("utf-8"))["hooks"]
    assert set(hooks) == CODEX_EVENTS
    assert f"--doc {agents}" in hooks["Stop"][0]["hooks"][0]["command"]


def test_install_codex_without_hooks_feature_warns_and_leaves_config_unchanged(
    env: dict[str, str],
) -> None:
    # Arrange
    config = home(env) / ".codex/config.toml"
    config.parent.mkdir(parents=True)
    config.write_text('model = "x"\n', encoding="utf-8")

    # Act
    result = install(env, "--agent", "codex")

    # Assert
    assert result.returncode == 0, result.stderr
    assert "[features] hooks = true" in result.stderr
    assert config.read_text(encoding="utf-8") == 'model = "x"\n'


def test_install_codex_with_hooks_feature_does_not_warn(env: dict[str, str]) -> None:
    # Arrange
    config = home(env) / ".codex/config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("[features]\nhooks = true\n", encoding="utf-8")

    # Act
    result = install(env, "--agent", "codex")

    # Assert
    assert result.returncode == 0, result.stderr
    assert "[features]" not in result.stderr


def test_install_without_a_rules_file_tells_the_user_to_run_init(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    missing = {**env, "AKAPEN_RULES": str(tmp_path / "missing.toml")}

    # Act
    result = install(missing, "--agent", "claude")

    # Assert
    assert result.returncode == 1
    assert "akapen init" in result.stderr
    assert not claude_settings(env).exists()


def test_installed_prompt_hook_command_returns_the_reminder_end_to_end(
    env: dict[str, str],
) -> None:
    # Arrange
    install(env, "--agent", "claude")
    settings = json.loads(claude_settings(env).read_text(encoding="utf-8"))
    command = commands(settings, "UserPromptSubmit")[0]

    # Act
    result = subprocess.run(
        command,
        shell=True,
        input=json.dumps({"prompt": "こんにちは"}),
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )

    # Assert
    assert result.returncode == 0, result.stderr
    context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    assert str(claude_doc(env)) in context
