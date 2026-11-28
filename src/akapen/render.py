#!/usr/bin/env python3
"""Render the banned-word Markdown tables from the rules TOML."""

import argparse
import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

CLAUDE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_RULES = CLAUDE_DIR.parent / "dot_config/akapen/rules.toml"
DEFAULT_MARKDOWN = CLAUDE_DIR / "rules/ja-banned-words.md"
LOADER_PATH = CLAUDE_DIR / "hooks/ja_rules.py"
TABLE_HEADERS = {
    "words": ("書かない語", "意味に合わせた書き方"),
    "usages": ("しない書き方", "代わりの書き方"),
}


class RenderError(ValueError):
    pass


def load_loader() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ja_rules", LOADER_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load rules loader at {LOADER_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


def cell(text: str) -> str:
    return text.replace("|", r"\|")


def render_table(header: tuple[str, str], rows: list[tuple[str, str]]) -> str:
    lines = [f"| {header[0]} | {header[1]} |", "|---|---|"]
    lines.extend(f"| {cell(label)} | {cell(text)} |" for label, text in rows)
    return "\n".join(lines)


def replace_section(markdown: str, name: str, table: str) -> str:
    start, end = f"<!-- generated:{name} -->", f"<!-- /generated:{name} -->"
    section = re.compile(
        rf"^{re.escape(start)}\n.*?^{re.escape(end)}$", re.MULTILINE | re.DOTALL
    )
    if len(section.findall(markdown)) != 1:
        raise RenderError(f"expected exactly one {start} ... {end} section")
    return section.sub(lambda _: f"{start}\n{table}\n{end}", markdown)


def render(markdown: str, rules_path: Path) -> str:
    rule_set = load_loader().load_rules(rules_path)
    groups = {"words": rule_set.words, "usages": rule_set.usages}
    for name, header in TABLE_HEADERS.items():
        rows = [(entry.label, entry.suggestion) for entry in groups[name]]
        markdown = replace_section(markdown, name, render_table(header, rows))
    return markdown


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rules", type=Path, default=DEFAULT_RULES)
    parser.add_argument("--markdown", type=Path, default=DEFAULT_MARKDOWN)
    parser.add_argument(
        "--check", action="store_true", help="fail if the Markdown is out of date"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        current = args.markdown.read_text(encoding="utf-8")
        rendered = render(current, args.rules)
    except (OSError, ValueError) as error:
        print(f"ja_rules_render: {error}", file=sys.stderr)
        return 2
    if rendered == current:
        return 0
    if args.check:
        print(f"ja_rules_render: {args.markdown} is out of date", file=sys.stderr)
        return 1
    args.markdown.write_text(rendered, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
