"""Read and measure Japanese sentences in Markdown prose."""

import re
from collections.abc import Iterator
from dataclasses import dataclass

from akapen.lists import LIST_MARKER, SENTENCE_END, bracket_spans, visible_length
from akapen.markup import JAPANESE

HEADING = re.compile(r"^[ \t]*#{1,6} ")


@dataclass(frozen=True)
class Sentence:
    line: int
    text: str
    visible: str


def sentence_spans(visible: str, offset: int) -> Iterator[tuple[int, int]]:
    brackets = iter(bracket_spans(visible))
    bracket = next(brackets, None)
    for mark in SENTENCE_END.finditer(visible, offset):
        start = mark.start()
        while bracket is not None and bracket[1] <= start:
            bracket = next(brackets, None)
        if bracket is not None and bracket[0] <= start:
            continue
        yield offset, start
        offset = mark.end()
    yield offset, len(visible)


def line_sentences(line: str, visible: str, number: int) -> Iterator[Sentence]:
    if HEADING.match(visible) or visible.lstrip(" \t\0").startswith("|"):
        return
    marker = LIST_MARKER.match(visible)
    offset = marker.end() if marker is not None else 0
    for start, end in sentence_spans(visible, offset):
        span = line[start:end]
        trimmed_start = start + len(span) - len(span.lstrip())
        trimmed_end = start + len(span.rstrip())
        prose = visible[trimmed_start:trimmed_end]
        if JAPANESE.search(prose):
            yield Sentence(number, line[trimmed_start:trimmed_end], prose)


def read_sentences(source: str, masked: str) -> list[Sentence]:
    return [
        sentence
        for number, (line, visible) in enumerate(
            zip(source.split("\n"), masked.split("\n"), strict=True), start=1
        )
        for sentence in line_sentences(line, visible, number)
    ]


def sentence_length(sentence: Sentence) -> int:
    return visible_length(sentence.text)
