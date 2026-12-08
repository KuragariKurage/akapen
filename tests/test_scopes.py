import json
import subprocess
from pathlib import Path

import pytest
from support import AKAPEN

WORD_RULE = """[[word]]
label = "旧称"
pattern = "旧称"
suggestion = "名称を使う"
hits = ["旧称を使う。"]
misses = ["名称を使う。"]
level = "warn"
"""


def write_rules(directory: Path, scopes: str, rule: str = WORD_RULE) -> Path:
    path = directory / "rules.toml"
    path.write_text(f"{rule}\n{scopes}", encoding="utf-8")
    return path


def scope(path: Path | str, levels: str = '"旧称" = "error"') -> str:
    return f"[[scope]]\npath = {json.dumps(str(path))}\nlevels = {{ {levels} }}\n"


def check(rules: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*AKAPEN, "check", "--rules", str(rules)],
        cwd=rules.parent,
        capture_output=True,
        check=False,
        text=True,
        encoding="utf-8",
        timeout=10,
    )


def assert_scope_error(
    result: subprocess.CompletedProcess[str], entry: int, *details: str
) -> None:
    assert result.returncode == 1
    (line,) = result.stderr.splitlines()
    assert line.startswith(f"akapen check: scope[{entry}]")
    for detail in details:
        assert detail in line


def test_check_rejects_a_scope_that_names_an_unknown_label(tmp_path: Path) -> None:
    # Arrange
    rules = write_rules(tmp_path, scope(tmp_path, '"unknown label" = "error"'))

    # Act
    result = check(rules)

    # Assert
    assert_scope_error(result, 0, "unknown rule label", "unknown label")


def test_check_rejects_a_scope_level_other_than_error_and_warn(tmp_path: Path) -> None:
    # Arrange
    rules = write_rules(tmp_path, scope(tmp_path, '"旧称" = "off"'))

    # Act
    result = check(rules)

    # Assert
    assert_scope_error(result, 0, "旧称", "error", "warn")


def test_check_rejects_a_relative_scope_path(tmp_path: Path) -> None:
    # Arrange
    rules = write_rules(tmp_path, scope("writing/public-notes"))

    # Act
    result = check(rules)

    # Assert
    assert_scope_error(result, 0, "path", "absolute")


def test_check_rejects_two_scopes_for_one_path(tmp_path: Path) -> None:
    # Arrange
    rules = write_rules(tmp_path, scope(tmp_path) + scope(f"{tmp_path}/"))

    # Act
    result = check(rules)

    # Assert
    assert_scope_error(result, 1, "duplicate path", str(tmp_path))


def test_check_rejects_a_scope_without_levels(tmp_path: Path) -> None:
    # Arrange
    rules = write_rules(tmp_path, scope(tmp_path, ""))

    # Act
    result = check(rules)

    # Assert
    assert_scope_error(result, 0, "levels", "at least one")


@pytest.mark.parametrize("problem", ["unknown-key", "missing-path", "missing-levels"])
def test_check_rejects_a_scope_with_unknown_or_missing_keys(
    tmp_path: Path, problem: str
) -> None:
    # Arrange
    header, path, levels = scope(tmp_path).splitlines()
    entry, key, message = {
        "unknown-key": ((header, path, levels, "extra = true"), "extra", "unknown"),
        "missing-path": ((header, levels), "path", "missing"),
        "missing-levels": ((header, path), "levels", "missing"),
    }[problem]
    rules = write_rules(tmp_path, "\n".join(entry))

    # Act
    result = check(rules)

    # Assert
    assert_scope_error(result, 0, key, message)


def test_check_accepts_a_valid_scope(tmp_path: Path) -> None:
    # Arrange
    rules = write_rules(tmp_path, scope(tmp_path))

    # Act
    result = check(rules)

    # Assert
    assert result.returncode == 0
    assert result.stderr == ""
