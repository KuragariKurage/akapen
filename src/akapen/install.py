"""Write the rule document and register akapen's hooks for Claude Code or Codex."""

import difflib
import json
import os
import re
import shutil
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from akapen.hook_config import merge_settings
from akapen.render import TABLE_HEADERS, render
from akapen.reports import atomic_write, reject_constant
from akapen.templates import document_template

# A bare name survives reinstalls; uvx would leave a cache path that later disappears.
AKAPEN_COMMAND = "akapen"
BLOCK_BEGIN = "<!-- akapen:begin -->"
BLOCK_END = "<!-- akapen:end -->"
MANAGED_BLOCK = re.compile(
    rf"{re.escape(BLOCK_BEGIN)}.*?{re.escape(BLOCK_END)}", re.DOTALL
)
RENDERED_MARKERS = tuple(f"<!-- generated:{name} -->" for name in TABLE_HEADERS)
CODEX_HOOKS_WARNING = (
    "akapen install: {config} に [features] hooks = true がありません。"
    "Codex で hook を有効にするには、この設定を自分で足してください。"
)


class InstallError(ValueError):
    pass


@dataclass(frozen=True)
class PlannedFile:
    path: Path
    current: str | None
    planned: str

    @property
    def changed(self) -> bool:
        return self.current != self.planned


def default_doc(agent: str) -> Path:
    if agent == "claude":
        return Path.home() / ".claude/rules/ja-banned-words.md"
    return Path.home() / ".codex/AGENTS.md"


def default_settings(agent: str) -> Path:
    if agent == "claude":
        return Path.home() / ".claude/settings.json"
    return Path.home() / ".codex/hooks.json"


def read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", newline="")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise InstallError(f"{path} を読めません: {error}") from error


def rendered_document(rules: Path) -> str:
    if not rules.is_file():
        raise InstallError(
            f"ルールファイル {rules} がありません。先に akapen init を実行してください。"
        )
    try:
        return render(document_template(), rules)
    except ValueError as error:
        raise InstallError(f"{rules} からルール文書を作れません: {error}") from error


def find_managed_block(text: str) -> re.Match[str] | None:
    begins, ends = text.count(BLOCK_BEGIN), text.count(BLOCK_END)
    if (begins, ends) == (0, 0):
        return None
    match = MANAGED_BLOCK.search(text)
    if (begins, ends) != (1, 1) or match is None:
        raise InstallError(
            f"{BLOCK_BEGIN} と {BLOCK_END} が 1 組になっていません。手で直してください。"
        )
    return match


def with_managed_block(text: str, document: str, match: re.Match[str] | None) -> str:
    block = f"{BLOCK_BEGIN}\n{document.rstrip(chr(10))}\n{BLOCK_END}"
    if not text:
        return f"{block}\n"
    if match is not None:
        return f"{text[: match.start()]}{block}{text[match.end() :]}"
    separator = "\n" if text.endswith("\n") else "\n\n"
    return f"{text}{separator}{block}\n"


def check_doc_ownership(
    agent: str, path: Path, text: str, match: re.Match[str] | None
) -> None:
    outside = (text,) if match is None else (text[: match.start()], text[match.end() :])
    if any(marker in part for part in outside for marker in RENDERED_MARKERS):
        reason = "akapen の管理ブロックの外に生成済みのルールがあります"
    elif agent == "claude" and match is None and text.strip():
        reason = "既存のルール文書に akapen の管理ブロックがありません"
    else:
        return
    raise InstallError(f"{path}: {reason}。変更していません。--force で上書きします。")


def planned_settings(
    path: Path, agent: str, doc: Path
) -> tuple[PlannedFile, dict[str, tuple[str, ...]]]:
    current = read_text(path)
    try:
        settings = (
            json.loads(current, parse_constant=reject_constant)
            if current and current.strip()
            else {}
        )
        merged, wrapped_events = merge_settings(
            settings, agent, AKAPEN_COMMAND, str(doc)
        )
    except (RecursionError, ValueError) as error:
        raise InstallError(f"{path} を更新できません: {error}") from error
    if current is not None and merged == settings:
        return PlannedFile(path, current, current), wrapped_events
    planned = json.dumps(merged, ensure_ascii=False, indent=2) + "\n"
    return PlannedFile(path, current, planned), wrapped_events


def plan(
    agent: str, rules: Path, doc: Path, settings: Path, force: bool
) -> tuple[tuple[PlannedFile, PlannedFile], dict[str, tuple[str, ...]]]:
    current_doc = read_text(doc)
    text = current_doc or ""
    match = find_managed_block(text)
    if not force:
        check_doc_ownership(agent, doc, text, match)
    if agent == "claude" and (force or not text.strip()):
        text, match = "", None
    planned_doc = with_managed_block(text, rendered_document(rules), match)
    settings_file, wrapped_events = planned_settings(settings, agent, doc)
    return (PlannedFile(doc, current_doc, planned_doc), settings_file), wrapped_events


def write_file(file: PlannedFile) -> None:
    file.path.parent.mkdir(parents=True, exist_ok=True)
    if file.current is not None:
        shutil.copy2(file.path, file.path.with_name(file.path.name + ".bak"))
    atomic_write(file.path, file.planned)


def show_diff(file: PlannedFile) -> None:
    diff = difflib.unified_diff(
        (file.current or "").splitlines(keepends=True),
        file.planned.splitlines(keepends=True),
        fromfile=f"{file.path} (現在)",
        tofile=f"{file.path} (install 後)",
    )
    sys.stdout.writelines(diff)


def codex_hooks_enabled(config: Path) -> bool:
    try:
        data = tomllib.loads(config.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False
    features = data.get("features")
    return isinstance(features, dict) and features.get("hooks") is True


def wrapper_doc_matches(value: str, doc: Path) -> bool:
    try:
        return Path(os.path.expandvars(value)).expanduser().absolute() == doc
    except RuntimeError:
        return False


def show_wrapped_hook(
    settings: Path, event: str, values: tuple[str, ...], doc: Path
) -> None:
    message = f"{settings} の {event} は既存の hook を使います。追加していません。"
    differing = tuple(
        value for value in dict.fromkeys(values) if not wrapper_doc_matches(value, doc)
    )
    if differing:
        old = ", ".join(differing)
        message += (
            f" 既存の hook は {old} を参照しています。今回のルール文書は {doc} です。"
        )
    print(message)


def install(
    agent: str,
    rules: Path,
    doc: Path | None,
    settings: Path | None,
    dry_run: bool,
    force: bool = False,
) -> int:
    doc_path = (doc or default_doc(agent)).expanduser().absolute()
    settings_path = (settings or default_settings(agent)).expanduser().absolute()
    try:
        files, wrapped_events = plan(agent, rules, doc_path, settings_path, force)
    except InstallError as error:
        print(f"akapen install: {error}", file=sys.stderr)
        return 1
    if agent == "codex" and not codex_hooks_enabled(Path.home() / ".codex/config.toml"):
        print(
            CODEX_HOOKS_WARNING.format(config=Path.home() / ".codex/config.toml"),
            file=sys.stderr,
        )
    for event, values in wrapped_events.items():
        show_wrapped_hook(settings_path, event, values, doc_path)
    for file in files:
        if not file.changed:
            print(f"変更なし: {file.path}")
        elif dry_run:
            show_diff(file)
        else:
            try:
                write_file(file)
            except OSError as error:
                print(
                    f"akapen install: {file.path} に書き込めません: {error}",
                    file=sys.stderr,
                )
                return 1
            print(f"更新しました: {file.path}")
    return 0
