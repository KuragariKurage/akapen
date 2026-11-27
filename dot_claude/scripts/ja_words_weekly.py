#!/usr/bin/env python3
"""Collect weekly Japanese wording candidates from local transcripts."""

import argparse
import getpass
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import chain
from math import isfinite
from pathlib import Path
from typing import Any

from ja_words_review import (
    DEFAULT_IDLE_TIMEOUT,
    atomic_write,
    candidate_entries,
    decisions,
    mark_applied,
    read_object,
    reject_constant,
    report_lock,
    review,
    write_json,
)

REPORT_DIR = Path.home() / ".claude/reports/ja-words"
JUDGE_MARKER = "<!-- ja-words-judge -->"
SAMPLE_LIMIT = 120_000
# The judge reads untrusted transcript text, so it runs without tools, MCP, user settings or a saved session.
JUDGE_ISOLATION = (
    "--tools",
    "",
    "--strict-mcp-config",
    "--mcp-config",
    '{"mcpServers": {}}',
    "--setting-sources",
    "project",
    "--disable-slash-commands",
    "--no-session-persistence",
)
FLAG_LIMIT = 1_500
FLAG_TEXT_LIMIT = 400
CONTEXT_LIMIT = 600
USAGE_NAME_LIMIT = 20
WORD_LIMIT = 30
ORIGIN_LIMIT = 60
TEXT_LIMIT = 120
CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f  ]")
EXAMPLE_LIMIT = 80
EXAMPLE_COUNT = 2
CODEX_FIRST_USER_LIMIT = 3_000
JUDGE_TIMEOUT_SECONDS = 15 * 60
LOG_TAIL_LIMIT = 4_000
KEYCHAIN_SERVICE = "ja-words-weekly"
KEYCHAIN_TIMEOUT_SECONDS = 10
OAUTH_TOKEN_ENV = "CLAUDE_CODE_OAUTH_TOKEN"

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
JAPANESE = re.compile(r"[々ぁ-ゖァ-ヺーｦ-ﾟ㐀-䶿一-鿿豈-﫿\U00020000-\U000323af]")
JSON_FENCE = re.compile(
    r"^[ \t]*```json[ \t]*\n(.*?)^[ \t]*```[ \t]*$",
    re.MULTILINE | re.DOTALL | re.IGNORECASE,
)


@dataclass(frozen=True)
class Message:
    ts: str
    when: datetime
    role: str
    text: str


def env_path(name: str, default: Path) -> Path:
    return Path(os.environ.get(name) or default).expanduser().absolute()


def parse_time(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)


def banned_labels() -> tuple[list[str], list[str]]:
    hook = env_path("JA_WORDS_HOOK", Path.home() / ".claude/hooks/ja-banned-words.py")
    spec = importlib.util.spec_from_file_location("_ja_words_hook", hook)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot import banned words hook at {hook}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    previous = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        spec.loader.exec_module(module)
        words = module.reminder_words().split("、")
        regex_usages = [entry.label for entry in getattr(module, "USAGE_RULES", ())]
        load_tables = getattr(module, "load_suggestion_tables", None)
        tables = load_tables() if load_tables else None
        usages = list(dict.fromkeys([*regex_usages, *(tables[1] if tables else {})]))
        return words, usages
    finally:
        sys.dont_write_bytecode = previous
        del sys.modules[spec.name]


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
    prefix = []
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
    sample = []
    remaining = SAMPLE_LIMIT
    for _, reply in sorted(replies, key=lambda item: item[0], reverse=True):
        sample.append(reply[:remaining])
        remaining -= len(sample[-1])
        if remaining == 0:
            break
    return sample


