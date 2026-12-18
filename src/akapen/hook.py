"""Remind, block or record writing rule reports for Claude Code and Codex."""

import fcntl
import json
import os
import re
import shlex
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import NoReturn, TextIO

from akapen.matching import Hit, detecting, find_hits
from akapen.paths import session_dir
from akapen.project_levels import rules_for_project
from akapen.rules import Rule, RulesError, RuleSet, label_words, load_rules

MODES = ("prompt", "pre-tool", "post-edit", "stop")
PUBLISH_COMMAND = re.compile(r"\bgh\s+(pr|issue)\s+(create|edit|comment)\b")
PUBLISH_BODY_FLAGS = {"-b", "--body"}
SHELL_WORD_PART = re.compile(
    r"""'[^'\n]*'|"(?:\\.|[^"\\\n])*"|\\.|[^ \t\n|&;()<>'"\\]+"""
)
SHELL_TOKEN = re.compile(
    rf"(?<!<)<<(?P<strip_tabs>-?)[ \t]*(?P<delimiter>(?:{SHELL_WORD_PART.pattern})+)"
    r"""|\\[\s\S]|'[^']*'|"|\$\(|[()]|(?<!\S)#[^\n]*"""
)
QUOTED_SHELL_TOKEN = re.compile(r'\\[\s\S]|"|\$\(')
POST_EDIT_FIELDS = {"Write": "content", "Edit": "new_string"}
PATCH_FILE_HEADERS = {"*** Add File", "*** Update File", "*** Delete File"}
DOCUMENT_SUFFIXES = {".md", ".mdx", ".markdown", ".txt", ".html", ".htm"}
EXCLUDED_DIRECTORIES = {"node_modules", ".git", "dist", "build"}
EXCLUDED_FILES = {"ja-banned-words.md", "review_page.html"}
MESSAGE_HEADER = (
    "修正が必要な箇所があります。各行の → に続く説明に従って書き直してください。\n"
    "語を差し替えるだけで済ませず、文として書き直してください。数値、否定、条件は変えないでください。\n"
    "指す対象が文脈から決まらない語は、言い換えを選ばずに利用者へ確認してください。"
)
PROMPT_HEADER = "日本語で書くときは次の語を使わない: "
DOC_PROMPT_HEADER = "日本語で書くときは次の語を使わない（言い換えは {doc} の表）: "
DOC_MESSAGE_FOOTER = "言い換えの一覧は {doc} にあります。"
USAGE_PROMPT_HEADER = "次の書き方をしない: "
PREVIOUS_HITS_HEADER = (
    "前回の返答で次の語を使った。前の返答は言い直さず、今回から使わない: "
)


def is_document_path(file_path: str) -> bool:
    path = Path(file_path)
    return (
        path.suffix.lower() in DOCUMENT_SUFFIXES
        and path.name not in EXCLUDED_FILES
        and EXCLUDED_DIRECTORIES.isdisjoint(path.parts[:-1])
    )


def patch_document_texts(command: str) -> Iterator[str]:
    lines = command.replace("\r\n", "\n").removesuffix("\n").split("\n")
    if lines[0] != "*** Begin Patch" or lines[-1] != "*** End Patch":
        return

    file_path: str | None = None
    added_lines: list[str] = []
    for line in lines[1:]:
        if file_path is not None and line.startswith("+"):
            added_lines.append(line[1:])
            continue
        if added_lines:
            if file_path and is_document_path(file_path):
                yield "\n".join(added_lines)
            added_lines = []
        header, separator, value = line.partition(": ")
        if separator and header in PATCH_FILE_HEADERS:
            file_path = value if header in {"*** Add File", "*** Update File"} else None
        elif file_path is not None and separator and header == "*** Move to":
            file_path = value


def post_edit_texts(tool_name: str, tool_input: dict[str, object]) -> Iterator[str]:
    if tool_name == "apply_patch":
        command = tool_input.get("command")
        if isinstance(command, str):
            yield from patch_document_texts(command)
        return

    file_path = tool_input.get("file_path")
    field = POST_EDIT_FIELDS.get(tool_name)
    if (
        field is None
        or not isinstance(file_path, str)
        or not is_document_path(file_path)
    ):
        return
    content = tool_input.get(field)
    if isinstance(content, str):
        yield content


