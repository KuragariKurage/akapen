import json
import os
import re
import sys
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Rule:
    label: str
    pattern: re.Pattern[str]
    excludes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Hit:
    line: int
    label: str
    matched: str
    excerpt: str


def rule(label: str, pattern: str, *excludes: str) -> Rule:
    return Rule(label, re.compile(pattern), excludes)


STANDALONE_UNIT_LABEL = "単位（単独の名詞として）"
RULES = (
    rule("確かめる、確かめ", r"確かめ"),
    rule("版", r"版", "出版", "版権", "版画", "版元", "図版", "版下"),
    rule("写し、写す", r"写[しすさせ]"),
    rule("白リスト、黒リスト", r"[白黒]リスト"),
    rule("登録簿、台帳", r"登録簿|台帳"),
    rule("入口、入り口", r"入り?口"),
    rule("受け口", r"受け口"),
    rule("関所", r"関所"),
    rule("網、安全網", r"網", "網羅", "網膜", "網戸"),
    rule("床", r"床", "臨床", "起床", "病床", "温床", "床屋"),
    rule("孤児", r"孤児"),
    rule("辞書（対応表や dict の意味）", r"辞書"),
    rule("生きた（経路、画面など）", r"生きた"),
    rule("手番", r"手番"),
    rule(STANDALONE_UNIT_LABEL, r"単位"),
    rule("連鎖", r"連鎖"),
    rule(
        "落ちる、落ち",
        r"落ち",
        "落ち着",
        "落ち込",
        "落ち度",
        "落ち合",
        "抜け落ち",
        "腑に落ち",
    ),
    rule(
        "当てる（変更や修正を）",
        r"当て(?:る|た|て|ます|まし|ませ|られ|ない|ず)",
        "割り当て",
        "割当て",
        "手当て",
        "目当て",
        "引き当て",
        "探り当て",
        "言い当て",
        "押し当て",
    ),
    rule("載せる", r"載せ"),
    rule(
        "印、目印、札",
        r"印|札",
        "矢印",
        "印刷",
        "印象",
        "調印",
        "刻印",
        "封印",
        "押印",
        "認印",
        "実印",
        "印鑑",
        "消印",
        "印字",
        "名札",
        "入札",
        "改札",
        "円札",
        "お札",
    ),
    rule("見張り、見張る", r"見張"),
    rule("収集器、判定器、検査器", r"(?:収集|判定|検査|検出|照合|生成|整形)器"),
    rule("継ぎ目", r"継ぎ目"),
    rule("雛形", r"雛形|雛型|ひな形|ひな型"),
    rule("走らせる", r"走らせ"),
    rule("拾う", r"拾[うわいえっお]"),
    rule("効く", r"効[くかきけいこ]", "有効", "無効", "失効", "発効", "奏効", "時効"),
    rule("試し打ち", r"試し打ち"),
    rule("一手、次の一手、打ち手", r"一手|打ち手", "一手間", "一手に"),
    rule("合図", r"合図"),
    rule("残骸", r"残骸"),
    rule("控え（コピーの意味）", r"控え(?=[はをにがのもと、。]|$)"),
    rule("〜の段（処理の工程）", r"の段(?=[でがをにはのもへ、。]|$)"),
    rule("片方", r"片方"),
)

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
PUBLISH_COMMAND = re.compile(r"\bgh\s+(pr|issue)\s+(create|edit|comment)\b")
EXCERPT_LENGTH = 40
POST_EDIT_FIELDS = {"Write": "content", "Edit": "new_string"}
PATCH_FILE_HEADERS = {"*** Add File", "*** Update File", "*** Delete File"}
DOCUMENT_SUFFIXES = {".md", ".mdx", ".markdown", ".txt", ".html", ".htm"}
EXCLUDED_DIRECTORIES = {"node_modules", ".git", "dist", "build"}
EXCLUDED_FILES = {"ja-banned-words.md", "ja-banned-words.py", "test_ja_banned_words.py"}
MESSAGE_HEADER = (
    "禁止語が含まれています（~/.claude/rules/ja-banned-words.md）。"
    "表に従って書き直してください。"
)
STOP_INSTRUCTION = "直前の返答のうち、該当する文だけを言い換えて示し直してください。"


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
    chunks = []
    offset = 0
    while markup := IGNORED_MARKUP.search(text, offset):
        end = ignored_end(text, markup)
        chunks.append(text[offset : markup.start()])
        span = text[markup.start() : end]
        chunks.append(span if markup["escaped"] else NON_NEWLINE.sub("\0", span))
        offset = end
    return "".join((*chunks, text[offset:]))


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
        rule_entry.label == STANDALONE_UNIT_LABEL
        and follows_compound_prefix(line, start)
    )


