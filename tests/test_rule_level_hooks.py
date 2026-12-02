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