def string_values(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from string_values(child)
    elif isinstance(value, list):
        for child in value:
            yield from string_values(child)


def pre_tool_texts(tool_name: str, tool_input: dict[str, object]) -> Iterator[str]:
    if tool_name == "Artifact":
        if (
            tool_input.get("action", "publish") != "publish"
            or tool_input.get("asset") is True
        ):
            return
        path = tool_input.get("file_path")
        if isinstance(path, str) and path:
            yield Path(path).expanduser().read_text(encoding="utf-8")
    elif tool_name == "Bash":
        command = tool_input.get("command")
        if isinstance(command, str) and PUBLISH_COMMAND.search(command):
            yield command
    else:
        yield from string_values(tool_input)


def text_blocks(content: object) -> Iterator[str]:
    if not isinstance(content, list):
        return
    for block in content:
        if isinstance(block, dict) and block.get("type") == "text":
            text = block.get("text")
            if isinstance(text, str):
                yield text


def stop_text(payload: dict[str, object]) -> str:
    if payload.get("stop_hook_active") is True:
        return ""
    last_message = payload.get("last_assistant_message")
    if isinstance(last_message, str):
        return last_message

    path = payload.get("transcript_path")
    if not isinstance(path, str) or not path:
        return ""

    messages: list[str] | None = None
    with Path(path).expanduser().open(encoding="utf-8") as transcript:
        for line in transcript:
            if not line.strip():
                continue
            record = json.loads(line)
            if not isinstance(record, dict):
                return ""
            role = record.get("type")
            if role not in ("user", "assistant") or record.get("isSidechain") is True:
                continue
            message = record.get("message")
            if not isinstance(message, dict):
                return ""
            content = message.get("content")
            if not isinstance(content, (str, list)):
                return ""
            if role == "user":
                if (
                    isinstance(content, str)
                    or next(text_blocks(content), None) is not None
                ):
                    messages = []
            elif messages is not None and (text := "".join(text_blocks(content))):
                messages.append(text)
    return "\n".join(messages or ())


def literal_publish_body(arguments: str) -> str | None:
    args = shlex.shlex(arguments, posix=True, punctuation_chars=True)
    args.whitespace_split = True
    try:
        for argument in args:
            if argument and all(char in args.punctuation_chars for char in argument):
                break
            flag, equals, value = argument.partition("=")
            if flag in PUBLISH_BODY_FLAGS:
                body = value if equals else next(args, "")
                if not body.startswith(("$", "`")):
                    return body
                break
    except ValueError:
        return None
    return None


def here_document_opener(arguments: str) -> re.Match[str] | None:
    quoted = False
    enclosing_quotes: list[bool] = []
    offset = 0
    while token := (QUOTED_SHELL_TOKEN if quoted else SHELL_TOKEN).search(
        arguments, offset
    ):
        offset = token.end()
        match token[0]:
            case '"':
                quoted = not quoted
            case "$(" | "(":
                enclosing_quotes.append(quoted)
                quoted = False
            case ")" if enclosing_quotes:
                quoted = enclosing_quotes.pop()
            case _ if token.lastgroup == "delimiter":
                return token
    return None


def unquote_delimiter_part(part: str) -> str:
    if part.startswith("'"):
        return part[1:-1]
    if part.startswith('"'):
        return re.sub(r'\\([\\$`"])', r"\1", part[1:-1])
    return part.removeprefix("\\")


def here_document_body(arguments: str) -> str | None:
    if (opener := here_document_opener(arguments)) is None:
        return None

    delimiter = "".join(
        unquote_delimiter_part(part)
        for part in SHELL_WORD_PART.findall(opener["delimiter"])
    )
    _, newline, remainder = arguments[opener.end() :].partition("\n")
    if not newline:
        return None
    lines = remainder.split("\n")
    for index, line in enumerate(lines):
        closing = line.lstrip("\t") if opener["strip_tabs"] else line
        if closing == delimiter:
            return "\n".join(lines[:index])
    return None


def command_hits(
    text: str, rules: tuple[Rule, ...], usage_rules: tuple[Rule, ...]
) -> list[Hit]:
    checks = tuple(rule for rule in usage_rules if rule.check is not None)
    if not checks or (publication := PUBLISH_COMMAND.search(text)) is None:
        return find_hits(text, rules=rules, usage_rules=usage_rules)
    arguments = text[publication.end() :]
    body = literal_publish_body(arguments)
    if body is None:
        body = here_document_body(arguments)
    patterns = tuple(rule for rule in usage_rules if rule.pattern is not None)
    wording_hits = find_hits(text, rules=rules, usage_rules=patterns)
    if not body:
        return wording_hits
    structure_hits = find_hits(body, rules=(), usage_rules=checks)
    return sorted((*wording_hits, *structure_hits), key=lambda hit: hit.line)


def collect_hits(mode: str, payload: dict[str, object], rule_set: RuleSet) -> list[Hit]:
    rules, usage_rules = detecting(rule_set.words), detecting(rule_set.usages)
    if mode == "stop":
        return find_hits(stop_text(payload), rules=rules, usage_rules=usage_rules)

    tool_name, tool_input = payload.get("tool_name"), payload.get("tool_input")
    if not isinstance(tool_name, str) or not isinstance(tool_input, dict):
        return []
    if mode == "post-edit":
        texts = post_edit_texts(tool_name, tool_input)
    elif mode == "pre-tool":
        texts = pre_tool_texts(tool_name, tool_input)
        if tool_name == "Bash":
            return [
                hit for text in texts for hit in command_hits(text, rules, usage_rules)
            ]
    else:
        return []
    return [
        hit
        for text in texts
        for hit in find_hits(text, rules=rules, usage_rules=usage_rules)
    ]


def suggestions(rule_set: RuleSet) -> dict[str, str]:
    return {entry.label: entry.suggestion for entry in rule_set.all}


def format_reason(hits: list[Hit], rule_set: RuleSet, doc: str | None) -> str:
    suggestion_for = suggestions(rule_set)
    lines = [MESSAGE_HEADER]
    for hit in hits:
        detail = f"- 「{hit.matched}」 L{hit.line}: {hit.excerpt}"
        suggestion = (
            hit.advice if hit.advice is not None else suggestion_for.get(hit.label)
        )
        if suggestion:
            detail += f" → {suggestion}"
        lines.append(detail)
    if doc:
        lines.append(DOC_MESSAGE_FOOTER.format(doc=doc))
    return "\n".join(lines)


def session_record_path(sid: str) -> Path:
    filename = re.sub(r"[^A-Za-z0-9_-]", "_", sid)
    return session_dir() / f"{filename}.json"


def valid_hit_record(
    record: object, patterns: dict[str, re.Pattern[str]], usage_labels: set[str]
) -> bool:
    return isinstance(record, dict) and all(
        isinstance(label, str)
        and (
            (label in usage_labels and word == label)
            or (label in patterns and patterns[label].fullmatch(word) is not None)
        )
        for word, label in record.items()
    )


def read_session_records(
    path: Path, patterns: dict[str, re.Pattern[str]], usage_labels: set[str]
) -> dict[str, dict[str, str]]:
    try:
        if not path.is_file() or path.is_symlink():
            return {}
        records = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RuntimeError):
        return {}
    if not isinstance(records, dict) or not all(
        valid_hit_record(record, patterns, usage_labels) for record in records.values()
    ):
        return {}
    return records


