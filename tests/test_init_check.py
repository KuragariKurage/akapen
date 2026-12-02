import subprocess
from pathlib import Path

import pytest
from support import TEMPLATE_RULES, invoke, isolated_env

TEMPLATE_WORD = (
    '[[word]]\nlabel = "{label}"\npattern = "{pattern}"\nsuggestion = "別の語"\n'
    'hits = ["{hit}"]\nmisses = ["{miss}"]\n'
)


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    base = isolated_env(tmp_path)
    base.pop("AKAPEN_RULES")
    return {**base, "AKAPEN_CONFIG_DIR": str(tmp_path / "config" / "nested")}


def configured_rules(env: dict[str, str]) -> Path:
    return Path(env["AKAPEN_CONFIG_DIR"]) / "rules.toml"


def check(rules: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return invoke(env, "check", "--rules", str(rules))


def test_init_copies_the_template_to_the_rules_path_and_creates_parents(
    env: dict[str, str],
) -> None:
    # Arrange
    target = configured_rules(env)

    # Act
    result = invoke(env, "init")

    # Assert
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(target)
    assert target.read_text(encoding="utf-8") == TEMPLATE_RULES.read_text("utf-8")


def test_init_refuses_to_overwrite_an_existing_rules_file(
    env: dict[str, str],
) -> None:
    # Arrange
    target = configured_rules(env)
    target.parent.mkdir(parents=True)
    target.write_text("# my rules\n", encoding="utf-8")

    # Act
    result = invoke(env, "init")

    # Assert
    assert result.returncode == 1
    assert "--force" in result.stderr
    assert target.read_text(encoding="utf-8") == "# my rules\n"


def test_init_with_force_overwrites_an_existing_rules_file_with_the_template(
    env: dict[str, str],
) -> None:
    # Arrange
    target = configured_rules(env)
    target.parent.mkdir(parents=True)
    target.write_text("# my rules\n", encoding="utf-8")

    # Act
    result = invoke(env, "init", "--force")

    # Assert
    assert result.returncode == 0, result.stderr
    assert target.read_text(encoding="utf-8") == TEMPLATE_RULES.read_text("utf-8")


def test_check_passes_on_the_template_rules(env: dict[str, str]) -> None:
    # Arrange
    rules = TEMPLATE_RULES

    # Act
    result = check(rules, env)

    # Assert
    assert result.returncode == 0, result.stdout
    assert len(result.stdout.strip().splitlines()) == 1


@pytest.mark.parametrize("level", ["error", "warn"])
def test_check_fails_and_names_the_entry_when_a_hits_example_is_not_detected(
    level: str, env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    rules = tmp_path / "rules.toml"
    rules.write_text(
        TEMPLATE_WORD.format(
            label="束ねる", pattern="束ね", hit="設定をまとめる。", miss="花束"
        )
        + f'\nlevel = "{level}"\n',
        encoding="utf-8",
    )

    # Act
    result = check(rules, env)

    # Assert
    assert result.returncode == 1
    assert "束ねる" in result.stdout
    assert "設定をまとめる。" in result.stdout


def test_check_fails_and_names_the_entry_when_a_misses_example_is_detected(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    rules = tmp_path / "rules.toml"
    rules.write_text(
        TEMPLATE_WORD.format(
            label="束ねる", pattern="束", hit="設定を束ねる。", miss="花束を贈る。"
        ),
        encoding="utf-8",
    )

    # Act
    result = check(rules, env)

    # Assert
    assert result.returncode == 1
    assert "束ねる" in result.stdout
    assert "花束を贈る。" in result.stdout
    assert "設定を束ねる。" not in result.stdout


def test_check_fails_with_the_validation_message_on_a_duplicate_label(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    entry = TEMPLATE_WORD.format(
        label="束ねる", pattern="束ね", hit="設定を束ねる。", miss="花束"
    )
    rules = tmp_path / "rules.toml"
    rules.write_text(entry + "\n" + entry, encoding="utf-8")

    # Act
    result = check(rules, env)

    # Assert
    assert result.returncode == 1
    assert "duplicate label '束ねる'" in result.stderr
