from pathlib import Path

import pytest

from akapen.paths import reports_dir, rules_path

PATH_ENV = (
    "AKAPEN_CONFIG_DIR",
    "AKAPEN_RULES",
    "AKAPEN_STATE_DIR",
    "XDG_CONFIG_HOME",
    "XDG_STATE_HOME",
)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in PATH_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def test_paths_default_to_the_home_config_and_state_directories(home: Path) -> None:
    # Arrange
    expected_rules = home / ".config/akapen/rules.toml"
    expected_reports = home / ".local/state/akapen/reports"

    # Act
    rules, reports = rules_path(), reports_dir()

    # Assert
    assert (rules, reports) == (expected_rules, expected_reports)


def test_paths_follow_the_xdg_base_directories(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "xdg-config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(home / "xdg-state"))

    # Act
    rules, reports = rules_path(), reports_dir()

    # Assert
    assert rules == home / "xdg-config/akapen/rules.toml"
    assert reports == home / "xdg-state/akapen/reports"


def test_akapen_variables_take_precedence_over_the_xdg_base_directories(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "xdg-config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(home / "xdg-state"))
    monkeypatch.setenv("AKAPEN_RULES", str(home / "custom/rules.toml"))
    monkeypatch.setenv("AKAPEN_STATE_DIR", str(home / "custom-state"))

    # Act
    rules, reports = rules_path(), reports_dir()

    # Assert
    assert rules == home / "custom/rules.toml"
    assert reports == home / "custom-state/reports"


def test_akapen_config_dir_moves_the_default_rules_file(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "xdg-config"))
    monkeypatch.setenv("AKAPEN_CONFIG_DIR", str(home / "akapen-config"))

    # Act
    rules = rules_path()

    # Assert
    assert rules == home / "akapen-config/rules.toml"