def write_session_records(path: Path, records: dict[str, dict[str, str]]) -> None:
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(records, stream)
            stream.flush()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def consume_session_hits(
    path: Path, records: dict[str, dict[str, str]], sid: str
) -> dict[str, str]:
    if records and sid not in records:
        return {}
    remaining = {key: record for key, record in records.items() if key != sid}
    if remaining:
        write_session_records(path, remaining)
    else:
        path.unlink(missing_ok=True)
    return records.get(sid, {})


def session_hits(
    payload: dict[str, object], rule_set: RuleSet, hits: list[Hit] | None = None
) -> dict[str, str]:
    sid = payload.get("session_id")
    if not isinstance(sid, str) or not sid:
        return {}
    patterns = {
        entry.label: entry.pattern
        for entry in rule_set.words
        if entry.pattern is not None
    }
    usage_labels = {entry.label for entry in rule_set.usages}
    try:
        path = session_record_path(sid)
        if hits is not None:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            # Serialize merges and consumption across hook processes.
            fcntl.flock(directory, fcntl.LOCK_EX)
            records = read_session_records(path, patterns, usage_labels)
            if hits is None:
                return consume_session_hits(path, records, sid)
            record = records.get(sid, {})
            labels = (
                (hit.label if hit.label in usage_labels else hit.matched, hit.label)
                for hit in hits
            )
            new_hits = {word: label for word, label in labels if word not in record}
            write_session_records(path, {**records, sid: record | new_hits})
        finally:
            os.close(directory)
    except (OSError, ValueError, RuntimeError):
        pass
    return {}