def scan_transcripts(since: datetime, now: datetime) -> dict[str, Any]:
    claude = env_path("JA_WORDS_CLAUDE_ROOT", Path.home() / ".claude/projects")
    codex = env_path("JA_WORDS_CODEX_ROOT", Path.home() / ".codex/sessions")
    flags: list[tuple[datetime, dict[str, str]]] = []
    replies: list[tuple[datetime, str]] = []
    for source, paths in (
        ("claude", claude.glob("*/*.jsonl")),
        ("codex", codex.rglob("*.jsonl")),
    ):
        for path in sorted(paths):
            if path.is_file():
                collect_transcript(path, source, since, now, flags, replies)
    words, usages = banned_labels()
    return {
        "period": {"since": since.isoformat(), "until": now.isoformat()},
        "flags": [flag for _, flag in sorted(flags, key=lambda item: item[0])],
        "sample": newest_sample(replies),
        "banned": words,
        "banned_usages": usages,
    }


def short_line(value: object, limit: int) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value.strip()) <= limit
        and CONTROL_CHARS.search(value) is None
    )


def valid_candidate(item: object) -> bool:
    if not isinstance(item, dict):
        return False
    # Judge output can be steered by transcript text, and adopted rows reach every prompt.
    return (
        short_line(item.get("word"), WORD_LIMIT)
        and "origin" in item
        and (item["origin"] is None or short_line(item["origin"], ORIGIN_LIMIT))
        and short_line(item.get("meaning"), TEXT_LIMIT)
        and short_line(item.get("suggestion"), TEXT_LIMIT)
        and item.get("kind") in ("flagged", "judged", "usage")
        and type(item.get("count")) is int
        and item["count"] >= 0
        and isinstance(item.get("examples"), list)
        and all(isinstance(example, str) for example in item["examples"])
    )


def redact(text: str, token: str) -> str:
    return text.replace(token, "[redacted]") if token else text


def valid_usage(item: dict[str, Any], word: str, sample_lines: set[str]) -> bool:
    return (
        item["origin"] is None
        and len(word) <= USAGE_NAME_LIMIT
        and len(word.splitlines()) == 1
        and JAPANESE.search(word) is not None
        and all(
            len(item[key].strip().splitlines()) == 1
            for key in ("meaning", "suggestion")
        )
        and all(example in sample_lines for example in item["examples"])
    )


def candidate_record(item: dict[str, Any], word: str, token: str) -> dict[str, Any]:
    identifier = f"usage:{word}" if item["kind"] == "usage" else word
    return {
        **{
            key: redact(item[key], token) if item[key] is not None else None
            for key in ("origin", "meaning", "suggestion")
        },
        "kind": item["kind"],
        "count": item["count"],
        "word": word,
        "examples": [
            redact(example, token)[:EXAMPLE_LIMIT]
            for example in item["examples"][:EXAMPLE_COUNT]
        ],
        "decision": None,
        "status": "open",
        "id": hashlib.sha1(
            identifier.encode("utf-8"), usedforsecurity=False
        ).hexdigest()[:12],
    }


def parse_candidates(
    stdout: str, scan_data: dict[str, Any], token: str
) -> list[dict[str, Any]]:
    fenced = JSON_FENCE.search(stdout)
    items = json.loads(fenced[1] if fenced else stdout, parse_constant=reject_constant)
    if not isinstance(items, list):
        raise TypeError("Expected a JSON array of candidates")
    seen_words = set(scan_data["banned"])
    seen_usages = set(scan_data["banned_usages"])
    sample_lines = {
        line
        for reply in scan_data["sample"]
        for line in reply.splitlines()
        if 0 < len(line) <= EXAMPLE_LIMIT
    }
    candidates = []
    for item in items:
        if not valid_candidate(item):
            continue
        word = redact(item["word"], token).strip()
        is_usage = item["kind"] == "usage"
        seen = seen_usages if is_usage else seen_words
        if word in seen:
            continue
        if is_usage and not valid_usage(item, word, sample_lines):
            continue
        seen.add(word)
        candidates.append(candidate_record(item, word, token))
    # JSON can decode escaped surrogates that cannot be written to a UTF-8 report.
    json.dumps(candidates, ensure_ascii=False).encode("utf-8")
    return candidates