def line_hits(line: str, visible: str, number: int) -> list[Hit]:
    hits: list[tuple[int, Hit]] = []
    for segment in VISIBLE_TEXT.finditer(visible):
        for rule_entry in RULES:
            for match in rule_entry.pattern.finditer(visible, *segment.span()):
                start, end = match.span()
                if is_excluded(rule_entry, line, start, end):
                    continue
                excerpt_start = max(0, start - (EXCERPT_LENGTH - (end - start)) // 2)
                excerpt = line[excerpt_start : excerpt_start + EXCERPT_LENGTH].strip()
                hits.append((start, Hit(number, rule_entry.label, match[0], excerpt)))
    return [hit for _, hit in sorted(hits, key=lambda entry: entry[0])]


def find_hits(text: str) -> list[Hit]:
    source = text.replace("\r\n", "\n").replace("\r", "\n")
    return [
        hit
        for number, (line, visible) in enumerate(
            zip(source.split("\n"), mask_markup(source).split("\n"), strict=True),
            start=1,
        )
        for hit in line_hits(line, visible, number)
    ]


def table_cells(line: str) -> list[str]:
    row = line.strip()
    if not row.startswith("|") or not row.endswith("|"):
        return []
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", row[1:-1])]


def load_suggestions() -> dict[str, str]:
    path = os.environ.get("JA_BANNED_WORDS_RULE")
    try:
        rule_path = (
            Path(path).expanduser()
            if path
            else Path.home() / ".claude/rules/ja-banned-words.md"
        )
        lines = iter(rule_path.read_text(encoding="utf-8").splitlines())
    except (OSError, ValueError, RuntimeError):
        return {}

    for line in lines:
        if table_cells(line) == ["書かない語", "意味に合わせた書き方"]:
            break
    else:
        return {}

    separator = table_cells(next(lines, ""))
    if len(separator) != 2 or any(
        not re.fullmatch(r":?-+:?", cell) for cell in separator
    ):
        return {}

    suggestions = {}
    for line in lines:
        cells = table_cells(line)
        if not cells:
            break
        if len(cells) != 2 or not all(cells) or cells[0] in suggestions:
            return {}
        label, suggestion = cells
        suggestions[label] = suggestion.replace(r"\|", "|")
    return suggestions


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
        header, separator, value = line.partition(": ")
        if line == "*** End Patch" or (separator and header in PATCH_FILE_HEADERS):
            if file_path and added_lines and is_document_path(file_path):
                yield "\n".join(added_lines)
            file_path = value if header in {"*** Add File", "*** Update File"} else None
            added_lines = []
        elif file_path is not None:
            if header == "*** Move to" and separator:
                file_path = value
            elif line.startswith("+"):
                added_lines.append(line[1:])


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


def collect_hits(mode: str, payload: dict[str, object]) -> list[Hit]:
    if mode == "stop":
        return find_hits(stop_text(payload))

    tool_name, tool_input = payload.get("tool_name"), payload.get("tool_input")
    if not isinstance(tool_name, str) or not isinstance(tool_input, dict):
        return []
    if mode == "post-edit":
        texts = post_edit_texts(tool_name, tool_input)
    elif mode == "pre-tool":
        texts = pre_tool_texts(tool_name, tool_input)
    else:
        return []
    return [hit for text in texts for hit in find_hits(text)]


def format_reason(hits: list[Hit], stop: bool) -> str:
    suggestions = load_suggestions()
    lines = [MESSAGE_HEADER]
    for hit in hits:
        detail = f"- 「{hit.matched}」 L{hit.line}: {hit.excerpt}"
        if suggestion := suggestions.get(hit.label):
            detail += f" → {suggestion}"
        lines.append(detail)
    if stop:
        lines.append(STOP_INSTRUCTION)
    return "\n".join(lines)


def main() -> int:
    if len(sys.argv) != 2:
        return 0
    mode = sys.argv[1]
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict) or not (hits := collect_hits(mode, payload)):
            return 0
        reason = format_reason(hits, stop=mode == "stop")
        if mode == "pre-tool":
            output = {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
        else:
            output = {"decision": "block", "reason": reason}
        print(json.dumps(output))
    except (OSError, ValueError, RuntimeError):
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
