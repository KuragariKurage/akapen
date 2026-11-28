import re
from pathlib import Path

from support import REPO

SKILL = REPO / "skills/akapen-review/SKILL.md"
LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")


def frontmatter(text: str) -> dict[str, str]:
    _, block, _ = text.split("---\n", 2)
    pairs = (line.split(": ", 1) for line in block.splitlines() if ": " in line)
    return {key: value for key, value in pairs}


def test_skill_frontmatter_names_akapen_review_with_a_description() -> None:
    # Arrange
    text = SKILL.read_text(encoding="utf-8")

    # Act
    fields = frontmatter(text)

    # Assert
    assert text.startswith("---\n")
    assert fields["name"] == "akapen-review"
    assert fields["description"].strip()


def test_every_relative_link_in_the_skill_points_to_an_existing_file() -> None:
    # Arrange
    text = SKILL.read_text(encoding="utf-8")

    # Act
    targets = [SKILL.parent / link for link in LINK.findall(text) if "://" not in link]

    # Assert
    assert targets
    assert all(Path(target).is_file() for target in targets), targets
