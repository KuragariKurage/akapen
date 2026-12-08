"""Collect complaints and Japanese reply samples from Claude Code and Codex transcripts."""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import chain
from pathlib import Path
from typing import Any

from akapen.markup import JAPANESE as JAPANESE
from akapen.paths import claude_projects, codex_sessions
from akapen.rules import label_words, load_rules

JUDGE_MARKER = "<!-- ja-words-judge -->"
SAMPLE_LIMIT = 120_000
FLAG_LIMIT = 1_500
FLAG_TEXT_LIMIT = 400
CONTEXT_LIMIT = 600
CODEX_FIRST_USER_LIMIT = 3_000

COMPLAINT = re.compile(
    r"(?:って|とは)\s*(?:なに|何|なんや|なんだ|なんですか|どういう意味)"
    r"|ピンと\s*こない|キモ[いっ]|きも[いっ]|意味不|物騒な表現"
    r"|(?:わか|分か)り(?:づらい|にくい)|何を指して(?:る|いる)|呼び方|表現"
)
QUOTE_LINE = re.compile(r"^[ \t]*>.*$", re.MULTILINE)
SHORT_QUESTION = re.compile(
    r"[?？]$|(?:どういう意味|意味は|って何|ってなに|何これ|なにこれ)$"
)
QUOTED_WORD = re.compile(r'[「『“"`](?P<word>[^」』”"`\n]{1,100})[」』”"`]')
CODE_FENCE = re.compile(
    r"^[ \t]*(?P<fence>`{3,}|~{3,})[^\n]*\n.*?"
    r"(?:^[ \t]*(?P=fence)[`~]*[ \t]*(?:\n|$)|\Z)",
    re.MULTILINE | re.DOTALL,
)
INLINE_CODE = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)", re.DOTALL)
URL = re.compile(r"https?://[^\s<>()[\]「」『』、。！？]+", re.IGNORECASE)


@dataclass(frozen=True)
class Message:
    ts: str
    when: datetime
    role: str
    text: str


def parse_time(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)


def banned_labels() -> tuple[list[str], list[str]]:
    rule_set = load_rules()
    words = (word for entry in rule_set.words for word in label_words(entry.label))
    return list(dict.fromkeys(words)), [entry.label for entry in rule_set.usages]


def text_blocks(content: object, block_type: str) -> str:
    if not isinstance(content, list):
        return ""
    return "\n".join(
        block["text"]
        for block in content
        if isinstance(block, dict)
        and block.get("type") == block_type
        and isinstance(block.get("text"), str)
    )


def claude_text(record: dict[str, Any]) -> tuple[str, str]:
    role = record.get("type")
    message = record.get("message")
    if record.get("isSidechain") or not isinstance(message, dict):
        return "", ""
    content = message.get("content")
    if role == "assistant":
        return role, text_blocks(content, "text")
    if role != "user" or record.get("isMeta"):
        return "", ""
    text = content if isinstance(content, str) else text_blocks(content, "text")
    stripped = text.lstrip()
    if (stripped.startswith("<") and not stripped.startswith(JUDGE_MARKER)) or (
        "continued from a previous" in text.casefold()
    ):
        return "", ""
    return role, text


def codex_user_text(payload: dict[str, Any]) -> str:
    content = payload.get("content")
    metadata = payload.get("internal_chat_message_metadata_passthrough")
    kinds = metadata.get("content_item_kinds") if isinstance(metadata, dict) else None
    if (
        isinstance(content, list)
        and isinstance(kinds, list)
        and len(content) == len(kinds)
    ):
        content = [
            block
            for block, kind in zip(content, kinds, strict=True)
            if kind == "user.text"
        ]
    return text_blocks(content, "input_text")


def codex_text(record: dict[str, Any]) -> tuple[str, str]:
    payload = record.get("payload")
    if record.get("type") != "response_item" or not isinstance(payload, dict):
        return "", ""
    if payload.get("type") != "message":
        return "", ""
    role = payload.get("role")
    if role == "user":
        return role, codex_user_text(payload)
    if role == "assistant" and payload.get("phase") == "final_answer":
        return role, text_blocks(payload.get("content"), "output_text")
    return "", ""


def transcript_messages(path: Path, source: str) -> Iterator[Message]:
    extract = claude_text if source == "claude" else codex_text
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            try:
                record = json.loads(line)
                if not isinstance(record, dict) or not isinstance(
                    record.get("timestamp"), str
                ):
                    continue
                role, text = extract(record)
                if text.strip():
                    yield Message(
                        record["timestamp"], parse_time(record["timestamp"]), role, text
                    )
            except ValueError:
                continue


