"""Read the rule levels from the nearest project file."""

import os
import tomllib
from pathlib import Path
from typing import Literal

from akapen.rules import RulesError

PROJECT_FILE = Path(".akapen/rules.toml")
type Level = Literal["error", "warn"]


def read_levels(path: Path) -> dict[str, Level]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise RulesError(f"cannot read project file {path}: {error}") from error
    except tomllib.TOMLDecodeError as error:
        raise RulesError(f"invalid TOML in {path}: {error}") from error

    if unknown := sorted(data.keys() - {"levels"}):
        raise RulesError(f"{path}: unknown top-level key(s) {', '.join(unknown)}")
    levels = data.get("levels", {})
    if not isinstance(levels, dict):
        raise RulesError(f"{path}: 'levels' must be a table")
    for label, level in levels.items():
        if level not in ("error", "warn"):
            raise RulesError(f"{path}: level for {label!r} must be 'error' or 'warn'")
    return levels


def load_project_levels(directory: str | Path) -> tuple[Path, dict[str, Level]] | None:
    cwd = Path(os.path.abspath(directory))
    for parent in (cwd, *cwd.parents):
        path = parent / PROJECT_FILE
        try:
            path.lstat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as error:
            raise RulesError(f"cannot access project file {path}: {error}") from error
        return path, read_levels(path)
    return None
