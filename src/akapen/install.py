"""Write the rule document and register akapen's hooks for Claude Code or Codex."""

import difflib
import json
import re
import shutil
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from akapen.hook_config import HookConfigError, managed_groups, merge_settings
from akapen.render import render
from akapen.reports import atomic_write, reject_constant
from akapen.templates import document_template

BLOCK_BEGIN = "<!-- akapen:begin -->"
BLOCK_END = "<!-- akapen:end -->"
MANAGED_BLOCK = re.compile(
    rf"{re.escape(BLOCK_BEGIN)}.*?{re.escape(BLOCK_END)}", re.DOTALL
)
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
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise InstallError(f"{path} を読めません: {error}") from error


def akapen_executable() -> str:
    found = shutil.which("akapen")
    return str(Path(found).absolute()) if found else "akapen"


def rendered_document(rules: Path) -> str:
    if not rules.is_file():
        raise InstallError(
            f"ルールファイル {rules} がありません。先に akapen init を実行してください。"
        )
    try:
        return render(document_template(), rules)
    except ValueError as error:
        raise InstallError(f"{rules} からルール文書を作れません: {error}") from error


def with_managed_block(current: str | None, document: str) -> str:
    block = f"{BLOCK_BEGIN}\n{document.rstrip(chr(10))}\n{BLOCK_END}"
    text = current or ""
    begins, ends = text.count(BLOCK_BEGIN), text.count(BLOCK_END)
    if (begins, ends) == (0, 0):
        separator = "" if not text else "\n" if text.endswith("\n") else "\n\n"
        return f"{text}{separator}{block}\n"
    if (begins, ends) != (1, 1) or not MANAGED_BLOCK.search(text):
        raise InstallError(
            f"{BLOCK_BEGIN} と {BLOCK_END} が 1 組になっていません。手で直してください。"
        )
    return MANAGED_BLOCK.sub(lambda _: block, text)


def planned_settings(path: Path, managed: dict[str, dict]) -> PlannedFile:
    current = read_text(path)
    try:
        settings = (
            json.loads(current, parse_constant=reject_constant)
            if current and current.strip()
            else {}
        )
        merged = merge_settings(settings, managed)
    except (RecursionError, ValueError) as error:
        raise InstallError(f"{path} を更新できません: {error}") from error
    return PlannedFile(
        path, current, json.dumps(merged, ensure_ascii=False, indent=2) + "\n"
    )


def plan(agent: str, rules: Path, doc: Path, settings: Path) -> list[PlannedFile]:
    document = rendered_document(rules)
    current_doc = read_text(doc)
    planned_doc = (
        document if agent == "claude" else with_managed_block(current_doc, document)
    )
    managed = managed_groups(agent, akapen_executable(), str(doc))
    return [
        PlannedFile(doc, current_doc, planned_doc),
        planned_settings(settings, managed),
    ]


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


def install(
    agent: str, rules: Path, doc: Path | None, settings: Path | None, dry_run: bool
) -> int:
    doc_path = (doc or default_doc(agent)).expanduser().absolute()
    settings_path = (settings or default_settings(agent)).expanduser().absolute()
    try:
        files = plan(agent, rules, doc_path, settings_path)
    except (InstallError, HookConfigError) as error:
        print(f"akapen install: {error}", file=sys.stderr)
        return 1
    if agent == "codex" and not codex_hooks_enabled(Path.home() / ".codex/config.toml"):
        print(
            CODEX_HOOKS_WARNING.format(config=Path.home() / ".codex/config.toml"),
            file=sys.stderr,
        )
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