def reminder_words(rules: tuple[Rule, ...]) -> str:
    words = (word for entry in rules for word in label_words(entry.label))
    return "、".join(dict.fromkeys(words))


def prompt_output(
    payload: dict[str, object], rule_set: RuleSet, doc: str | None
) -> dict[str, dict[str, str]]:
    header = DOC_PROMPT_HEADER.format(doc=doc) if doc else PROMPT_HEADER
    required = rule_set.required
    context = header + reminder_words(required.words)
    if usage_labels := [entry.label for entry in required.usages]:
        context += "\n" + USAGE_PROMPT_HEADER + " / ".join(usage_labels)
    advice = [
        f"{rule.label} → {rule.suggestion}"
        for rule in rule_set.all
        if rule.level == "warn"
    ]
    if advice:
        context += "\n修正を勧めるルール（元の文を残してもよい）\n" + "\n".join(advice)
    suggestion_for = suggestions(required)
    details = [
        f"`{word}` → {suggestion_for[label]}"
        for word, label in session_hits(payload, rule_set).items()
        if label in suggestion_for
    ]
    if details:
        context += "\n" + PREVIOUS_HITS_HEADER + " / ".join(details)
    return {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": context,
        }
    }


def reject_invalid_constant(value: str) -> NoReturn:
    raise ValueError(value)


def hook_output(
    mode: str, payload: dict[str, object], rule_set: RuleSet, doc: str | None = None
) -> object:
    if mode == "prompt":
        return prompt_output(payload, rule_set, doc)
    if not (hits := collect_hits(mode, payload, rule_set.required)):
        return None
    if mode == "stop":
        session_hits(payload, rule_set, hits)
        return None
    reason = format_reason(hits, rule_set, doc)
    if mode == "pre-tool":
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
    return {"decision": "block", "reason": reason}


def run(mode: str, stdin: TextIO, doc: str | None = None) -> int:
    # A failing hook must never block the agent, so every error ends silently.
    try:
        rule_set = load_rules()
        payload = json.load(stdin, parse_constant=reject_invalid_constant)
        if not isinstance(payload, dict):
            return 0
        cwd = payload.get("cwd")
        try:
            rule_set = rules_for_project(
                rule_set, cwd if isinstance(cwd, str) and cwd else os.curdir
            )
        except RulesError:
            pass
        output = hook_output(mode, payload, rule_set, doc)
        if output is not None:
            # Hook runners read UTF-8, whatever the locale's stdout encoding is.
            text = json.dumps(output, ensure_ascii=False) + "\n"
            sys.stdout.buffer.write(text.encode("utf-8"))
            sys.stdout.buffer.flush()
    except (OSError, ValueError, RuntimeError, RulesError):
        return 0
    return 0
