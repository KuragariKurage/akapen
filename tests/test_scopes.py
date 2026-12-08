import json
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
ADVICE_HEADER = "修正を勧めるルール（元の文を残してもよい）"
PREVIOUS_HITS = "前回の返答で次の語を使った。"


def write_rules(directory: Path, scopes: str, rule: str = WORD_RULE) -> Path:
    path = directory / "rules.toml"
    path.write_text(f"{rule}\n{scopes}", encoding="utf-8")
    return path


def scope(path: Path | str, levels: str = '"旧称" = "error"') -> str:
    return f"[[scope]]\npath = {json.dumps(str(path))}\nlevels = {{ {levels} }}\n"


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


def check(rules: Path) -> subprocess.CompletedProcess[str]:
    return run_cli(rules.parent, "check", "--rules", str(rules))


def assert_scope_error(
    result: subprocess.CompletedProcess[str], entry: int, *details: str
) -> None:
    assert result.returncode == 1
    (line,) = result.stderr.splitlines()
    assert line.startswith(f"akapen check: scope[{entry}]")
    for detail in details:
        assert detail in line


def test_check_rejects_a_scope_that_names_an_unknown_label(tmp_path: Path) -> None:
    # Arrange
    rules = write_rules(tmp_path, scope(tmp_path, '"unknown label" = "error"'))

    # Act
    result = check(rules)

    # Assert
    assert_scope_error(result, 0, "unknown rule label", "unknown label")


def test_check_rejects_a_scope_level_other_than_error_and_warn(tmp_path: Path) -> None:
    # Arrange
    rules = write_rules(tmp_path, scope(tmp_path, '"旧称" = "off"'))

    # Act
    result = check(rules)

    # Assert
    assert_scope_error(result, 0, "旧称", "error", "warn")


def test_check_rejects_a_relative_scope_path(tmp_path: Path) -> None:
    # Arrange
    rules = write_rules(tmp_path, scope("writing/public-notes"))

    # Act
    result = check(rules)

    # Assert
    assert_scope_error(result, 0, "path", "absolute")


def test_check_rejects_a_scope_path_that_names_another_user_home(
    tmp_path: Path,
) -> None:
    # Arrange
    rules = write_rules(tmp_path, scope("~other/notes"))

    # Act
    result = check(rules)

    # Assert
    assert_scope_error(result, 0, "path", "absolute", "~/")


def test_check_rejects_two_scopes_for_one_path(tmp_path: Path) -> None:
    # Arrange
    rules = write_rules(tmp_path, scope(tmp_path) + scope(f"{tmp_path}/"))

    # Act
    result = check(rules)

    # Assert
    assert_scope_error(result, 1, "duplicate path", str(tmp_path))


def test_check_rejects_a_scope_without_levels(tmp_path: Path) -> None:
    # Arrange
    rules = write_rules(tmp_path, scope(tmp_path, ""))

    # Act
    result = check(rules)

    # Assert
    assert_scope_error(result, 0, "levels", "at least one")


@pytest.mark.parametrize("problem", ["unknown-key", "missing-path", "missing-levels"])
def test_check_rejects_a_scope_with_unknown_or_missing_keys(
    tmp_path: Path, problem: str
) -> None:
    # Arrange
    header, path, levels = scope(tmp_path).splitlines()
    entry, key, message = {
        "unknown-key": ((header, path, levels, "extra = true"), "extra", "unknown"),
        "missing-path": ((header, levels), "path", "missing"),
        "missing-levels": ((header, path), "levels", "missing"),
    }[problem]
    rules = write_rules(tmp_path, "\n".join(entry))

    # Act
    result = check(rules)

    # Assert
    assert_scope_error(result, 0, key, message)


def test_check_accepts_a_valid_scope(tmp_path: Path) -> None:
    # Arrange
    rules = write_rules(tmp_path, scope(tmp_path))

    # Act
    result = check(rules)

    # Assert
    assert result.returncode == 0
    assert result.stderr == ""


@pytest.fixture
def scoped_draft(tmp_path: Path) -> Path:
    draft = tmp_path / "public-notes" / "drafts"
    draft.mkdir(parents=True)
    return draft


@pytest.fixture
def scoped_rules(tmp_path: Path, scoped_draft: Path) -> Path:
    return write_rules(tmp_path, scope(scoped_draft.parent))


def publication() -> dict[str, object]:
    return {
        "tool_name": "Bash",
        "tool_input": {"command": "gh pr create --body '旧称を使う。'"},
    }


