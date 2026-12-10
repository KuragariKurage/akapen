import json
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from support import TEMPLATE_MARKDOWN, TEMPLATE_RULES, invoke, isolated_env, read_json

from akapen.render import render

CLAUDE_EVENTS = {
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "Stop",
}
CODEX_EVENTS = {"PostToolUse", "PreToolUse", "Stop", "UserPromptSubmit"}
BLOCK_BEGIN = "<!-- akapen:begin -->"
BLOCK_END = "<!-- akapen:end -->"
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


def claude_settings(env: dict[str, str]) -> Path:
    return home(env) / ".claude/settings.json"


def claude_doc(env: dict[str, str]) -> Path:
    return home(env) / ".claude/rules/ja-banned-words.md"


def codex_agents(env: dict[str, str]) -> Path:
    return home(env) / ".codex/AGENTS.md"


def codex_hooks(env: dict[str, str]) -> Path:
    return home(env) / ".codex/hooks.json"


def expected_document() -> str:
    return render(TEMPLATE_MARKDOWN.read_text(encoding="utf-8"), TEMPLATE_RULES)


def write_document(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))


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


def test_install_claude_writes_a_missing_doc_in_a_managed_block_and_registers_five_hooks(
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
    assert commands(settings, "SessionStart") == ["akapen notice"]
    assert commands(settings, "UserPromptSubmit") == [f"akapen hook prompt --doc {doc}"]
    assert settings["hooks"]["PostToolUse"][0]["matcher"] == "Edit|Write"
    assert (
        doc.read_text("utf-8") == f"{BLOCK_BEGIN}\n{expected_document()}{BLOCK_END}\n"
    )


def test_install_claude_replaces_the_managed_block_and_preserves_outside_bytes(
    env: dict[str, str],
) -> None:
    # Arrange
    doc = claude_doc(env)
    before, after = "# My rules\r\n\r\n", "\r\nKeep this paragraph. \r\n"
    write_document(doc, f"{before}{BLOCK_BEGIN}\nOld rules\n{BLOCK_END}{after}")

    # Act
    result = install(env, "--agent", "claude")

    # Assert
    assert result.returncode == 0, result.stderr
    expected = f"{before}{BLOCK_BEGIN}\n{expected_document()}{BLOCK_END}{after}"
    assert doc.read_bytes() == expected.encode("utf-8")


def test_install_claude_rejects_unmarked_user_content_without_writing_files(
    env: dict[str, str],
) -> None:
    # Arrange
    doc = home(env) / "custom-rules.md"
    write_document(doc, "My rules.\n")
    write_settings(claude_settings(env), {"hooks": {"Stop": [UNRELATED_GROUP]}})
    before = snapshot(home(env))

    # Act
    result = install(env, "--agent", "claude", "--doc", str(doc))

    # Assert
    assert result.returncode == 1
    assert str(doc) in result.stderr
    assert "--force" in result.stderr
    assert "変更していません" in result.stderr
    assert len(result.stderr.splitlines()) == 1
    assert snapshot(home(env)) == before


@pytest.mark.parametrize("blank", ["", " \t\r\n"])
def test_install_claude_installs_when_the_doc_is_empty_or_whitespace(
    env: dict[str, str], blank: str
) -> None:
    # Arrange
    doc = claude_doc(env)
    write_document(doc, blank)

    # Act
    result = install(env, "--agent", "claude")

    # Assert
    assert result.returncode == 0, result.stderr
    assert (
        doc.read_text("utf-8") == f"{BLOCK_BEGIN}\n{expected_document()}{BLOCK_END}\n"
    )
    assert set(read_json(claude_settings(env))["hooks"]) == CLAUDE_EVENTS


def test_install_claude_rejects_a_legacy_rendered_doc_without_a_managed_block(
    env: dict[str, str],
) -> None:
    # Arrange
    doc = claude_doc(env)
    write_document(doc, expected_document())
    before = snapshot(home(env))

    # Act
    result = install(env, "--agent", "claude")

    # Assert
    assert result.returncode == 1
    assert str(doc) in result.stderr
    assert "--force" in result.stderr
    assert snapshot(home(env)) == before


def test_install_claude_with_force_replaces_and_backs_up_the_user_doc(
    env: dict[str, str],
) -> None:
    # Arrange
    doc = claude_doc(env)
    original = "My rules.\r\n"
    write_document(doc, original)
    write_settings(claude_settings(env), {"hooks": {"Stop": [UNRELATED_GROUP]}})

    # Act
    result = install(env, "--agent", "claude", "--force")

    # Assert
    assert result.returncode == 0, result.stderr
    assert (
        doc.read_text("utf-8") == f"{BLOCK_BEGIN}\n{expected_document()}{BLOCK_END}\n"
    )
    assert doc.with_suffix(".md.bak").read_bytes() == original.encode("utf-8")
    settings = read_json(claude_settings(env))
    assert set(settings["hooks"]) == CLAUDE_EVENTS
    assert settings["hooks"]["Stop"][0] == UNRELATED_GROUP


@pytest.mark.parametrize("section", ["words", "usages"])
def test_install_codex_rejects_a_rendered_section_without_a_managed_block(
    env: dict[str, str], section: str
) -> None:
    # Arrange
    doc = codex_agents(env)
    write_document(
        doc, f"<!-- generated:{section} -->\nRules\n<!-- /generated:{section} -->\n"
    )
    write_settings(codex_hooks(env), {"hooks": {"Stop": [UNRELATED_GROUP]}})
    before = snapshot(home(env))

    # Act
    result = install(env, "--agent", "codex")

    # Assert
    assert result.returncode == 1
    assert str(doc) in result.stderr
    assert "--force" in result.stderr
    assert len(result.stderr.splitlines()) == 1
    assert snapshot(home(env)) == before


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_install_rejects_a_rendered_section_outside_an_existing_managed_block(
    env: dict[str, str], agent: str
) -> None:
    # Arrange
    doc = claude_doc(env) if agent == "claude" else codex_agents(env)
    write_document(
        doc,
        f"{BLOCK_BEGIN}\nOld rules\n{BLOCK_END}\n<!-- generated:usages -->\n",
    )
    before = snapshot(home(env))

    # Act
    result = install(env, "--agent", agent)

    # Assert
    assert result.returncode == 1
    assert str(doc) in result.stderr
    assert snapshot(home(env)) == before


@pytest.mark.parametrize("force", [(), ("--force",)])
@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_install_rejects_an_unpaired_managed_marker_even_when_forced(
    env: dict[str, str], agent: str, force: tuple[str, ...]
) -> None:
    # Arrange
    doc = claude_doc(env) if agent == "claude" else codex_agents(env)
    write_document(doc, f"{BLOCK_BEGIN}\nOld rules\n")
    before = snapshot(home(env))

    # Act
    result = install(env, "--agent", agent, *force)

    # Assert
    assert result.returncode == 1
    assert f"{BLOCK_BEGIN} と {BLOCK_END}" in result.stderr
    assert snapshot(home(env)) == before


def test_install_codex_with_force_appends_a_block_after_existing_rendered_rules(
    env: dict[str, str],
) -> None:
    # Arrange
    doc = codex_agents(env)
    original = expected_document()
    write_document(doc, original)

    # Act
    result = install(env, "--agent", "codex", "--force")

    # Assert
    assert result.returncode == 0, result.stderr
    assert (
        doc.read_text("utf-8") == f"{original}\n{BLOCK_BEGIN}\n{original}{BLOCK_END}\n"
    )
    assert doc.with_suffix(".md.bak").read_text("utf-8") == original
    assert set(read_json(codex_hooks(env))["hooks"]) == CODEX_EVENTS


@pytest.mark.parametrize("has_rules_file", [True, False])
def test_install_dry_run_reports_a_doc_conflict_without_a_diff_or_writes(
    env: dict[str, str], has_rules_file: bool
) -> None:
    # Arrange
    doc = claude_doc(env)
    write_document(doc, "My rules.\n")
    before = snapshot(home(env))
    if not has_rules_file:
        env = {**env, "AKAPEN_RULES": str(home(env) / "missing-rules.toml")}

    # Act
    result = install(env, "--agent", "claude", "--dry-run")

    # Assert
    assert result.returncode == 1
    assert result.stdout == ""
    assert str(doc) in result.stderr
    assert "--force" in result.stderr
    assert snapshot(home(env)) == before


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


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_installing_twice_on_a_clean_home_leaves_files_identical_without_backups(
    env: dict[str, str], agent: str
) -> None:
    # Arrange
    first = install(env, "--agent", agent)
    after_first = snapshot(home(env))

    # Act
    second = install(env, "--agent", agent)

    # Assert
    assert first.returncode == second.returncode == 0, second.stderr
    assert snapshot(home(env)) == after_first
    assert second.stdout.count("変更なし") == 2
    assert not any(path.endswith(".bak") for path in after_first)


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
    assert groups[1]["hooks"][0]["command"].startswith("akapen hook prompt")


@pytest.mark.parametrize("has_duplicate", [False, True])
def test_install_claude_keeps_the_wrapped_prompt_group_and_adds_the_other_events(
    env: dict[str, str], has_duplicate: bool
) -> None:
    # Arrange
    path = claude_settings(env)
    wrapper = {
        "type": "command",
        "command": "python wrap.py -- akapen hook prompt --doc X",
    }
    group = {**UNRELATED_GROUP, "hooks": [wrapper, *UNRELATED_GROUP["hooks"]]}
    direct = {
        "type": "command",
        "command": f"akapen hook prompt --doc {claude_doc(env)}",
    }
    existing = [group, {"hooks": [direct]}] if has_duplicate else [group]
    write_settings(path, {"hooks": {"UserPromptSubmit": existing}})

    # Act
    result = install(env, "--agent", "claude")

    # Assert
    assert result.returncode == 0, result.stderr
    hooks = read_json(path)["hooks"]
    assert set(hooks) == CLAUDE_EVENTS
    assert hooks["UserPromptSubmit"] == [group]
    assert all(len(hooks[event]) == 1 for event in CLAUDE_EVENTS - {"UserPromptSubmit"})
    assert f"{path} の UserPromptSubmit" in result.stdout
    assert "既存の hook を使います。追加していません" in result.stdout


@pytest.mark.parametrize(
    "command",
    ["python wrap.py -- akapen hook stop", 'python wrap.py -- akapen hook prompt "'],
)
def test_install_adds_the_prompt_hook_when_the_wrapper_runs_a_different_subcommand_or_is_invalid(
    env: dict[str, str], command: str
) -> None:
    # Arrange
    path = claude_settings(env)
    wrapper = {"type": "command", "command": command}
    write_settings(path, {"hooks": {"UserPromptSubmit": [{"hooks": [wrapper]}]}})

    # Act
    result = install(env, "--agent", "claude")

    # Assert
    assert result.returncode == 0, result.stderr
    assert commands(read_json(path), "UserPromptSubmit") == [
        command,
        f"akapen hook prompt --doc {claude_doc(env)}",
    ]
    assert "UserPromptSubmit" not in result.stdout


@pytest.mark.parametrize("dry_run", [(), ("--dry-run",)])
def test_install_skips_a_wrapper_that_calls_akapen_by_absolute_path(
    env: dict[str, str], dry_run: tuple[str, ...]
) -> None:
    # Arrange
    path = claude_settings(env)
    command = "python wrap.py -- /opt/bin/akapen hook prompt --doc X"
    write_settings(
        path, {"hooks": {"UserPromptSubmit": [{"hooks": [{"command": command}]}]}}
    )
    before = snapshot(home(env))

    # Act
    result = install(env, "--agent", "claude", *dry_run)

    # Assert
    assert result.returncode == 0, result.stderr
    assert f"{path} の UserPromptSubmit" in result.stdout
    if dry_run:
        assert snapshot(home(env)) == before
        assert not any(
            line.startswith("+") and '"command": "akapen hook prompt --doc' in line
            for line in result.stdout.splitlines()
        )
    else:
        assert commands(read_json(path), "UserPromptSubmit") == [command]


@pytest.fixture
def codex_hooks_using_home(env: dict[str, str]) -> Path:
    result = install(env, "--agent", "codex")
    assert result.returncode == 0, result.stderr
    path = codex_hooks(env)
    settings = read_json(path)
    text = json.dumps(settings, indent=4, ensure_ascii=False) + "\n"
    command_path = str(codex_agents(env))
    path.write_text(text.replace(command_path, r"\"$HOME/.codex/AGENTS.md\""), "utf-8")
    return path


def write_wrappers(env: dict[str, str], event: str, *delegations: str) -> None:
    handlers = [{"command": f"python wrap.py -- {command}"} for command in delegations]
    write_settings(claude_settings(env), {"hooks": {event: [{"hooks": handlers}]}})


def assert_skip_notice(
    env: dict[str, str],
    result: subprocess.CompletedProcess[str],
    event: str = "UserPromptSubmit",
    *,
    old: str | None = None,
    doc: Path | None = None,
) -> None:
    expected = f"{claude_settings(env)} の {event} は既存の hook を使います。追加していません。"
    if old is not None:
        expected += f" 既存の hook は {old} を参照しています。今回のルール文書は {doc or claude_doc(env)} です。"
    assert result.returncode == 0, result.stderr
    assert expected in result.stdout.splitlines()


@pytest.mark.parametrize("root", ["{home}/", "$HOME/", "~/", ""])
def test_install_prints_the_original_skip_line_when_the_wrapper_doc_matches(
    env: dict[str, str], root: str
) -> None:
    # Arrange
    doc_arg = root.format(home=home(env)) + ".claude/rules/ja-banned-words.md"
    write_wrappers(env, "UserPromptSubmit", f'akapen hook prompt --doc "{doc_arg}"')
    # Act
    result = install(env, "--agent", "claude")
    # Assert
    assert_skip_notice(env, result)


def test_install_reports_distinct_differing_wrapper_docs_and_the_planned_doc(
    env: dict[str, str],
) -> None:
    # Arrange
    old_docs = ("/old/doc.md", "$HOME/old rules.md")
    new = home(env) / "custom-rules.md"
    values = (*old_docs, old_docs[0], str(new))
    write_wrappers(
        env,
        "UserPromptSubmit",
        *(f'akapen hook prompt --doc "{value}"' for value in values),
    )
    before = commands(read_json(claude_settings(env)), "UserPromptSubmit")
    # Act
    result = install(env, "--agent", "claude", "--doc", str(new))
    # Assert
    assert_skip_notice(env, result, old=", ".join(old_docs), doc=new)
    assert commands(read_json(claude_settings(env)), "UserPromptSubmit") == before


def test_install_reports_a_wrapper_doc_passed_with_equals(env: dict[str, str]) -> None:
    # Arrange
    write_wrappers(env, "UserPromptSubmit", "akapen hook prompt --doc=/old/doc.md")
    # Act
    result = install(env, "--agent", "claude")
    # Assert
    assert_skip_notice(env, result, old="/old/doc.md")


def test_install_keeps_skip_line_for_notice_without_doc(env: dict[str, str]) -> None:
    # Arrange
    write_wrappers(env, "SessionStart", "akapen notice")
    # Act
    result = install(env, "--agent", "claude")
    # Assert
    assert_skip_notice(env, result, "SessionStart")


def test_install_dry_run_reports_a_different_wrapper_doc_without_writing_files(
    env: dict[str, str],
) -> None:
    # Arrange
    write_wrappers(env, "UserPromptSubmit", "akapen hook prompt --doc /old/doc.md")
    before = snapshot(home(env))
    # Act
    result = install(env, "--agent", "claude", "--dry-run")
    # Assert
    assert_skip_notice(env, result, old="/old/doc.md")
    assert snapshot(home(env)) == before


def test_install_codex_leaves_equivalent_home_commands_and_file_bytes_unchanged(
    env: dict[str, str], codex_hooks_using_home: Path
) -> None:
    # Arrange
    path = codex_hooks_using_home
    before = snapshot(home(env))
    assert '"$HOME/.codex/AGENTS.md"' in commands(read_json(path), "PostToolUse")[0]

    # Act
    result = install(env, "--agent", "codex")

    # Assert
    assert result.returncode == 0, result.stderr
    assert f"変更なし: {path}" in result.stdout
    assert snapshot(home(env)) == before


@pytest.mark.parametrize(
    ("key", "value"), [("timeout", 9), ("type", "other"), ("matcher", "Bash")]
)
def test_install_codex_replaces_a_home_command_when_its_timeout_type_or_matcher_differs(
    env: dict[str, str], codex_hooks_using_home: Path, key: str, value: object
) -> None:
    # Arrange
    path = codex_hooks_using_home
    hooks = read_json(path)["hooks"]
    event = "PostToolUse"
    group = hooks[event][0]
    handler = group["hooks"][0]
    changed = (
        {**group, key: value}
        if key == "matcher"
        else {**group, "hooks": [{**handler, key: value}]}
    )
    original = write_settings(path, {"hooks": {**hooks, event: [changed]}})

    # Act
    result = install(env, "--agent", "codex")

    # Assert
    assert result.returncode == 0, result.stderr
    actual = read_json(path)
    assert actual["hooks"][event] == [
        {
            **group,
            "hooks": [
                {
                    **handler,
                    "command": f"akapen hook post-edit --doc {codex_agents(env)}",
                }
            ],
        }
    ]
    assert commands(actual, "Stop") == [hooks["Stop"][0]["hooks"][0]["command"]]
    assert path.with_suffix(".json.bak").read_text("utf-8") == original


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


def test_install_codex_appends_a_block_to_unrelated_text_then_replaces_only_the_block(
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
    assert "| warn | 太字ラベルの箇条書き |" in after_first
    final = agents.read_text(encoding="utf-8")
    assert "| error | 追加した語 | 別の語 |" in final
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
    assert "修正を勧めるルール" in context
