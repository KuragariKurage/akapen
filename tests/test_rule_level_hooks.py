import json
from pathlib import Path

import pytest
from support import run_hook


@pytest.fixture
def mixed_levels(tmp_path: Path) -> Path:
    path = tmp_path / "rules.toml"
    path.write_text(
        '[[word]]\nlabel="required"\npattern="required"\nhits=["required"]\nsuggestion="replace"\n'
        '[[word]]\nlabel="advisory"\npattern="advisory"\nhits=["advisory"]\nsuggestion="retain dates"\nlevel="warn"\n'
        '[[usage]]\nlabel="style"\nsuggestion="consider context"\nlevel="warn"\n',
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize(
    ("mode", "tool", "fields"),
    [
        ("post-edit", "Write", {"file_path": "a.md", "content": "{}"}),
        (
            "post-edit",
            "apply_patch",
            {"command": "*** Begin Patch\n*** Add File: a.md\n+{}\n*** End Patch"},
        ),
        ("pre-tool", "Bash", {"command": 'gh pr create -b "{}"'}),
        ("pre-tool", "mcp__linear__save_issue", {"description": "{}"}),
    ],
)
def test_only_required_corrections_interrupt_edit_or_publication(
    mixed_levels: Path, mode: str, tool: str, fields: dict[str, str]
) -> None:
    # Arrange
    def attempt(text: str) -> str:
        inputs = {name: value.format(text) for name, value in fields.items()}
        payload = {"tool_name": tool, "tool_input": inputs}
        return run_hook(mode, json.dumps(payload), mixed_levels)

    # Act
    first = attempt("advisory")
    mixed = attempt("required advisory")
    corrected = attempt("advisory")

    # Assert
    response = json.loads(mixed)
    if mode == "post-edit":
        assert response["decision"] == "block"
        reason = response["reason"]
    else:
        decision = response["hookSpecificOutput"]
        assert decision["permissionDecision"] == "deny"
        reason = decision["permissionDecisionReason"]
    assert "「required」" in reason
    assert "retain dates" not in reason
    assert first == corrected == ""


@pytest.mark.parametrize("reclassified", [False, True])
def test_prompt_separates_advice_from_previous_required_matches(
    mixed_levels: Path, reclassified: bool
) -> None:
    # Arrange
    session = {"session_id": "levels"}
    original = mixed_levels.read_text()
    if reclassified:
        mixed_levels.write_text(original.replace('level="warn"', 'level="error"'))
    response = {**session, "last_assistant_message": "advisory required"}
    assert run_hook("stop", json.dumps(response), mixed_levels) == ""
    mixed_levels.write_text(original)

    # Act
    first, second = [
        json.loads(
            run_hook("prompt", json.dumps(session), mixed_levels, doc="rules.md")
        )["hookSpecificOutput"]["additionalContext"]
        for _ in range(2)
    ]

    # Assert
    assert "advisory → retain dates" in second
    assert "style → consider context" in second
    assert second.splitlines()[0].endswith("required")
    assert "rules.md" in second
    assert first.removeprefix(second).strip().endswith("`required` → replace")
    assert "advisory" not in first.removeprefix(second)
    assert "前回の返答" not in second


def test_warn_structure_rule_is_listed_at_prompt_and_silent_on_edit_and_publication(
    tmp_path: Path,
) -> None:
    # Arrange
    rules = tmp_path / "rules.toml"
    rules.write_text(
        '[[usage]]\nlabel = "Long list item"\nlevel = "warn"\n'
        'check = "list-item-sentences"\nthreshold = 3\n'
        'suggestion = "Use shorter items"\nhits = ["- A。B。C。"]\n',
        encoding="utf-8",
    )
    text = "- A。B。C。"
    edit = {"tool_name": "Write", "tool_input": {"file_path": "a.md", "content": text}}
    publication = {
        "tool_name": "Bash",
        "tool_input": {"command": f"gh pr create --body 'Notes\n\n{text}\n'"},
    }
    session = {"session_id": "advisory"}
    response = {**session, "last_assistant_message": text}

    # Act
    edited = run_hook("post-edit", json.dumps(edit), rules)
    published = run_hook("pre-tool", json.dumps(publication), rules)
    stopped = run_hook("stop", json.dumps(response), rules)
    prompt = json.loads(run_hook("prompt", json.dumps(session), rules))

    # Assert
    context = prompt["hookSpecificOutput"]["additionalContext"]
    assert "Long list item → Use shorter items" in context
    assert "前回の返答" not in context
    assert edited == published == stopped == ""


def run_tool_hook(mode: str, name: str, fields: dict[str, str], rules: Path) -> str:
    payload = {"tool_name": name, "tool_input": fields}
    return run_hook(mode, json.dumps(payload), rules)


@pytest.fixture
def structure_rules(mixed_levels: Path) -> Path:
    path = mixed_levels
    uneven_example = f"- {'A' * 25}\n- {'B' * 100}"
    path.write_text(
        path.read_text(encoding="utf-8")
        + f"""
[[usage]]
label = "Long list item"
check = "list-item-sentences"
threshold = 3
suggestion = "Use shorter items"
reason_pattern = "ので、"
reason_suggestion = "Explain the reason in a paragraph"
hits = ["- A。B。C。"]

[[usage]]
label = "Uneven list"
check = "list-length-ratio"
threshold = 4
min_length = 100
suggestion = "Use items of similar length"
hits = ['''{uneven_example}''']
""",
        encoding="utf-8",
    )
    return path


def test_edit_reports_three_sentences_at_the_item_line_with_the_default_suggestion(
    structure_rules: Path,
) -> None:
    # Arrange
    item = "予定を決める。全員に知らせる。返事を待つ。"
    edit = {"file_path": "notes.md", "content": f"Notes\n\n- {item}"}

    # Act
    output = run_tool_hook("post-edit", "Write", edit, structure_rules)

    # Assert
    assert json.loads(output)["decision"] == "block"
    assert json.loads(output)["reason"].splitlines() == [
        "修正が必要な箇所があります。各行の → に続く説明に従って書き直してください。",
        f"- 「3 文」 L3: {item} → Use shorter items",
    ]


def test_edit_reports_the_reason_suggestion_when_the_item_contains_a_reason_marker(
    structure_rules: Path,
) -> None:
    # Arrange
    item = "急ぐので、先に送る。返事を待つ。明日まとめる。"
    edit = {"file_path": "notes.md", "content": f"- {item}"}

    # Act
    output = run_tool_hook("post-edit", "Write", edit, structure_rules)

    # Assert
    assert json.loads(output)["decision"] == "block"
    assert json.loads(output)["reason"].splitlines() == [
        "修正が必要な箇所があります。各行の → に続く説明に従って書き直してください。",
        f"- 「3 文」 L1: {item} → Explain the reason in a paragraph",
    ]


@pytest.mark.parametrize(
    ("prefix", "line"),
    [
        pytest.param("Notes\n\n", 3, id="list_after_intro"),
        pytest.param("", 1, id="list_at_start"),
    ],
)
def test_publication_with_a_structure_report_and_a_banned_word_is_denied_with_both(
    structure_rules: Path, prefix: str, line: int
) -> None:
    # Arrange
    body = f"{prefix}- The required field is set。全員に知らせる。返事を待つ。"
    command = {"command": f"gh pr create --body '{body}'"}

    # Act
    output = run_tool_hook("pre-tool", "Bash", command, structure_rules)

    # Assert
    decision = json.loads(output)["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny"
    reason = decision["permissionDecisionReason"]
    assert f"「required」 L{line}:" in reason
    assert f"「3 文」 L{line}:" in reason


def test_publication_of_a_two_sentence_item_ignores_the_shell_closing_quote(
    structure_rules: Path,
) -> None:
    # Arrange
    command = {"command": "gh pr create --body='Notes\n\n- A。B。'"}

    # Act
    output = run_tool_hook("pre-tool", "Bash", command, structure_rules)

    # Assert
    assert output == ""


def test_stop_with_a_three_sentence_item_reminds_once_on_the_next_prompt(
    structure_rules: Path,
) -> None:
    # Arrange
    session = {"session_id": "structure"}
    response = {**session, "last_assistant_message": "- A。B。C。"}

    # Act
    stopped = run_hook("stop", json.dumps(response), structure_rules)
    first, second = [
        json.loads(run_hook("prompt", json.dumps(session), structure_rules))[
            "hookSpecificOutput"
        ]["additionalContext"]
        for _ in range(2)
    ]

    # Assert
    assert stopped == ""
    assert (
        first.removeprefix(second)
        .strip()
        .endswith("`Long list item` → Use shorter items")
    )
    assert "前回の返答" not in second


@pytest.mark.parametrize(
    "boundary",
    [
        pytest.param(" \n Notes\n \n", id="context_lines"),
        pytest.param("-Remove this line\n", id="removed_line"),
        pytest.param("@@ Second list\n", id="hunk_header"),
    ],
)
def test_patch_additions_in_separate_runs_do_not_form_an_uneven_list(
    structure_rules: Path, boundary: str
) -> None:
    # Arrange
    patch = (
        "*** Begin Patch\n*** Update File: notes.md\n@@\n"
        f"+- {'A' * 25}\n{boundary}+- {'B' * 100}\n*** End Patch"
    )

    # Act
    output = run_tool_hook(
        "post-edit", "apply_patch", {"command": patch}, structure_rules
    )

    # Assert
    assert output == ""


def test_patch_adding_an_entire_uneven_list_in_one_run_reports_it(
    structure_rules: Path,
) -> None:
    # Arrange
    patch = (
        "*** Begin Patch\n*** Update File: notes.md\n@@\n Existing text\n"
        f"+- {'A' * 25}\n+- {'B' * 100}\n*** End Patch"
    )

    # Act
    output = run_tool_hook(
        "post-edit", "apply_patch", {"command": patch}, structure_rules
    )

    # Assert
    assert json.loads(output)["decision"] == "block"
    assert "「4.0 倍」 L2:" in json.loads(output)["reason"]
