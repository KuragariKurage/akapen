import json
import os
import subprocess
from pathlib import Path

import pytest
from support import (
    AKAPEN,
    CLAUDE,
    CODEX,
    NOW,
    STATE,
    blocks,
    claude,
    run_hook,
    write_transcript,
)

WORD_RULE = """[[word]]
label = "旧称"
pattern = "旧称"
suggestion = "名称を使う"
hits = ["旧称を使う。"]
misses = ["名称を使う。"]
level = "warn"
"""
USAGE_RULE = """[[usage]]
label = "別称"
pattern = "別称"
suggestion = "呼び名を統一する"
hits = ["別称を使う。"]
"""
RAISED_LEVEL = '[levels]\n"旧称" = "error"\n'
KNOWN_AND_UNKNOWN_LEVELS = f'{RAISED_LEVEL}"unknown label" = "warn"\n'
MALFORMED_PROJECT_FILES = (
    pytest.param(f"{RAISED_LEVEL}[", id="invalid-toml"),
    pytest.param(f"unexpected = true\n{RAISED_LEVEL}", id="unknown-key"),
    pytest.param('levels = "error"\n', id="levels-is-not-a-table"),
    pytest.param(f'{RAISED_LEVEL}"別称" = "off"\n', id="invalid-level"),
)
ADVICE_HEADER = "修正を勧めるルール（元の文を残してもよい）"
PREVIOUS_HITS = "前回の返答で次の語を使った。"


def write_rules(directory: Path, rule: str = WORD_RULE) -> Path:
    path = directory / "rules.toml"
    path.write_text(rule, encoding="utf-8")
    return path


def run_cli(
    cwd: Path,
    *args: str,
    stdin: str = "",
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*AKAPEN, *args],
        cwd=cwd,
        env=env,
        input=stdin,
        capture_output=True,
        check=False,
        text=True,
        encoding="utf-8",
        timeout=10,
    )


@pytest.fixture(autouse=True)
def no_inherited_project_file(tmp_path: Path) -> None:
    for parent in tmp_path.parents:
        path = parent / ".akapen" / "rules.toml"
        assert not os.path.lexists(path), (
            f"Unexpected project file above tmp_path: {path}"
        )


@pytest.fixture
def rules(tmp_path: Path) -> Path:
    return write_rules(tmp_path)


@pytest.fixture
def mixed_rules(tmp_path: Path) -> Path:
    return write_rules(tmp_path, f"{WORD_RULE}\n{USAGE_RULE}")


def write_project(directory: Path, content: str = RAISED_LEVEL) -> Path:
    path = directory / ".akapen" / "rules.toml"
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")
    return path


@pytest.fixture
def project(tmp_path: Path) -> Path:
    directory = tmp_path / "public-notes"
    write_project(directory)
    return directory


def publication_payload(path: Path, text: str) -> dict[str, object]:
    path.write_text(text, encoding="utf-8")
    return {"tool_name": "Artifact", "tool_input": {"file_path": str(path)}}


@pytest.fixture
def publication(tmp_path: Path) -> dict[str, object]:
    return publication_payload(tmp_path / "memo.md", "旧称を使う。")


