import subprocess
from pathlib import Path

from support import AKAPEN

WORD_RULE = """[[word]]
label = "旧称"
pattern = "旧称"
suggestion = "名称を使う"
hits = ["旧称を使う。"]
misses = ["名称を使う。"]
level = "warn"
"""


def write_rules(directory: Path, rule: str = WORD_RULE) -> Path:
    path = directory / "rules.toml"
    path.write_text(rule, encoding="utf-8")
    return path


def run_cli(
    cwd: Path,
    *args: str,
    stdin: str = "",
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*AKAPEN, *args],
        cwd=cwd,
        env=env,
        input=stdin,
        capture_output=True,
        check=False,
        text=True,
        encoding="utf-8",
        timeout=10,
    )


def test_the_rules_file_rejects_a_scope_table(tmp_path: Path) -> None:
    # Arrange
    scope = (
        f'[[scope]]\npath = "{tmp_path.as_posix()}"\nlevels = {{ "旧称" = "error" }}\n'
    )
    rules = write_rules(tmp_path, f"{WORD_RULE}\n{scope}")

    # Act
    result = run_cli(tmp_path, "check", "--rules", str(rules))

    # Assert
    assert result.returncode == 1
    assert "unknown top-level key(s) scope" in result.stderr