def log_tail(output: bytes | str | None, token: str) -> str:
    if isinstance(output, bytes):
        output = output.decode("utf-8", errors="replace")
    return redact(output or "", token)[-LOG_TAIL_LIMIT:]


def keychain_token() -> str:
    security = os.environ.get("JA_WORDS_SECURITY_BIN") or "/usr/bin/security"
    try:
        account = os.environ.get("USER") or getpass.getuser()
        result = subprocess.run(
            [
                security,
                "find-generic-password",
                "-s",
                KEYCHAIN_SERVICE,
                "-a",
                account,
                "-w",
            ],
            capture_output=True,
            encoding="utf-8",
            timeout=KEYCHAIN_TIMEOUT_SECONDS,
            check=False,
        )
    except (KeyError, OSError, ValueError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def run_judge(
    input_path: Path, scan_data: dict[str, Any], reports: Path
) -> tuple[list[dict[str, Any]] | None, str]:
    cli = env_path("CLAUDE_BIN", Path.home() / ".local/bin/claude")
    env = os.environ.copy()
    token = env.pop(OAUTH_TOKEN_ENV, "") or keychain_token()
    if token:
        env[OAUTH_TOKEN_ENV] = token
    stdout: bytes | str | None = ""
    stderr: bytes | str | None = ""
    try:
        prompt = (
            Path(__file__)
            .with_name("ja_words_judge_prompt.md")
            .read_text(encoding="utf-8")
        )
        with input_path.open("rb") as stream:
            result = subprocess.run(
                [str(cli), "-p", "--output-format", "text", *JUDGE_ISOLATION, prompt],
                cwd=reports,
                stdin=stream,
                env=env,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=JUDGE_TIMEOUT_SECONDS,
                check=False,
            )
        stdout, stderr = result.stdout, result.stderr
        if result.returncode:
            raise ValueError(f"Claude CLI exited with status {result.returncode}")
        return parse_candidates(stdout, scan_data, token), ""
    except subprocess.TimeoutExpired as error:
        stdout, stderr = error.stdout, error.stderr
        failure = f"Claude CLI timed out after {JUDGE_TIMEOUT_SECONDS} seconds"
    except (OSError, RecursionError, TypeError, ValueError) as error:
        failure = str(error)
    return None, (
        f"{redact(failure, token)}\n\nstderr:\n{log_tail(stderr, token)}"
        f"\n\nstdout:\n{log_tail(stdout, token)}\n"
    )


def scan_or_run(args: argparse.Namespace, reports: Path) -> int:
    now = args.now or datetime.now().astimezone()
    state_path = reports / "state.json"
    state = read_object(state_path) if state_path.exists() else {}
    last_run = state.get("last_run")
    since = args.since or (
        parse_time(last_run) if last_run is not None else now - timedelta(days=7)
    )
    directory = reports / now.date().isoformat()
    directory.mkdir(exist_ok=True)
    data = scan_transcripts(since, now)
    input_path = directory / "input.json"
    write_json(input_path, data)
    if args.command == "scan":
        print(input_path)
        return 0

    last_error_path = reports / "last_error.json"
    candidates, error = run_judge(input_path, data, reports)
    if candidates is None:
        log = directory / "error.log"
        atomic_write(log, error)
        write_json(last_error_path, {"path": str(log), "at": now.isoformat()})
        return 1

    path = directory / "candidates.json"
    write_json(
        path,
        {
            "period": data["period"],
            "created_at": now.isoformat(),
            "candidates": candidates,
        },
    )
    write_json(reports / "latest.json", {"path": str(path)})
    write_json(state_path, {**state, "last_run": now.isoformat()})
    last_error_path.unlink(missing_ok=True)
    print(path)
    return 0


def read_notice_report(path: Path) -> dict[str, Any]:
    try:
        return read_object(path)
    except (OSError, RecursionError, TypeError, ValueError):
        return {}


def latest_candidate_path(reports: Path) -> Path:
    path = read_object(reports / "latest.json").get("path")
    if not isinstance(path, str) or not path.strip():
        raise ValueError("No candidate path in latest.json")
    return Path(path)


def pending_candidates_notice(reports: Path) -> str:
    try:
        candidates = candidate_entries(read_object(latest_candidate_path(reports)))
    except (OSError, RecursionError, TypeError, ValueError):
        return ""
    count = sum(
        item.get("decision") is None and item.get("status", "open") == "open"
        for item in candidates
    )
    if not count:
        return ""
    return (
        f"未選別の言葉の候補が {count} 件あります。"
        "最初の返答でユーザーに一言知らせ、了承を得てから "
        "python3 ~/.claude/scripts/ja_words_weekly.py review で選別ページを開いてください。"
    )


def last_error_notice(reports: Path) -> str:
    report = read_notice_report(reports / "last_error.json")
    path, at = report.get("path"), report.get("at")
    if (
        not isinstance(path, str)
        or not path.strip()
        or "\0" in path
        or not isinstance(at, str)
    ):
        return ""
    try:
        path.encode("utf-8")
        parse_time(at)
    except ValueError:
        return ""
    return (
        f"金曜の言葉のスキャンが失敗しました（{path}）。"
        "最初の返答でユーザーに一言知らせてください。"
        "ログインが切れているときは ja-words-review スキルの"
        "「無人実行のログイン」の手順を案内してください。"
    )


def notice() -> int:
    try:
        reports = env_path("JA_WORDS_REPORT_DIR", REPORT_DIR)
    except (OSError, RuntimeError, ValueError):
        return 0
    context = "\n".join(
        filter(None, (pending_candidates_notice(reports), last_error_notice(reports)))
    )
    if context:
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "SessionStart",
                        "additionalContext": context,
                    },
                },
                ensure_ascii=False,
            )
        )
    return 0


