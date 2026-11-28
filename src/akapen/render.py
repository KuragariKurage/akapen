"""Render the banned-word Markdown tables from the rules TOML."""

import re
import sys
from pathlib import Path

from akapen.rules import load_rules

TABLE_HEADERS = {
    "words": ("書かない語", "意味に合わせた書き方"),
    "usages": ("しない書き方", "代わりの書き方"),
}


class RenderError(ValueError):
    pass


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
    rule_set = load_rules(rules_path)
    groups = {"words": rule_set.words, "usages": rule_set.usages}
    for name, header in TABLE_HEADERS.items():
        rows = [(entry.label, entry.suggestion) for entry in groups[name]]
        markdown = replace_section(markdown, name, render_table(header, rows))
    return markdown


def render_file(rules_path: Path, output: Path, check: bool) -> int:
    try:
        current = output.read_text(encoding="utf-8")
        rendered = render(current, rules_path)
    except (OSError, ValueError) as error:
        print(f"akapen render: {error}", file=sys.stderr)
        return 2
    if rendered == current:
        return 0
    if check:
        print(f"akapen render: {output} is out of date", file=sys.stderr)
        return 1
    output.write_text(rendered, encoding="utf-8")
    return 0
