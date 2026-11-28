"""Read the rules and rule-document templates shipped inside the package."""

from importlib.resources import files

RULES_TEMPLATE = "data/templates/rules.toml"
DOCUMENT_TEMPLATE = "data/templates/ja-banned-words.md"


def read_template(name: str) -> str:
    return files("akapen").joinpath(name).read_text(encoding="utf-8")


def rules_template() -> str:
    return read_template(RULES_TEMPLATE)


def document_template() -> str:
    return read_template(DOCUMENT_TEMPLATE)
