"""Report wording and list structure issues in document text."""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass

from akapen.lists import (
    BARE_URL,
    HTML_MARKUP,
    ListItem,
    read_lists,
    reader_length,
    sentence_count,
)
from akapen.rules import Rule


@dataclass(frozen=True)
class Hit:
    line: int
    label: str
    matched: str
    excerpt: str
    advice: str | None = None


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

IGNORED_MARKUP = re.compile(
    r"^[^\S\n]*>[^\n]*"
    r"|^[ \t]*(?P<fence>`{3,}(?![^\n]*`)|~{3,})[^\n]*"
    r"|(?P<escaped>\\[\\`])"
    r"|(?<!`)(?P<ticks>`+)(?!`)"
    r"(?:[^\n]|\n(?![ \t]*(?:\n|>|`{3,}|~{3,})))*?"
    r"(?<!`)(?P=ticks)(?!`)"
    rf"|{BARE_URL}"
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


def detecting(rules: tuple[Rule, ...]) -> tuple[Rule, ...]:
    return tuple(entry for entry in rules if entry.detects)


def structure_hit(rule: Rule, item: ListItem, matched: str) -> Hit:
    advice = None
    if rule.reason_pattern is not None and rule.reason_pattern.search(item.visible):
        advice = rule.reason_suggestion
    return Hit(item.line, rule.label, matched, item.text[:EXCERPT_LENGTH], advice)


def ratio_hit(items: tuple[ListItem, ...], rule: Rule, threshold: float) -> Hit | None:
    lengths = tuple(
        (item, length) for item in items if (length := reader_length(item)) > 0
    )
    if len(lengths) < 2:
        return None
    longest_item, longest = max(lengths, key=lambda pair: pair[1])
    if longest < rule.min_length:
        return None
    shortest = min(length for _, length in lengths)
    ratio = longest / shortest
    if ratio < threshold:
        return None
    return structure_hit(rule, longest_item, f"{ratio:.1f} 倍")


def list_hits(items: tuple[ListItem, ...], rule: Rule) -> Iterator[Hit]:
    if (threshold := rule.threshold) is None:
        return
    if rule.check == "list-item-sentences":
        for item in items:
            if (count := sentence_count(item)) >= threshold:
                yield structure_hit(rule, item, f"{count} 文")
    elif rule.check == "list-length-ratio" and (
        hit := ratio_hit(items, rule, threshold)
    ):
        yield hit


def find_hits(
    text: str,
    *,
    rules: tuple[Rule, ...],
    usage_rules: tuple[Rule, ...],
) -> list[Hit]:
    source = text.replace("\r\n", "\n").replace("\r", "\n")
    masked = mask_markup(source)
    active_rules = (*rules, *usage_rules)
    hits = [
        hit
        for number, (line, visible) in enumerate(
            zip(source.split("\n"), masked.split("\n"), strict=True),
            start=1,
        )
        for hit in line_hits(line, visible, number, active_rules)
    ]
    checks = tuple(rule for rule in usage_rules if rule.check is not None)
    if not checks:
        return hits
    hits.extend(
        hit
        for items in read_lists(source, masked)
        for rule in checks
        for hit in list_hits(items, rule)
    )
    return sorted(hits, key=lambda hit: hit.line)
