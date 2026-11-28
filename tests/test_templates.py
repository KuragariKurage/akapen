from support import TEMPLATE_MARKDOWN, TEMPLATE_RULES

from akapen.templates import document_template, rules_template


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