def eligible_messages(path: Path, source: str) -> Iterator[Message]:
    messages = transcript_messages(path, source)
    prefix: list[Message] = []
    for message in messages:
        prefix.append(message)
        if message.role == "user":
            if source == "claude" and JUDGE_MARKER in message.text:
                return
            if source == "codex" and len(message.text) > CODEX_FIRST_USER_LIMIT:
                return
            break
    for message in chain(prefix, messages):
        if (
            source == "claude"
            and message.role == "user"
            and message.text.lstrip().startswith("<")
        ):
            continue
        yield message


def is_complaint(text: str) -> bool:
    if len(text) > FLAG_LIMIT:
        return False
    question = QUOTE_LINE.sub("", text).strip()
    return bool(
        COMPLAINT.search(question)
        or (
            len(question) <= 100
            and QUOTE_LINE.search(text)
            and SHORT_QUESTION.search(question)
        )
    )


def complaint_context(text: str, reply: str) -> str:
    words = (match["word"].strip() for match in QUOTED_WORD.finditer(text))
    quoted_lines = (
        match[0].lstrip().lstrip(">").strip() for match in QUOTE_LINE.finditer(text)
    )
    for word in chain(words, quoted_lines):
        if not 0 < len(word) <= CONTEXT_LIMIT:
            continue
        index = reply.rfind(word)
        if index >= 0:
            centered = index - (CONTEXT_LIMIT - len(word)) // 2
            start = max(0, min(centered, len(reply) - CONTEXT_LIMIT))
            return reply[start : start + CONTEXT_LIMIT]
    return reply[-CONTEXT_LIMIT:]


def japanese_prose(text: str) -> str:
    prose = URL.sub(
        "", INLINE_CODE.sub("", QUOTE_LINE.sub("", CODE_FENCE.sub("", text)))
    ).strip()
    nonspace = len(re.sub(r"\s", "", prose))
    if nonspace and len(JAPANESE.findall(prose)) * 5 >= nonspace:
        return prose
    return ""


def collect_transcript(
    path: Path,
    source: str,
    since: datetime,
    now: datetime,
    flags: list[tuple[datetime, dict[str, str]]],
    replies: list[tuple[datetime, str]],
) -> None:
    previous = ""
    for message in eligible_messages(path, source):
        within_period = since <= message.when <= now
        if message.role == "assistant":
            if message.when <= now:
                previous = message.text
            if within_period and (prose := japanese_prose(message.text)):
                replies.append((message.when, prose))
        elif within_period and is_complaint(message.text):
            flag = {
                "ts": message.ts,
                "source": source,
                "text": message.text[:FLAG_TEXT_LIMIT],
                "context": complaint_context(message.text, previous),
            }
            flags.append((message.when, flag))


def newest_sample(replies: list[tuple[datetime, str]]) -> list[str]:
    sample: list[str] = []
    remaining = SAMPLE_LIMIT
    for _, reply in sorted(replies, key=lambda item: item[0], reverse=True):
        sample.append(reply[:remaining])
        remaining -= len(sample[-1])
        if remaining == 0:
            break
    return sample


def transcript_paths() -> Iterator[tuple[str, Path]]:
    for source, paths in (
        ("claude", claude_projects().glob("*/*.jsonl")),
        ("codex", codex_sessions().rglob("*.jsonl")),
    ):
        for path in sorted(paths):
            if path.is_file():
                yield source, path


def assistant_replies(since: datetime, now: datetime) -> Iterator[Message]:
    start = since.astimezone(UTC)
    end = now.astimezone(UTC)
    for source, path in transcript_paths():
        for message in eligible_messages(path, source):
            if (
                message.role == "assistant"
                and start <= message.when.astimezone(UTC) <= end
            ):
                yield message


def scan_transcripts(since: datetime, now: datetime) -> dict[str, Any]:
    flags: list[tuple[datetime, dict[str, str]]] = []
    replies: list[tuple[datetime, str]] = []
    for source, path in transcript_paths():
        collect_transcript(path, source, since, now, flags, replies)
    words, usages = banned_labels()
    return {
        "period": {"since": since.isoformat(), "until": now.isoformat()},
        "flags": [flag for _, flag in sorted(flags, key=lambda item: item[0])],
        "sample": newest_sample(replies),
        "banned": words,
        "banned_usages": usages,
    }