def positive_seconds(value: str) -> float:
    seconds = float(value)
    if not isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("Expected a finite positive number of seconds")
    return seconds


def review_command(args: argparse.Namespace, reports: Path) -> int:
    path = (args.path or latest_candidate_path(reports)).expanduser().resolve()
    if args.command == "decisions":
        print(json.dumps(decisions(path), ensure_ascii=False))
        return 0
    report_dir = reports.resolve()
    lock_dir = report_dir if path.is_relative_to(report_dir) else path.parent
    if args.command == "mark-applied":
        mark_applied(path, lock_dir, args.ids)
        return 0
    return review(path, lock_dir, args.idle_timeout, args.no_open)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("scan", "run"):
        options = commands.add_parser(command)
        options.add_argument("--since", type=parse_time)
        options.add_argument("--now", type=parse_time, help=argparse.SUPPRESS)
    commands.add_parser("notice")
    local_review = commands.add_parser("review")
    local_review.add_argument("--path", type=Path)
    local_review.add_argument("--no-open", action="store_true")
    local_review.add_argument(
        "--idle-timeout", type=positive_seconds, default=DEFAULT_IDLE_TIMEOUT
    )
    commands.add_parser("decisions").add_argument("--path", type=Path)
    apply = commands.add_parser("mark-applied")
    apply.add_argument("--path", type=Path)
    apply.add_argument("ids", nargs="+")
    args = parser.parse_args()
    if args.command == "notice":
        return notice()
    try:
        reports = env_path("JA_WORDS_REPORT_DIR", REPORT_DIR)
        if args.command not in ("scan", "run"):
            return review_command(args, reports)
        reports.mkdir(parents=True, exist_ok=True)
        with report_lock(reports):
            return scan_or_run(args, reports)
    except (ImportError, OSError, RecursionError, TypeError, ValueError) as error:
        print(f"{args.command}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
