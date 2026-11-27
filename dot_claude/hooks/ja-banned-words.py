import fcntl
import json
import os
import re
import sys
import tempfile
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn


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
    rule(
        "段（手順やステップの意味）",
        r"(?:(?<![㐀-鿿豈-﫿々])|(?<=[一二三四五六七八九十何]))"
        r"段(?=目|$|[^㐀-鿿豈-﫿々ァ-ヶー])",
        "一段と",
    ),
    rule("片方", r"片方"),
    rule("部品（システムの構成要素の意味）", r"部品"),
    rule("終端（イベントやストリームの最後の意味）", r"終端", "終端記号", "終端抵抗"),
    rule(
        "通し（最初から最後までの確認の意味）",
        r"(?<![見素目])通し(?=で|は|テスト|の(?:確認|テスト|検証|動作|流れ))",
    ),
    rule(
        "表（データベースのテーブルの意味）",
        r"(?:DB|データベース|監査|専用|管理|中間|一時|集計)の表|表を正に",
    ),
    rule(
        "鍵（資格情報や認証情報の意味）",
        r"鍵",
        "公開鍵",
        "秘密鍵",
        "暗号鍵",
        "共通鍵",
        "鍵ペア",
        "鍵長",
        "鍵になる",
        "鍵を握",
        "鍵となる",
    ),
    rule("警報", r"警報"),
    rule("向き先", r"向き先"),
    rule("突き合わせ", r"突き合わ"),
    rule("置き場、置き場所", r"置き場"),
    rule("穴（抜けや欠陥の意味）", r"穴", "落とし穴", "穴埋め", "抜け穴"),
    rule("仕込む、仕込み", r"仕込"),
    rule("巻き戻す、巻き戻し", r"巻き戻"),
    rule("素の（拡張や加工のないものの意味）", r"(?<![㐀-鿿豈-﫿々])素の"),
    rule("道具", r"道具"),
    rule("通りすがり", r"通りすがり"),
    rule("閉じ込める", r"閉じ込"),
)
USAGE_RULES: tuple[Rule, ...] = (
    rule("太字ラベルの箇条書き", r"^\s*(?:[-*+]|\d+\.)\s+\*\*[^*\n]+\*\*\s*[:：]"),
    rule(
        "「形」でぼかす",
        r"(?:という|[うくぐすつぬぶむる]|た|だ)形(?:で|に|です|にな|を取)",
    ),
    rule(
        "見出しに文や説明を続ける",
        r"^#{1,6}\s+(?:[^\n（(]*[:：]\s*\S|[^\n（(]*、)",
    ),
    rule(
        "範囲をぼかす「まわり」",
        r"(?:(?<=[ァ-ヶー㐀-鿿A-Za-z0-9])|(?<=[ァ-ヶー㐀-鿿A-Za-z0-9] ))(?:まわり|周り)",
    ),
    rule("決まり文句の書き出し", r"^\s*(?:1 ?点|一点|ひとつ|一つ)、"),
    rule("太字の行を見出しにする", r"^\s*\*\*[^*\n]+\*\*[:：]?\s*$"),
    rule(
        "文全体を太字にする",
        r"(?:^|(?<=[\s、。（(「『:：]))\*\*(?=\S)[^*\n]+[。！？]\*\*",
    ),
    rule("「次のとおりです」の予告", r"(?:次|以下)の(?:とおり|通り)(?:です|でした|。)"),
)
SUGGESTION_TABLES = (
    ("書かない語", "意味に合わせた書き方"),
    ("しない書き方", "代わりの書き方"),
)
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
PUBLISH_COMMAND = re.compile(r"\bgh\s+(pr|issue)\s+(create|edit|comment)\b")
EXCERPT_LENGTH = 40
LABEL_LIMIT = 40
SUGGESTION_LIMIT = 120
POST_EDIT_FIELDS = {"Write": "content", "Edit": "new_string"}
PATCH_FILE_HEADERS = {"*** Add File", "*** Update File", "*** Delete File"}
DOCUMENT_SUFFIXES = {".md", ".mdx", ".markdown", ".txt", ".html", ".htm"}
EXCLUDED_DIRECTORIES = {"node_modules", ".git", "dist", "build"}
EXCLUDED_FILES = {
    "ja-banned-words.md",
    "ja-banned-words.py",
    "test_ja_banned_words.py",
    "ja_words_review_page.html",
}
MESSAGE_HEADER = (
    "禁止語が含まれています（~/.claude/rules/ja-banned-words.md）。"
    "表に従って書き直してください。"
)
PROMPT_HEADER = "日本語で書くときは次の語を使わない（言い換えは ~/.claude/rules/ja-banned-words.md の表）: "
USAGE_PROMPT_HEADER = "次の書き方をしない: "
PREVIOUS_HITS_HEADER = (
    "前回の返答で次の語を使った。前の返答は言い直さず、今回から使わない: "
)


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
        rule_entry.label == STANDALONE_UNIT_LABEL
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
            for match in rule_entry.pattern.finditer(visible, *segment.span()):
                start, end = match.span()
                if is_excluded(rule_entry, line, start, end):
                    continue
                excerpt_start = max(0, start - (EXCERPT_LENGTH - (end - start)) // 2)
                excerpt = line[excerpt_start : excerpt_start + EXCERPT_LENGTH].strip()
                hits.append((start, Hit(number, rule_entry.label, match[0], excerpt)))
    return [hit for _, hit in sorted(hits, key=lambda entry: entry[0])]


def find_hits(
    text: str,
    *,
    rules: tuple[Rule, ...] = RULES,
    usage_rules: tuple[Rule, ...] = USAGE_RULES,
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


def table_cells(line: str) -> list[str]:
    row = line.strip()
    if not row.startswith("|") or not row.endswith("|"):
        return []
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", row[1:-1])]


def table_suggestions(lines: Iterator[str]) -> dict[str, str]:
    separator = table_cells(next(lines, ""))
    if len(separator) != 2 or any(
        not re.fullmatch(r":?-+:?", cell) for cell in separator
    ):
        raise ValueError("Invalid suggestion table separator")

    suggestions = {}
    for line in lines:
        cells = table_cells(line)
        if not cells:
            break
        if len(cells) != 2 or not all(cells) or cells[0] in suggestions:
            raise ValueError("Invalid suggestion table row")
        label, suggestion = cells
        # Rows reach every prompt, so a runaway row is cut instead of passed on whole.
        suggestions[label[:LABEL_LIMIT]] = suggestion.replace(r"\|", "|")[
            :SUGGESTION_LIMIT
        ]
    return suggestions


def load_suggestion_tables(
    rule_path: Path | None = None,
) -> tuple[dict[str, str], dict[str, str]] | None:
    try:
        path = rule_path or Path(
            os.environ.get("JA_BANNED_WORDS_RULE")
            or Path.home() / ".claude/rules/ja-banned-words.md"
        )
        path = path.expanduser()
        if not path.is_file():
            return None
        lines = iter(path.read_text(encoding="utf-8").splitlines())
    except (OSError, ValueError, RuntimeError):
        return None

    tables = {header: {} for header in SUGGESTION_TABLES}
    try:
        for line in lines:
            header = tuple(table_cells(line))
            if header in tables:
                tables[header].update(table_suggestions(lines))
    except ValueError:
        return {}, {}
    word_header, usage_header = SUGGESTION_TABLES
    return tables[word_header], tables[usage_header]


def load_suggestions(rule_path: Path | None = None) -> dict[str, str]:
    words, usages = load_suggestion_tables(rule_path) or ({}, {})
    return words | usages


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


def collect_hits(
    mode: str,
    payload: dict[str, object],
    *,
    rules: tuple[Rule, ...] = RULES,
    usage_rules: tuple[Rule, ...] = USAGE_RULES,
) -> list[Hit]:
    if mode == "stop":
        return find_hits(stop_text(payload), rules=rules, usage_rules=usage_rules)

    tool_name, tool_input = payload.get("tool_name"), payload.get("tool_input")
    if not isinstance(tool_name, str) or not isinstance(tool_input, dict):
        return []
    if mode == "post-edit":
        texts = post_edit_texts(tool_name, tool_input)
    elif mode == "pre-tool":
        texts = pre_tool_texts(tool_name, tool_input)
    else:
        return []
    return [
        hit
        for text in texts
        for hit in find_hits(text, rules=rules, usage_rules=usage_rules)
    ]


def format_reason(hits: list[Hit]) -> str:
    suggestions = load_suggestions()
    lines = [MESSAGE_HEADER]
    for hit in hits:
        detail = f"- 「{hit.matched}」 L{hit.line}: {hit.excerpt}"
        if suggestion := suggestions.get(hit.label):
            detail += f" → {suggestion}"
        lines.append(detail)
    return "\n".join(lines)


def session_record_path(sid: str) -> Path:
    override = os.environ.get("JA_BANNED_WORDS_STATE_DIR")
    directory = (
        Path(override) if override else Path(tempfile.gettempdir()) / "ja-banned-words"
    )
    filename = re.sub(r"[^A-Za-z0-9_-]", "_", sid)
    return directory / f"{filename}.json"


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
    payload: dict[str, object],
    hits: list[Hit] | None = None,
    *,
    rules: tuple[Rule, ...] = RULES,
    usage_rules: tuple[Rule, ...] = USAGE_RULES,
) -> dict[str, str]:
    sid = payload.get("session_id")
    if not isinstance(sid, str) or not sid:
        return {}
    patterns = {entry.label: entry.pattern for entry in rules}
    usage_labels = {entry.label for entry in usage_rules}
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


def reminder_words(rules: tuple[Rule, ...] = RULES) -> str:
    words = (
        part.strip().removeprefix("〜")
        for entry in rules
        for part in re.sub(r"（[^）]*）", "", entry.label).split("、")
    )
    return "、".join(dict.fromkeys(words))


def prompt_output(
    payload: dict[str, object],
    *,
    rules: tuple[Rule, ...] = RULES,
    usage_rules: tuple[Rule, ...] = USAGE_RULES,
) -> dict[str, dict[str, str]]:
    context = PROMPT_HEADER + reminder_words(rules)
    tables = load_suggestion_tables()
    words, usages = tables or ({}, {})
    usage_labels = (
        list(usages) if tables is not None else [rule.label for rule in usage_rules]
    )
    if usage_labels:
        context += "\n" + USAGE_PROMPT_HEADER + " / ".join(usage_labels)
    if record := session_hits(payload, rules=rules, usage_rules=usage_rules):
        suggestions = words | usages
        details = (
            f"`{word}` → {suggestion}"
            if (suggestion := suggestions.get(label))
            else f"`{word}`"
            for word, label in record.items()
        )
        context += "\n" + PREVIOUS_HITS_HEADER + " / ".join(details)
    return {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": context,
        }
    }


def reject_invalid_constant(value: str) -> NoReturn:
    raise ValueError(value)


def main(
    *,
    rules: tuple[Rule, ...] = RULES,
    usage_rules: tuple[Rule, ...] = USAGE_RULES,
) -> int:
    if len(sys.argv) != 2:
        return 0
    mode = sys.argv[1]
    try:
        payload = json.load(sys.stdin, parse_constant=reject_invalid_constant)
        if not isinstance(payload, dict):
            return 0
        if mode == "prompt":
            print(
                json.dumps(prompt_output(payload, rules=rules, usage_rules=usage_rules))
            )
            return 0
        if not (
            hits := collect_hits(mode, payload, rules=rules, usage_rules=usage_rules)
        ):
            return 0
        if mode == "stop":
            session_hits(payload, hits, rules=rules, usage_rules=usage_rules)
            return 0
        reason = format_reason(hits)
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
