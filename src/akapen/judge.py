"""Ask the Claude CLI to judge the scanned transcripts and validate its answer."""

import getpass
import hashlib
import json
import os
import re
import subprocess
from importlib.resources import files
from pathlib import Path
from typing import Any

from akapen.paths import claude_bin, keychain_service, security_bin
from akapen.reports import reject_constant
from akapen.transcripts import JAPANESE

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
LANES = ("preference", "exploration")
USAGE_NAME_LIMIT = 20
WORD_LIMIT = 30
ORIGIN_LIMIT = 60
TEXT_LIMIT = 120
CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f  ]")
EXAMPLE_LIMIT = 80
EXAMPLE_COUNT = 2
JUDGE_TIMEOUT_SECONDS = 15 * 60
LOG_TAIL_LIMIT = 4_000
KEYCHAIN_TIMEOUT_SECONDS = 10
OAUTH_TOKEN_ENV = "CLAUDE_CODE_OAUTH_TOKEN"
JSON_FENCE = re.compile(
    r"^[ \t]*```json[ \t]*\n(.*?)^[ \t]*```[ \t]*$",
    re.MULTILINE | re.DOTALL | re.IGNORECASE,
)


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
    lane = item.get("lane")
    if lane not in LANES:
        lane = "none"
    return {
        **{
            key: redact(item[key], token) if item[key] is not None else None
            for key in ("origin", "meaning", "suggestion")
        },
        "kind": item["kind"],
        "lane": None if item["kind"] == "flagged" else lane,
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


def valid_lane(item: dict[str, Any]) -> bool:
    lane = item.get("lane")
    return lane is None if item["kind"] == "flagged" else lane in LANES


def parse_candidates(
    stdout: str, scan_data: dict[str, Any], token: str, *, strict_lane: bool = True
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
    candidates: list[dict[str, Any]] = []
    for item in items:
        if not valid_candidate(item) or (strict_lane and not valid_lane(item)):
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
    security = security_bin()
    try:
        account = os.environ.get("USER") or getpass.getuser()
        result = subprocess.run(
            [
                security,
                "find-generic-password",
                "-s",
                keychain_service(),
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


def judge_prompt() -> str:
    return files("akapen").joinpath("data/judge_prompt.md").read_text(encoding="utf-8")


def run_judge(
    input_path: Path,
    scan_data: dict[str, Any],
    reports: Path,
    prompt: str | None = None,
    *,
    strict_lane: bool = True,
) -> tuple[list[dict[str, Any]] | None, str]:
    cli = claude_bin()
    env = os.environ.copy()
    token = env.pop(OAUTH_TOKEN_ENV, "") or keychain_token()
    if token:
        env[OAUTH_TOKEN_ENV] = token
    stdout: bytes | str | None = ""
    stderr: bytes | str | None = ""
    try:
        text = judge_prompt() if prompt is None else prompt
        with input_path.open("rb") as stream:
            result = subprocess.run(
                [str(cli), "-p", "--output-format", "text", *JUDGE_ISOLATION, text],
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
        return parse_candidates(stdout, scan_data, token, strict_lane=strict_lane), ""
    except subprocess.TimeoutExpired as error:
        stdout, stderr = error.stdout, error.stderr
        failure = f"Claude CLI timed out after {JUDGE_TIMEOUT_SECONDS} seconds"
    except (OSError, RecursionError, TypeError, ValueError) as error:
        failure = str(error)
    return None, (
        f"{redact(failure, token)}\n\nstderr:\n{log_tail(stderr, token)}"
        f"\n\nstdout:\n{log_tail(stdout, token)}\n"
    )