def publication_denial(output: str) -> str:
    assert output
    decision = json.loads(output)["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny"
    return decision["permissionDecisionReason"]


def prompt_context(output: str) -> str:
    assert output
    return json.loads(output)["hookSpecificOutput"]["additionalContext"]


def test_a_raised_rule_stops_publication_in_the_project_directory(
    rules: Path, project: Path, publication: dict[str, object]
) -> None:
    # Arrange
    payload = {**publication, "cwd": str(project)}

    # Act
    output = run_hook("pre-tool", json.dumps(payload), rules)

    # Assert
    assert "「旧称」" in publication_denial(output)


def test_a_project_file_applies_to_subdirectories(
    rules: Path, project: Path, publication: dict[str, object]
) -> None:
    # Arrange
    draft = project / "drafts" / "notes"
    draft.mkdir(parents=True)
    payload = {**publication, "cwd": str(draft)}

    # Act
    output = run_hook("pre-tool", json.dumps(payload), rules)

    # Assert
    assert "「旧称」" in publication_denial(output)


def test_a_raised_rule_does_not_stop_publication_outside_the_project(
    tmp_path: Path, rules: Path, project: Path, publication: dict[str, object]
) -> None:
    # Arrange
    payload = {**publication, "cwd": str(tmp_path)}

    # Act
    output = run_hook("pre-tool", json.dumps(payload), rules, cwd=project)

    # Assert
    assert output == ""


def test_a_lowered_rule_does_not_stop_publication_in_the_project(
    tmp_path: Path, mixed_rules: Path
) -> None:
    # Arrange
    directory = tmp_path / "notes"
    write_project(directory, '[levels]\n"別称" = "warn"\n')
    payload = {
        **publication_payload(tmp_path / "memo.md", "別称を使う。"),
        "cwd": str(directory),
    }

    # Act
    output = run_hook("pre-tool", json.dumps(payload), mixed_rules)

    # Assert
    assert output == ""


def test_only_the_nearest_project_file_applies(tmp_path: Path) -> None:
    # Arrange
    rules = write_rules(tmp_path, f'{WORD_RULE}\n{USAGE_RULE}level = "warn"\n')
    outer = tmp_path / "writing"
    inner = outer / "public-notes"
    write_project(outer, '[levels]\n"別称" = "error"\n')
    write_project(inner)
    payload = {
        **publication_payload(tmp_path / "memo.md", "旧称と別称を使う。"),
        "cwd": str(inner),
    }

    # Act
    output = run_hook("pre-tool", json.dumps(payload), rules)

    # Assert
    reason = publication_denial(output)
    assert "「旧称」" in reason
    assert "「別称」" not in reason


@pytest.mark.parametrize("cwd_field", [{}, {"cwd": ""}, {"cwd": 42}])
def test_the_process_working_directory_decides_without_cwd_in_the_payload(
    rules: Path,
    project: Path,
    publication: dict[str, object],
    cwd_field: dict[str, object],
) -> None:
    # Arrange
    payload = {**publication, **cwd_field}

    # Act
    output = run_hook("pre-tool", json.dumps(payload), rules, cwd=project)

    # Assert
    assert "「旧称」" in publication_denial(output)


def test_a_raised_rule_blocks_an_edit_in_the_project(
    tmp_path: Path, rules: Path, project: Path
) -> None:
    # Arrange
    path = tmp_path / "draft.md"
    text = "旧称を使う。"
    path.write_text(text, encoding="utf-8")
    payload = {
        "cwd": str(project),
        "tool_name": "Write",
        "tool_input": {"file_path": str(path), "content": text},
    }

    # Act
    output = run_hook("post-edit", json.dumps(payload), rules)

    # Assert
    assert output
    response = json.loads(output)
    assert response["decision"] == "block"
    assert "「旧称」" in response["reason"]


def test_a_raised_rule_is_reported_at_the_next_prompt_in_the_project(
    rules: Path, project: Path
) -> None:
    # Arrange
    session = {"cwd": str(project), "session_id": "draft"}
    response = {**session, "last_assistant_message": "旧称を使う。"}

    # Act
    stopped = run_hook("stop", json.dumps(response), rules)
    prompted = run_hook("prompt", json.dumps(session), rules)

    # Assert
    assert stopped == ""
    context = prompt_context(prompted)
    assert any(
        line.startswith(PREVIOUS_HITS) and "`旧称` → 名称を使う" in line
        for line in context.splitlines()
    )


def test_the_prompt_lists_a_raised_rule_as_required_in_the_project(
    rules: Path, project: Path
) -> None:
    # Arrange
    payload = {"cwd": str(project)}

    # Act
    output = run_hook("prompt", json.dumps(payload), rules)

    # Assert
    context = prompt_context(output)
    assert context.splitlines()[0].endswith("旧称")
    assert "旧称 → 名称を使う" not in context


def test_the_prompt_lists_the_rule_as_advice_outside_the_project(
    tmp_path: Path, rules: Path, project: Path
) -> None:
    # Arrange
    payload = {"cwd": str(tmp_path)}

    # Act
    output = run_hook("prompt", json.dumps(payload), rules, cwd=project)

    # Assert
    context = prompt_context(output)
    required, header, advice = context.partition(ADVICE_HEADER)
    assert header == ADVICE_HEADER
    assert "旧称" not in required
    assert "旧称 → 名称を使う" in advice


def test_a_hook_ignores_a_label_the_rules_file_does_not_have(
    tmp_path: Path, rules: Path, publication: dict[str, object]
) -> None:
    # Arrange
    directory = tmp_path / "notes"
    write_project(directory, KNOWN_AND_UNKNOWN_LEVELS)
    payload = {**publication, "cwd": str(directory)}

    # Act
    output = run_hook("pre-tool", json.dumps(payload), rules)

    # Assert
    assert "「旧称」" in publication_denial(output)


@pytest.mark.parametrize("content", MALFORMED_PROJECT_FILES)
def test_a_hook_uses_the_written_levels_when_the_project_file_is_malformed(
    tmp_path: Path, mixed_rules: Path, publication: dict[str, object], content: str
) -> None:
    # Arrange
    directory = tmp_path / "notes"
    write_project(directory, content)
    advisory = {**publication, "cwd": str(directory)}
    required = {
        **publication_payload(tmp_path / "required.md", "別称を使う。"),
        "cwd": str(directory),
    }

    # Act
    allowed = run_hook("pre-tool", json.dumps(advisory), mixed_rules)
    denied = run_hook("pre-tool", json.dumps(required), mixed_rules)

    # Assert
    assert allowed == ""
    assert "「別称」" in publication_denial(denied)


@pytest.mark.parametrize(
    "content", ["", "[levels]\n"], ids=["empty-file", "empty-levels"]
)
def test_an_empty_project_file_changes_nothing(
    project: Path,
    tmp_path: Path,
    mixed_rules: Path,
    publication: dict[str, object],
    content: str,
) -> None:
    # Arrange
    directory = project / "drafts"
    write_project(directory, content)
    advisory = {**publication, "cwd": str(directory)}
    required = {
        **publication_payload(tmp_path / "required.md", "別称を使う。"),
        "cwd": str(directory),
    }

    # Act
    allowed = run_hook("pre-tool", json.dumps(advisory), mixed_rules)
    denied = run_hook("pre-tool", json.dumps(required), mixed_rules)

    # Assert
    assert allowed == ""
    assert "「別称」" in publication_denial(denied)


def test_lint_reports_a_raised_rule_as_error_in_the_project(
    rules: Path, project: Path
) -> None:
    # Arrange
    text = "旧称を使う。"

    # Act
    result = run_cli(project, "lint", "--rules", str(rules), stdin=text)

    # Assert
    assert result.returncode == 1
    assert result.stderr == ""
    assert "-:1 [error] 「旧称」" in result.stdout
    assert "error 1 件、warn 0 件" in result.stdout


def test_lint_reports_the_rule_as_warn_outside_the_project(
    tmp_path: Path, rules: Path, project: Path
) -> None:
    # Arrange
    draft = project / "draft.md"
    draft.write_text("旧称を使う。", encoding="utf-8")

    # Act
    result = run_cli(tmp_path, "lint", "--rules", str(rules), str(draft))

    # Assert
    assert result.returncode == 0
    assert result.stderr == ""
    assert f"{draft}:1 [warn] 「旧称」" in result.stdout
    assert "error 0 件、warn 1 件" in result.stdout


def test_lint_ignores_a_label_the_rules_file_does_not_have(
    tmp_path: Path, rules: Path
) -> None:
    # Arrange
    directory = tmp_path / "notes"
    write_project(directory, KNOWN_AND_UNKNOWN_LEVELS)

    # Act
    result = run_cli(directory, "lint", "--rules", str(rules), stdin="旧称を使う。")

    # Assert
    assert result.returncode == 1
    assert result.stderr == ""
    assert "-:1 [error] 「旧称」" in result.stdout


@pytest.mark.parametrize("content", MALFORMED_PROJECT_FILES)
def test_lint_fails_when_the_project_file_is_malformed(
    tmp_path: Path, rules: Path, content: str
) -> None:
    # Arrange
    directory = tmp_path / "notes"
    path = write_project(directory, content)

    # Act
    result = run_cli(directory, "lint", "--rules", str(rules), stdin="旧称を使う。")

    # Assert
    assert result.returncode == 2
    assert result.stderr.startswith("akapen lint:")
    assert str(path) in result.stderr
    assert result.stdout == ""


def test_check_names_a_valid_project_file(tmp_path: Path, rules: Path) -> None:
    # Arrange
    directory = tmp_path / "notes"
    path = write_project(directory)

    # Act
    result = run_cli(directory, "check", "--rules", str(rules))

    # Assert
    assert result.returncode == 0
    assert result.stderr == ""
    (line,) = result.stdout.splitlines()
    assert str(path) in line


def test_check_rejects_a_project_label_the_rules_file_does_not_have(
    tmp_path: Path, rules: Path
) -> None:
    # Arrange
    directory = tmp_path / "notes"
    path = write_project(directory, KNOWN_AND_UNKNOWN_LEVELS)

    # Act
    result = run_cli(directory, "check", "--rules", str(rules))

    # Assert
    assert result.returncode == 1
    assert str(path) in result.stderr
    assert "unknown label" in result.stderr


@pytest.mark.parametrize("content", MALFORMED_PROJECT_FILES)
def test_check_rejects_a_malformed_project_file(
    tmp_path: Path, rules: Path, content: str
) -> None:
    # Arrange
    directory = tmp_path / "notes"
    path = write_project(directory, content)

    # Act
    result = run_cli(directory, "check", "--rules", str(rules))

    # Assert
    assert result.returncode == 1
    assert result.stderr.startswith("akapen check:")
    assert str(path) in result.stderr


def test_stats_keeps_the_level_written_on_the_rule(
    tmp_path: Path, rules: Path, project: Path
) -> None:
    # Arrange
    env = {
        "HOME": str(tmp_path),
        "AKAPEN_RULES": str(rules),
        CLAUDE: str(tmp_path / "projects"),
        CODEX: str(tmp_path / "sessions"),
        STATE: str(tmp_path / "state"),
    }
    transcript = Path(env[CLAUDE]) / "notes" / "chat.jsonl"
    write_transcript(transcript, claude("assistant", blocks("旧称を使う。")))

    # Act
    result = run_cli(project, "stats", "--json", "--now", NOW, env=env)

    # Assert
    assert result.returncode == 0, result.stderr
    (rule,) = json.loads(result.stdout)["rules"]
    assert rule["label"] == "旧称"
    assert rule["level"] == "warn"
    assert rule["counts"] == [1]


def test_the_rules_file_rejects_a_scope_table(tmp_path: Path) -> None:
    # Arrange
    scope = (
        f'[[scope]]\npath = "{tmp_path.as_posix()}"\nlevels = {{ "旧称" = "error" }}\n'
    )
    rules = write_rules(tmp_path, f"{WORD_RULE}\n{scope}")

    # Act
    result = run_cli(tmp_path, "check", "--rules", str(rules))

    # Assert
    assert result.returncode == 1
    assert "unknown top-level key(s) scope" in result.stderr
