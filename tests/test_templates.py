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


SHIPPED_SENTENCE_RULES = (
    ("100 字以上の文", "error"),
    ("60 字以上の文", "warn"),
    ("根拠のないぼかし", "warn"),
)


def test_check_accepts_every_example_for_the_three_shipped_sentence_rules(
    tmp_path: Path,
) -> None:
    # Arrange
    env = isolated_env(tmp_path)
    path = tmp_path / "rules.toml"
    path.write_text(rules_template(), encoding="utf-8")
    rule_set = load_rules(path)
    examples = sum(len(rule.hits) + len(rule.misses) for rule in rule_set.all)
    rules_with_examples = {
        (rule.label, rule.level)
        for rule in rule_set.usages
        if rule.hits and rule.misses
    }

    # Act
    result = invoke(env, "check", "--rules", str(path))

    # Assert
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stderr == ""
    assert result.stdout == (
        f"akapen check: {path} の {len(rule_set.all)} 件、例文 {examples} 件はすべて期待どおりです\n"
    )
    assert rules_with_examples.issuperset(SHIPPED_SENTENCE_RULES)


def test_render_generates_the_three_shipped_sentence_rules_with_their_levels(
    tmp_path: Path,
) -> None:
    # Arrange
    env = isolated_env(tmp_path)
    rules = tmp_path / "rules.toml"
    rules.write_text(rules_template(), encoding="utf-8")
    path = tmp_path / "rules.md"
    before, start, rest = document_template().partition("<!-- generated:usages -->")
    _, end, after = rest.partition("<!-- /generated:usages -->")
    path.write_text(f"{before}{start}\n{end}{after}", encoding="utf-8")

    # Act
    result = invoke(env, "render", "--rules", str(rules), "--output", str(path))

    # Assert
    assert result.returncode == 0, result.stderr
    rendered = path.read_text(encoding="utf-8")
    for label, level in SHIPPED_SENTENCE_RULES:
        assert f"| {level} | {label} |" in rendered


def test_document_template_places_sentence_guidance_after_the_writing_principles() -> (
    None
):
    # Arrange
    preceding = "## 書き方の原則"
    guidance = "## 文章の組み立て"

    # Act
    headings = [
        line for line in document_template().splitlines() if line.startswith("## ")
    ]

    # Assert
    assert headings[headings.index(preceding) + 1] == guidance


def test_document_template_mentions_lint_in_the_machine_check_section() -> None:
    # Arrange
    paragraph = (
        "ファイルや下書きを保存、送信する前に確認するときは、`akapen lint <ファイル>` を実行する。\n"
        "標準入力も読める。hook が検出しない `warn` も表示する。"
    )

    # Act
    _, _, rest = document_template().partition("## 機械チェック\n")
    section, _, _ = rest.partition("\n## ")
    before, lint_paragraph, _ = section.partition(paragraph)

    # Assert
    assert lint_paragraph == paragraph
    events = before.strip().rsplit("\n\n", maxsplit=1)[-1].splitlines()
    assert events and all(event.startswith("- ") for event in events)
