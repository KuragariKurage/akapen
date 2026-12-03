from pathlib import Path

from support import TEMPLATE_MARKDOWN, TEMPLATE_RULES, invoke, isolated_env

from akapen.rules import load_rules
from akapen.templates import document_template, rules_template

SHIPPED_LIST_RULES = (
    ("1 項目に 3 文以上ある箇条書き", "error"),
    ("項目の長さが不ぞろいな箇条書き", "error"),
    ("一文に埋もれた 3 つ以上の列挙", "warn"),
)


def test_rules_template_is_readable_from_the_installed_package() -> None:
    # Arrange
    expected = TEMPLATE_RULES.read_text(encoding="utf-8")

    # Act
    template = rules_template()

    # Assert
    assert template == expected


def test_document_template_is_readable_from_the_installed_package() -> None:
    # Arrange
    expected = TEMPLATE_MARKDOWN.read_text(encoding="utf-8")

    # Act
    template = document_template()

    # Assert
    assert template == expected
    assert "<!-- generated:words -->" in template


def test_document_template_places_layout_guidance_before_the_usage_rules() -> None:
    # Arrange
    heading = "## 情報の関係と書き方"

    # Act
    guidance, marker, _ = document_template().partition("<!-- generated:usages -->")

    # Assert
    assert marker
    assert heading in guidance.splitlines()


def test_check_accepts_every_example_for_the_three_shipped_list_rules(
    tmp_path: Path,
) -> None:
    # Arrange
    env = isolated_env(tmp_path)
    examples = {
        rule.label
        for rule in load_rules(TEMPLATE_RULES).usages
        if rule.hits and rule.misses
    }

    # Act
    result = invoke(env, "check")

    # Assert
    assert result.returncode == 0, result.stdout + result.stderr
    assert all(label in examples for label, _ in SHIPPED_LIST_RULES)


def test_render_generates_all_three_shipped_list_rules_with_their_levels(
    tmp_path: Path,
) -> None:
    # Arrange
    env = isolated_env(tmp_path)
    path = tmp_path / "rules.md"
    before, start, rest = document_template().partition("<!-- generated:usages -->")
    _, end, after = rest.partition("<!-- /generated:usages -->")
    path.write_text(f"{before}{start}\n{end}{after}", encoding="utf-8")

    # Act
    result = invoke(env, "render", "--output", str(path))

    # Assert
    assert result.returncode == 0, result.stderr
    rendered = path.read_text(encoding="utf-8")
    for label, level in SHIPPED_LIST_RULES:
        assert f"| {level} | {label} |" in rendered
