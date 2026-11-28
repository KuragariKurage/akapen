"""Find banned words in Markdown or HTML text while skipping code, quotes and URLs."""

import re
import unicodedata
from dataclasses import dataclass

from akapen.rules import Rule


@dataclass(frozen=True)
class Hit:
    line: int
    label: str
    matched: str
    excerpt: str


STANDALONE_NOUN = "standalone-noun"
MEASUREMENT_PREFIXES = (
    "計測の",
    "時間の",
    "通貨の",
    "長さの",
    "重さの",
    "サイズの",
    "数値の",
    "値の",
    "速度の",
    "容量の",
)
MEASUREMENT_UNIT = re.compile(
    r"[はがをにで]?\s*[（(]?(?:[a-zA-Z%µ]|ミリ秒|秒|分|時間|日|件|円|バイト|回|ピクセル)"
)
JAPANESE_QUOTES = re.compile("[「」『』]")
QUOTE_OPENERS = {"」": "「", "』": "『"}
MAX_QUOTE_LENGTH = 8

HTML_MARKUP = re.compile(
    r"<!--.*?(?:-->|\Z)"
    r"""|<(?:!|(?P<closing>/)?(?P<tag>[a-z][a-z0-9:_-]*)(?=[\s/>]))"""
    r"""(?:[^"'<>]|"[^"]*"|'[^']*')*>""",
    re.IGNORECASE | re.DOTALL,
)
URL_CHAR = r"""[^\s<>()\[\]{}"'`、。〈〉「」『』【】]"""
IGNORED_MARKUP = re.compile(
    r"^[^\S\n]*>[^\n]*"
    r"|^[ \t]*(?P<fence>`{3,}(?![^\n]*`)|~{3,})[^\n]*"
    r"|(?P<escaped>\\[\\`])"
    r"|(?<!`)(?P<ticks>`+)(?!`)"
    r"(?:[^\n]|\n(?![ \t]*(?:\n|>|`{3,}|~{3,})))*?"
    r"(?<!`)(?P=ticks)(?!`)"
    r"|(?<![a-z0-9+.-])(?:[a-z][a-z0-9+.-]*://|www\.)"
    rf"(?:{URL_CHAR}|\({URL_CHAR}*\)|\[{URL_CHAR}*\])+"
    rf"|{HTML_MARKUP.pattern}",
    re.IGNORECASE | re.MULTILINE | re.DOTALL,
)
RAW_HTML_END = {
    tag: re.compile(rf"</{tag}\s*>", re.IGNORECASE) for tag in ("script", "style")
}
NON_NEWLINE = re.compile(r"[^\n]")
VISIBLE_TEXT = re.compile(r"[^\x00]+")
EXCERPT_LENGTH = 40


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


def mask_markup(text: str) -> str:
    # Keep source offsets and newlines while preventing matches across hidden spans.
    chunks: list[str] = []
    offset = 0
    while markup := IGNORED_MARKUP.search(text, offset):
        end = ignored_end(text, markup)
        chunks.append(text[offset : markup.start()])
        span = text[markup.start() : end]
        chunks.append(span if markup["escaped"] else NON_NEWLINE.sub("\0", span))
        offset = end
    return "".join((*chunks, text[offset:]))


def mask_short_quotes(line: str) -> str:
    open_quotes: dict[str, list[int]] = {"「": [], "『": []}
    masked: list[str] | None = None
    for match in JAPANESE_QUOTES.finditer(line):
        quote = match[0]
        opener = QUOTE_OPENERS.get(quote)
        if opener is None:
            open_quotes[quote].append(match.end())
        elif openings := open_quotes[opener]:
            start = openings.pop()
            end = match.start()
            if end - start <= MAX_QUOTE_LENGTH:
                if masked is None:
                    masked = list(line)
                masked[start:end] = "\0" * (end - start)
    return "".join(masked) if masked is not None else line


def follows_compound_prefix(line: str, start: int) -> bool:
    index = start - 1
    if index >= 0 and line[index] == " ":
        index -= 1
    if index < 0:
        return False
    prefix = line[index]
    name = unicodedata.name(prefix, "")
    return (
        (prefix.isascii() and prefix.isalnum())
        or name.startswith(
            (
                "CJK UNIFIED IDEOGRAPH-",
                "CJK COMPATIBILITY IDEOGRAPH-",
                "KATAKANA LETTER",
                "KATAKANA ITERATION MARK",
                "HALFWIDTH KATAKANA LETTER",
            )
        )
        or prefix in "ーｰ"
    )


def is_excluded(rule_entry: Rule, line: str, start: int, end: int) -> bool:
    return any(
        line.find(word, max(0, start - len(word) + 1), end + len(word) - 1) >= 0
        for word in rule_entry.excludes
    ) or (
        rule_entry.filter == STANDALONE_NOUN
        and (
            follows_compound_prefix(line, start)
            or line.endswith(MEASUREMENT_PREFIXES, 0, start)
            or MEASUREMENT_UNIT.match(line, end) is not None
        )
    )


def line_hits(
    line: str, visible: str, number: int, rules: tuple[Rule, ...]
) -> list[Hit]:
    hits: list[tuple[int, Hit]] = []
    visible = mask_short_quotes(visible)
    for segment in VISIBLE_TEXT.finditer(visible):
        for rule_entry in rules:
            if rule_entry.pattern is None:
                continue
            for match in rule_entry.pattern.finditer(visible, *segment.span()):
                start, end = match.span()
                if is_excluded(rule_entry, line, start, end):
                    continue
                excerpt_start = max(0, start - (EXCERPT_LENGTH - (end - start)) // 2)
                excerpt = line[excerpt_start : excerpt_start + EXCERPT_LENGTH].strip()
                hits.append((start, Hit(number, rule_entry.label, match[0], excerpt)))
    return [hit for _, hit in sorted(hits, key=lambda entry: entry[0])]


def with_pattern(rules: tuple[Rule, ...]) -> tuple[Rule, ...]:
    return tuple(entry for entry in rules if entry.pattern is not None)


def find_hits(
    text: str,
    *,
    rules: tuple[Rule, ...],
    usage_rules: tuple[Rule, ...],
) -> list[Hit]:
    source = text.replace("\r\n", "\n").replace("\r", "\n")
    active_rules = (*rules, *usage_rules)
    return [
        hit
        for number, (line, visible) in enumerate(
            zip(source.split("\n"), mask_markup(source).split("\n"), strict=True),
            start=1,
        )
        for hit in line_hits(line, visible, number, active_rules)
    ]