def assert_publication_denied(output: str) -> None:
    assert output
    decision = json.loads(output)["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny"
    assert "「旧称」" in decision["permissionDecisionReason"]


def prompt_context(output: str) -> str:
    assert output
    return json.loads(output)["hookSpecificOutput"]["additionalContext"]


def test_a_raised_rule_stops_publication_below_the_scope_path(
    scoped_rules: Path, scoped_draft: Path
) -> None:
    # Arrange
    cwd = f"{scoped_draft.parent}//drafts/../drafts/."
    payload = {**publication(), "cwd": cwd}

    # Act
    output = run_hook("pre-tool", json.dumps(payload), scoped_rules)

    # Assert
    assert_publication_denied(output)


def test_a_raised_rule_does_not_stop_publication_outside_the_scope(
    tmp_path: Path, scoped_rules: Path
) -> None:
    # Arrange
    payload = {**publication(), "cwd": str(tmp_path)}

    # Act
    output = run_hook("pre-tool", json.dumps(payload), scoped_rules)

    # Assert
    assert output == ""


def test_a_scope_applies_to_its_own_directory(
    scoped_rules: Path, scoped_draft: Path
) -> None:
    # Arrange
    payload = {**publication(), "cwd": str(scoped_draft.parent)}

    # Act
    output = run_hook("pre-tool", json.dumps(payload), scoped_rules)

    # Assert
    assert_publication_denied(output)


def test_a_scope_does_not_apply_to_a_sibling_with_the_same_prefix(
    tmp_path: Path, scoped_rules: Path, scoped_draft: Path
) -> None:
    # Arrange
    sibling = tmp_path / "public-notes-old"
    sibling.mkdir()
    payload = {**publication(), "cwd": str(sibling)}

    # Act
    output = run_hook("pre-tool", json.dumps(payload), scoped_rules, cwd=scoped_draft)

    # Assert
    assert output == ""


def test_a_lowered_rule_does_not_stop_publication_below_the_scope_path(
    tmp_path: Path, scoped_draft: Path
) -> None:
    # Arrange
    rules = write_rules(
        tmp_path,
        scope(scoped_draft.parent, '"旧称" = "warn"'),
        rule=WORD_RULE.replace('level = "warn"', 'level = "error"'),
    )
    payload = {**publication(), "cwd": str(scoped_draft)}

    # Act
    output = run_hook("pre-tool", json.dumps(payload), rules)

    # Assert
    assert output == ""


def test_the_longest_matching_scope_decides_the_level(
    tmp_path: Path, scoped_draft: Path
) -> None:
    # Arrange
    rules = write_rules(
        tmp_path, scope(scoped_draft) + scope(scoped_draft.parent, '"旧称" = "warn"')
    )
    payload = {**publication(), "cwd": str(scoped_draft)}

    # Act
    output = run_hook("pre-tool", json.dumps(payload), rules)

    # Assert
    assert_publication_denied(output)


def test_a_shorter_scope_still_sets_labels_the_longer_one_leaves_out(
    tmp_path: Path, scoped_draft: Path
) -> None:
    # Arrange
    rules = write_rules(
        tmp_path,
        scope(scoped_draft.parent) + scope(scoped_draft, '"別称" = "warn"'),
        rule=f"{WORD_RULE}\n{USAGE_RULE}",
    )
    payload = {
        "cwd": str(scoped_draft),
        "tool_name": "Bash",
        "tool_input": {"command": "gh pr create --body '旧称と別称を使う。'"},
    }

    # Act
    output = run_hook("pre-tool", json.dumps(payload), rules)

    # Assert
    assert_publication_denied(output)
    reason = json.loads(output)["hookSpecificOutput"]["permissionDecisionReason"]
    assert "「別称」" not in reason


def test_a_scope_path_with_a_tilde_applies_below_the_home_directory(
    tmp_path: Path, scoped_draft: Path
) -> None:
    # Arrange
    rules = write_rules(tmp_path, scope("~/public-notes"))
    payload = {**publication(), "cwd": str(scoped_draft)}

    # Act
    output = run_hook(
        "pre-tool", json.dumps(payload), rules, env={"HOME": str(tmp_path)}
    )

    # Assert
    assert_publication_denied(output)


def test_a_scope_path_of_a_bare_tilde_applies_below_the_home_directory(
    tmp_path: Path, scoped_draft: Path
) -> None:
    # Arrange
    rules = write_rules(tmp_path, scope("~"))
    env = {"HOME": str(tmp_path)}
    payload = {**publication(), "cwd": str(scoped_draft)}

    # Act
    result = run_cli(tmp_path, "check", "--rules", str(rules), env=env)
    output = run_hook("pre-tool", json.dumps(payload), rules, env=env)

    # Assert
    assert result.returncode == 0
    assert result.stderr == ""
    assert_publication_denied(output)


@pytest.mark.parametrize("cwd_field", [{}, {"cwd": ""}, {"cwd": 42}])
def test_the_process_working_directory_decides_without_cwd_in_the_payload(
    scoped_rules: Path, scoped_draft: Path, cwd_field: dict[str, object]
) -> None:
    # Arrange
    payload = {**publication(), **cwd_field}

    # Act
    output = run_hook("pre-tool", json.dumps(payload), scoped_rules, cwd=scoped_draft)

    # Assert
    assert_publication_denied(output)


def test_a_raised_rule_blocks_an_edit_below_the_scope_path(
    tmp_path: Path, scoped_rules: Path, scoped_draft: Path
) -> None:
    # Arrange
    path = tmp_path / "draft.md"
    text = "旧称を使う。"
    path.write_text(text, encoding="utf-8")
    payload = {
        "cwd": str(scoped_draft),
        "tool_name": "Write",
        "tool_input": {"file_path": str(path), "content": text},
    }

    # Act
    output = run_hook("post-edit", json.dumps(payload), scoped_rules)

    # Assert
    assert output
    response = json.loads(output)
    assert response["decision"] == "block"
    assert "「旧称」" in response["reason"]


def test_a_raised_rule_is_reported_at_the_next_prompt_below_the_scope_path(
    scoped_rules: Path, scoped_draft: Path
) -> None:
    # Arrange
    session = {"cwd": str(scoped_draft), "session_id": "draft"}
    response = {**session, "last_assistant_message": "旧称を使う。"}

    # Act
    stopped = run_hook("stop", json.dumps(response), scoped_rules)
    prompted = run_hook("prompt", json.dumps(session), scoped_rules)

    # Assert
    assert stopped == ""
    context = prompt_context(prompted)
    assert any(
        line.startswith(PREVIOUS_HITS) and "`旧称` → 名称を使う" in line
        for line in context.splitlines()
    )


def test_the_prompt_lists_a_raised_rule_as_required_below_the_scope_path(
    scoped_rules: Path, scoped_draft: Path
) -> None:
    # Arrange
    payload = {"cwd": str(scoped_draft)}

    # Act
    output = run_hook("prompt", json.dumps(payload), scoped_rules)

    # Assert
    context = prompt_context(output)
    assert context.splitlines()[0].endswith("旧称")
    assert "旧称 → 名称を使う" not in context


def test_the_prompt_lists_the_rule_as_advice_outside_the_scope(
    tmp_path: Path, scoped_rules: Path
) -> None:
    # Arrange
    payload = {"cwd": str(tmp_path)}

    # Act
    output = run_hook("prompt", json.dumps(payload), scoped_rules)

    # Assert
    context = prompt_context(output)
    required, header, advice = context.partition(ADVICE_HEADER)
    assert header == ADVICE_HEADER
    assert "旧称" not in required
    assert "旧称 → 名称を使う" in advice


def test_lint_reports_a_raised_rule_as_error_below_the_scope_path(
    scoped_rules: Path, scoped_draft: Path
) -> None:
    # Arrange
    text = "旧称を使う。"

    # Act
    result = run_cli(scoped_draft, "lint", "--rules", str(scoped_rules), stdin=text)

    # Assert
    assert result.returncode == 1
    assert result.stderr == ""
    assert "-:1 [error] 「旧称」" in result.stdout
    assert "error 1 件、warn 0 件" in result.stdout


def test_lint_reports_the_rule_as_warn_outside_the_scope(
    tmp_path: Path, scoped_rules: Path
) -> None:
    # Arrange
    text = "旧称を使う。"

    # Act
    result = run_cli(tmp_path, "lint", "--rules", str(scoped_rules), stdin=text)

    # Assert
    assert result.returncode == 0
    assert result.stderr == ""
    assert "-:1 [warn] 「旧称」" in result.stdout
    assert "error 0 件、warn 1 件" in result.stdout


def test_stats_keeps_the_level_written_on_the_rule(
    tmp_path: Path, scoped_rules: Path, scoped_draft: Path
) -> None:
    # Arrange
    env = {
        "HOME": str(tmp_path),
        "AKAPEN_RULES": str(scoped_rules),
        CLAUDE: str(tmp_path / "projects"),
        CODEX: str(tmp_path / "sessions"),
        STATE: str(tmp_path / "state"),
    }
    transcript = Path(env[CLAUDE]) / "notes" / "chat.jsonl"
    write_transcript(transcript, claude("assistant", blocks("旧称を使う。")))

    # Act
    result = run_cli(scoped_draft, "stats", "--json", "--now", NOW, env=env)

    # Assert
    assert result.returncode == 0, result.stderr
    (rule,) = json.loads(result.stdout)["rules"]
    assert rule["label"] == "旧称"
    assert rule["level"] == "warn"
    assert rule["counts"] == [1]
