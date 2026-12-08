"""Recognize shared Markdown and HTML markup spans."""

import re

JAPANESE = re.compile(r"[々ぁ-ゖァ-ヺーｦ-ﾟ㐀-䶿一-鿿豈-﫿\U00020000-\U000323af]")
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
