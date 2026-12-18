import re
from pathlib import Path

import pytest
from support import REPO

SKILLS = REPO / "skills"
LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")


def frontmatter(text: str) -> dict[str, str]:
    _, block, _ = text.split("---\n", 2)
    pairs = (line.split(": ", 1) for line in block.splitlines() if ": " in line)
    return {key: value for key, value in pairs}


@pytest.mark.parametrize("name", ["akapen-review", "akapen-polish", "akapen-sync"])
def test_skill_frontmatter_names_the_skill_with_a_description(name: str) -> None:
    # Arrange
    text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")

    # Act
    fields = frontmatter(text)

    # Assert
    assert text.startswith("---\n")
    assert fields["name"] == name
    assert fields["description"].strip()


@pytest.mark.parametrize("name", ["akapen-review", "akapen-sync"])
def test_every_relative_link_in_the_skill_points_to_an_existing_file(name: str) -> None:
    # Arrange
    skill = SKILLS / name / "SKILL.md"
    text = skill.read_text(encoding="utf-8")

    # Act
    targets = [skill.parent / link for link in LINK.findall(text) if "://" not in link]

    # Assert
    assert targets
    assert all(Path(target).is_file() for target in targets), targets
