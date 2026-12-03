"""Read Markdown list items and measure sentences and visible length."""

import re
from dataclasses import dataclass, replace

HTML_MARKUP = re.compile(
    r"<!--.*?(?:-->|\Z)"
    r"""|<(?:!|(?P<closing>/)?(?P<tag>[a-z][a-z0-9:_-]*)(?=[\s/>]))"""
    r"""(?:[^"'<>]|"[^"]*"|'[^']*')*>""",
    re.IGNORECASE | re.DOTALL,
)
URL_CHAR = r"""[^\s<>()\[\]{}"'`、。〈〉「」『』【】]"""
BARE_URL = (
    r"(?<![a-z0-9+.-])(?:[a-z][a-z0-9+.-]*://|www\.)"
    rf"(?:{URL_CHAR}|\({URL_CHAR}*\)|\[{URL_CHAR}*\])+"
)
RAW_HTML_END = {
    tag: re.compile(rf"</{tag}\s*>", re.IGNORECASE) for tag in ("script", "style")
}
QUOTED_LINE = r"^[^\S\n]*>[^\n]*"
FENCE_LINE = r"^[ \t]*(?P<fence>`{3,}(?![^\n]*`)|~{3,})[^\n]*"
INLINE_CODE = (
    r"(?<!`)(?P<ticks>`+)(?!`)"
    r"(?P<code>(?:[^\n]|\n(?![ \t]*(?:\n|>|`{3,}|~{3,})))*?)"
    r"(?<!`)(?P=ticks)(?!`)"
)
TAB_WIDTH = 4
INDENT = " \t"
LIST_MARKER = re.compile(
    r"[ \t]*(?P<marker>[-*+]|[0-9]+[.)])(?:[ \t]+|$)"
    r"(?:\[[ xX]\](?:[ \t]+|$))?"
)
BRACKET_PAIRS = {"）": "（", ")": "(", "」": "「", "』": "『"}
BRACKETS = re.compile("[（）()「」『』]")
SENTENCE_MARK = re.compile("[。？！?!]")
READER_MARKUP = re.compile(
    rf"{QUOTED_LINE}|{FENCE_LINE}|{INLINE_CODE}"
    r"|\[(?P<label>[^\[\]\n]*)\]\("
    rf"|{BARE_URL}|{HTML_MARKUP.pattern}",
    re.IGNORECASE | re.MULTILINE | re.DOTALL,
)
TARGET_MARK = re.compile(r"\\.|<[^<>\n]*>|[()]", re.DOTALL)


@dataclass(frozen=True)
class ListItem:
    line: int
    ordered: bool
    text: str
    visible: str


def opens_element(markup: re.Match[str]) -> bool:
    return markup["closing"] is None and not markup[0].endswith("/>")


def html_element_end(text: str, tag: str, offset: int) -> int:
    if tag in RAW_HTML_END:
        closing = RAW_HTML_END[tag].search(text, offset)
        return closing.end() if closing else len(text)

    depth = 1
    while markup := HTML_MARKUP.search(text, offset):
        current_tag = (markup["tag"] or "").lower()
        offset = markup.end()
        if current_tag == tag:
            if markup["closing"]:
                depth -= 1
                if depth == 0:
                    return offset
            elif opens_element(markup):
                depth += 1
        elif current_tag in RAW_HTML_END and opens_element(markup):
            offset = html_element_end(text, current_tag, offset)
    return len(text)


def ignored_end(text: str, markup: re.Match[str]) -> int:
    fence = markup["fence"]
    if fence:
        marker = re.escape(fence[0])
        closing_fence = re.compile(
            rf"^[ \t]*{marker}{{{len(fence)},}}[ \t]*$", re.MULTILINE
        )
        closing = closing_fence.search(text, markup.end())
        return closing.end() if closing else len(text)

    tag = (markup["tag"] or "").lower()
    if tag in {"script", "style", "pre", "code"} and opens_element(markup):
        return html_element_end(text, tag, markup.end())
    return markup.end()


def read_lists(source: str, masked: str) -> list[tuple[ListItem, ...]]:
    runs: list[list[ListItem]] = []
    active: list[tuple[int, list[ListItem]]] = []
    lines = zip(source.split("\n"), masked.split("\n"), strict=True)
    for number, (line, visible) in enumerate(lines, start=1):
        if not line.strip():
            continue
        start = len(line) - len(line.lstrip(INDENT))
        indent = len(line[:start].expandtabs(TAB_WIDTH))
        marker = LIST_MARKER.match(visible)
        while active and (
            indent < active[-1][0] or (indent == active[-1][0] and marker is None)
        ):
            active.pop()
        if marker is None:
            if active:
                items = active[-1][1]
                item = items[-1]
                items[-1] = replace(
                    item,
                    text=f"{item.text}\n{line[start:]}",
                    visible=f"{item.visible}\n{visible[start:]}",
                )
            continue
        ordered = marker["marker"][0].isdigit()
        if active and active[-1][0] == indent and active[-1][1][-1].ordered != ordered:
            active.pop()
        if not active or indent > active[-1][0]:
            runs.append([])
            active.append((indent, runs[-1]))
        offset = marker.end()
        active[-1][1].append(ListItem(number, ordered, line[offset:], visible[offset:]))
    return [tuple(items) for items in runs]


def bracket_spans(text: str) -> list[tuple[int, int]]:
    starts: dict[str, list[int]] = {opening: [] for opening in BRACKET_PAIRS.values()}
    spans: list[tuple[int, int]] = []
    for bracket in BRACKETS.finditer(text):
        if opening := BRACKET_PAIRS.get(bracket[0]):
            if starts[opening]:
                spans.append((starts[opening].pop(), bracket.end()))
        else:
            starts[bracket[0]].append(bracket.start())
    return sorted(spans)


def sentence_count(item: ListItem) -> int:
    parts: list[str] = []
    offset = 0
    for start, end in bracket_spans(item.visible):
        if start >= offset:
            parts.append(item.visible[offset : start + 1])
        offset = max(offset, end)
    parts.append(item.visible[offset:])
    text = "".join(parts)
    count = last = 0
    for mark in SENTENCE_MARK.finditer(text):
        count += 1
        last = mark.end()
    trailing = bool(text[last:].replace("\0", "").strip())
    if count or trailing:
        return count + trailing
    return int(reader_length(item) > 0)


def link_end(text: str, offset: int) -> int | None:
    depth = 1
    for mark in TARGET_MARK.finditer(text, offset):
        if mark[0] == "(":
            depth += 1
        elif mark[0] == ")":
            depth -= 1
            if depth == 0:
                return mark.end()
    return None


def reader_length(item: ListItem) -> int:
    parts: list[str] = []
    offset = 0
    while match := READER_MARKUP.search(item.text, offset):
        parts.append(item.text[offset : match.start()])
        offset = match.end()
        if match["code"] is not None:
            parts.append(match["code"])
        elif match["label"] is not None:
            end = link_end(item.text, offset)
            if end is None:
                parts.append(match[0])
            else:
                parts.append(match["label"])
                offset = end
        else:
            offset = ignored_end(item.text, match)
    parts.append(item.text[offset:])
    return sum(len(line.strip()) for line in "".join(parts).split("\n"))
