import json
import re
import tomllib
from pathlib import Path

import pytest
from support import TEMPLATE_RULES, run_hook

from akapen.matching import Hit, detecting, find_hits
from akapen.rules import Rule, load_rules

USAGE_LABEL = "見出しを文にする"
USAGE_PATTERN = "^#{1,6} .+ました$"
USAGE_RULES_TOML = (
    f"[[usage]]\nlabel = \"{USAGE_LABEL}\"\npattern = '{USAGE_PATTERN}'\n"
    'suggestion = "名詞句にします。"\nhits = ["## 結果を確認しました"]\n'
)
TEMPLATE = load_rules(TEMPLATE_RULES)


def template_hits(text: str) -> list[Hit]:
    return find_hits(
        text,
        rules=detecting(TEMPLATE.words),
        usage_rules=detecting(TEMPLATE.usages),
    )


def rule_examples(key: str) -> list[tuple[str, str]]:
    data = tomllib.loads(TEMPLATE_RULES.read_text(encoding="utf-8"))
    return [
        (entry["label"], sentence)
        for kind in ("word", "usage")
        for entry in data.get(kind, [])
        if "pattern" in entry or "check" in entry
        for sentence in entry.get(key, [])
    ]


@pytest.mark.parametrize(("label", "sentence"), rule_examples("hits"))
def test_every_hits_example_is_reported_with_its_label(
    label: str, sentence: str
) -> None:
    # Arrange
    text = sentence
    expected_labels = (
        [label, "60 字以上の文"]
        if label == "項目の長さが不ぞろいな箇条書き"
        else [label]
    )

    # Act
    hits = template_hits(text)

    # Assert
    assert [hit.label for hit in hits] == expected_labels


@pytest.mark.parametrize(("label", "sentence"), rule_examples("misses"))
def test_every_misses_example_is_not_reported_with_its_label(
    label: str, sentence: str
) -> None:
    # Arrange
    text = sentence

    # Act
    hits = template_hits(text)

    # Assert
    assert label not in [hit.label for hit in hits]


@pytest.mark.parametrize(
    "text",
    [
        "Use `版`.",
        "Use ``a ` 版``.",
        "Use ``a\n版``.",
        "```markdown\n版\n```",
        "~~~~md\n~~~\n版\n~~~~",
        "   > 版",
        "Docs: https://example.com/版",
        "参照先はhttps://example.com/版",
        "Docs: https://example.com/path(版)",
        "Docs: https://example.com/?tags[]=版",
        "[Docs](https://example.com/版)",
        "<https://example.com/版>",
    ],
)
def test_ignores_markdown_code_quotes_and_urls(text: str) -> None:
    # Arrange
    markdown = text

    # Act
    hits = template_hits(markdown)

    # Assert
    assert hits == []


def test_reports_no_hits_in_empty_text() -> None:
    # Arrange
    text = ""

    # Act
    hits = template_hits(text)

    # Assert
    assert hits == []


def test_reports_all_hits_in_source_order_with_line_numbers() -> None:
    # Arrange
    text = "版と関所\n> 床\n" + "a" * 49 + "この場合にはテストが落ちる"

    # Act
    hits = template_hits(text)

    # Assert
    assert [(hit.line, hit.matched) for hit in hits] == [
        (1, "版"),
        (1, "関所"),
        (3, "落ち"),
        (3, "62 字"),
    ]
    assert hits[0].excerpt == "版と関所"
    assert len(hits[2].excerpt) <= 40 and "落ち" in hits[2].excerpt


def test_an_exclusion_only_suppresses_the_match_it_overlaps() -> None:
    # Arrange
    text = "新版の出版"

    # Act
    hits = template_hits(text)

    # Assert
    assert [hit.matched for hit in hits] == ["版"]


def test_ignores_hidden_html_content_and_reports_visible_text() -> None:
    # Arrange
    html = (
        '<SCRIPT>const x = "`版";</SCRIPT><style>.版{}</style>\n'
        '<pre><code>版</code>版</pre><code title="a>b">版</code>\n'
        '<p title="ここ > 版">clean</p>'
    )

    # Act
    hidden = template_hits(html)
    visible = template_hits(html + "<p>新版</p>")

    # Assert
    assert hidden == []
    assert [(hit.line, hit.matched) for hit in visible] == [(3, "版")]


def test_ignores_nested_html_and_still_scans_the_following_text() -> None:
    # Arrange
    html = (
        '<pre><!-- </pre> --><script>const x = "</pre>";</script>'
        "<code><code>版</code>床</code>網</pre><p>関所</p>"
    )

    # Act
    hits = template_hits(html)

    # Assert
    assert [hit.matched for hit in hits] == ["関所"]


def test_escaped_backticks_do_not_hide_visible_text() -> None:
    # Arrange
    markdown = r"\`版\`"

    # Act
    hits = template_hits(markdown)

    # Assert
    assert [hit.matched for hit in hits] == ["版"]


def test_inline_code_at_the_start_of_a_line_keeps_following_text_visible() -> None:
    # Arrange
    markdown = "```網``` と 版\n関所"

    # Act
    hits = template_hits(markdown)

    # Assert
    assert [(hit.line, hit.matched) for hit in hits] == [(1, "版"), (2, "関所")]


STANDALONE_RULES_TOML = """
[[word]]
label = "区切り"
pattern = "単位"
filter = "standalone-noun"
suggestion = "まとまり"
hits = ["判定の単位を変える"]
"""


@pytest.mark.parametrize(
    ("text", "reported"),
    [
        ("判定の単位を変える", True),
        ("単位で比べる", True),
        ("ファイル  単位を指定する。", True),
        ("、単位を指定する。", True),
        ("ステップ単位で", False),
        ("ファイル 単位で", False),
        ("𠮷単位で", False),
        ("A単位で", False),
        ("ー単位で", False),
        ("ﾌｧｲﾙ単位で", False),
        ("単位は ms です", False),
        ("時間の単位", False),
        ("単位は（秒）", False),
        ("単位はピクセルです", False),
    ],
)
def test_standalone_noun_filter_keeps_unit_compound_and_measurement_results(
    tmp_path: Path, text: str, reported: bool
) -> None:
    # Arrange
    path = tmp_path / "rules.toml"
    path.write_text(STANDALONE_RULES_TOML, encoding="utf-8")
    rule_set = load_rules(path)

    # Act
    hits = find_hits(text, rules=rule_set.words, usage_rules=())

    # Assert
    assert [hit.label for hit in hits] == (["区切り"] if reported else [])


def test_hook_run_from_an_unrelated_directory_reads_rules_from_akapen_rules(
    tmp_path: Path,
) -> None:
    # Arrange
    rules = tmp_path / "rules.toml"
    rules.write_text(
        '[[word]]\nlabel = "検証語"\npattern = "検証語"\nsuggestion = "別の語"\n'
        'hits = ["検証語を使う"]\n',
        encoding="utf-8",
    )

    # Act
    stdout = run_hook("prompt", "{}", rules)

    # Assert
    context = json.loads(stdout)["hookSpecificOutput"]["additionalContext"]
    assert context.endswith(": 検証語")


def test_usage_rules_match_visible_headings_without_matching_normal_lines(
    tmp_path: Path,
) -> None:
    # Arrange
    path = tmp_path / "rules.toml"
    path.write_text(USAGE_RULES_TOML, encoding="utf-8")
    usage_rules = load_rules(path).usages
    heading = "## 結果を確認しました"
    normal = "結果を確認しました"
    text = f"{heading}\n{normal}\n> {heading}\n```md\n{heading}\n```"

    # Act
    hits = find_hits(text, rules=(), usage_rules=usage_rules)

    # Assert
    assert [(hit.line, hit.label) for hit in hits] == [(1, USAGE_LABEL)]


def run_usage_hook(mode: str, payload: dict[str, str], rules: Path) -> str:
    return run_hook(mode, json.dumps(payload), rules)


def test_stop_reminds_once_using_the_usage_label_instead_of_the_matched_heading(
    tmp_path: Path,
) -> None:
    # Arrange
    path = tmp_path / "rules.toml"
    path.write_text(USAGE_RULES_TOML, encoding="utf-8")
    session = {"session_id": "usage-session"}

    # Act
    stopped = run_usage_hook(
        "stop",
        {
            **session,
            "last_assistant_message": "## 結果を確認しました\n## 手順を見直しました",
        },
        path,
    )
    prompted = json.loads(run_usage_hook("prompt", session, path))
    prompted_again = json.loads(run_usage_hook("prompt", session, path))

    # Assert
    context = prompted["hookSpecificOutput"]["additionalContext"].splitlines()
    assert not stopped
    assert len(context) == 3 and context[2].endswith(
        f"`{USAGE_LABEL}` → 名詞句にします。"
    )
    assert "結果を確認しました" not in context[2]
    assert (
        prompted_again["hookSpecificOutput"]["additionalContext"].splitlines()
        == context[:2]
    )


SENTENCE_RULE = Rule(
    kind="usage",
    label="Long list item",
    suggestion="Use shorter items",
    check="list-item-sentences",
    threshold=3,
    reason_pattern=re.compile("ので、"),
    reason_suggestion="Explain the reason in a paragraph",
)
RATIO_RULE = Rule(
    kind="usage",
    label="Uneven list",
    suggestion="Use items of similar length",
    check="list-length-ratio",
    threshold=4,
    min_length=100,
)


def test_a_three_sentence_item_is_reported_by_list_item_sentences() -> None:
    # Arrange
    item = "A。B。C。"

    # Act
    hits = find_hits(f"- {item}", rules=(), usage_rules=(SENTENCE_RULE,))

    # Assert
    assert hits == [Hit(1, SENTENCE_RULE.label, "3 文", item)]


def test_a_two_sentence_item_is_not_reported() -> None:
    # Arrange
    text = "- A。B。\n- C。D。E。"

    # Act
    hits = find_hits(text, rules=(), usage_rules=(SENTENCE_RULE,))

    # Assert
    assert [hit.line for hit in hits] == [2]


def test_a_five_sentence_item_with_code_spans_between_sentences_reports_five() -> None:
    # Arrange
    item = "A。`one!`を使う。`two?`を開く。`three。`を確認する。結果を残す。"

    # Act
    hits = find_hits(f"- {item}", rules=(), usage_rules=(SENTENCE_RULE,))

    # Assert
    assert [(hit.line, hit.matched) for hit in hits] == [(1, "5 文")]


def test_two_sentence_marks_plus_trailing_text_are_reported_as_three_sentences() -> (
    None
):
    # Arrange
    text = "- A。B。C"

    # Act
    hits = find_hits(text, rules=(), usage_rules=(SENTENCE_RULE,))

    # Assert
    assert [(hit.line, hit.matched) for hit in hits] == [(1, "3 文")]


def test_a_one_sentence_parent_is_not_reported_for_its_nested_items() -> None:
    # Arrange
    text = "- Parent。\n  - A。B。C。\n  - D。E。F。"

    # Act
    hits = find_hits(text, rules=(), usage_rules=(SENTENCE_RULE,))

    # Assert
    assert [(hit.line, hit.matched) for hit in hits] == [(2, "3 文"), (3, "3 文")]


def test_a_fourfold_ratio_with_a_100_character_item_reports_once_at_the_longest() -> (
    None
):
    # Arrange
    text = f"- {'A' * 25}\n- {'B' * 100}\n- {'C' * 50}"

    # Act
    hits = find_hits(text, rules=(), usage_rules=(RATIO_RULE,))

    # Assert
    assert hits == [Hit(2, RATIO_RULE.label, "4.0 倍", "B" * 40)]


def test_a_99_character_longest_item_is_not_reported_even_above_the_ratio_threshold() -> (
    None
):
    # Arrange
    text = f"- {'A' * 24}\n- {'B' * 99}"
    without_minimum = Rule(
        kind="usage",
        label=RATIO_RULE.label,
        suggestion=RATIO_RULE.suggestion,
        check="list-length-ratio",
        threshold=4,
    )

    # Act
    hits = find_hits(text, rules=(), usage_rules=(RATIO_RULE,))
    unrestricted_hits = find_hits(text, rules=(), usage_rules=(without_minimum,))

    # Assert
    assert hits == []
    assert [(hit.line, hit.matched) for hit in unrestricted_hits] == [(2, "4.1 倍")]


def test_a_one_item_list_is_not_reported_by_list_length_ratio() -> None:
    # Arrange
    item = f"- {'A' * 100}"
    rule = Rule(
        kind="usage",
        label="Uneven list",
        suggestion="Use items of similar length",
        check="list-length-ratio",
        threshold=1,
    )

    # Act
    single = find_hits(item, rules=(), usage_rules=(rule,))
    pair = find_hits(f"{item}\n{item}", rules=(), usage_rules=(rule,))

    # Assert
    assert single == []
    assert [(hit.line, hit.matched) for hit in pair] == [(1, "1.0 倍")]


def test_an_ordered_procedure_with_one_long_step_reports_the_uneven_list() -> None:
    # Arrange
    text = f"1. {'A' * 25}\n2. {'B' * 100}"

    # Act
    hits = find_hits(text, rules=(), usage_rules=(RATIO_RULE,))

    # Assert
    assert [(hit.line, hit.matched) for hit in hits] == [(2, "4.0 倍")]


@pytest.mark.parametrize(
    ("text", "advice"),
    [
        pytest.param(
            "- 急ぐので、先に送る。明日返事を待つ。来週まとめる。",
            "Explain the reason in a paragraph",
            id="reason_marker_selects_reason_suggestion",
        ),
        pytest.param(
            "- 先に送る。明日返事を待つ。来週まとめる。",
            None,
            id="no_reason_marker_leaves_advice_unset",
        ),
    ],
)
def test_a_structure_hit_carries_reason_advice_only_when_the_marker_matches(
    text: str, advice: str | None
) -> None:
    # Arrange
    rule = SENTENCE_RULE

    # Act
    (hit,) = find_hits(text, rules=(), usage_rules=(rule,))

    # Assert
    assert hit.advice == advice


@pytest.mark.parametrize(
    "item",
    [
        pytest.param("- ", id="empty_item"),
        pytest.param("- https://example.com", id="bare_url_item"),
    ],
)
def test_an_empty_or_bare_url_item_does_not_cause_an_unevenness_report(
    item: str,
) -> None:
    # Arrange
    first = f"- {'A' * 100}"
    second = f"- {'B' * 100}"
    short = f"- {'C' * 25}"

    # Act
    even = find_hits(f"{first}\n{item}\n{second}", rules=(), usage_rules=(RATIO_RULE,))
    uneven = find_hits(f"{first}\n{item}\n{short}", rules=(), usage_rules=(RATIO_RULE,))

    # Assert
    assert even == []
    assert [(hit.line, hit.matched) for hit in uneven] == [(1, "4.0 倍")]


def test_crlf_and_lf_produce_the_same_reports_in_line_order() -> None:
    # Arrange
    body = f"Intro\n\n- A。B。C。\n\nDetails\n\n- {'D' * 25}\n- {'E' * 100}"
    rules = (RATIO_RULE, SENTENCE_RULE)

    # Act
    lf = find_hits(body, rules=(), usage_rules=rules)
    crlf = find_hits(body.replace("\n", "\r\n"), rules=(), usage_rules=rules)

    # Assert
    assert [(hit.line, hit.matched) for hit in lf] == [(3, "3 文"), (8, "4.0 倍")]
    assert crlf == lf


@pytest.mark.parametrize(
    "block",
    [
        pytest.param(f"  > - {'X' * 150}", id="quoted_list"),
        pytest.param(f"  ~~~\n  - {'X' * 150}\n  ~~~", id="fenced_list"),
        pytest.param(f"  <pre>\n  - {'X' * 150}\n  </pre>", id="html_code_block"),
    ],
)
def test_an_indented_code_or_quoted_list_does_not_make_its_parent_list_uneven(
    block: str,
) -> None:
    # Arrange
    text = f"- First\n{block}\n- Other"

    # Act
    hits = find_hits(text, rules=(), usage_rules=(RATIO_RULE,))

    # Assert
    assert hits == []


@pytest.fixture
def sentence_rules(tmp_path: Path) -> Path:
    path = tmp_path / "rules.toml"
    path.write_text(
        '[[usage]]\nlabel = "Long sentence"\ncheck = "sentence-length"\n'
        'threshold = 100\nsuggestion = "Split the sentence"\n'
        'reason_pattern = "が、"\nreason_suggestion = "Split at the conjunction"\n'
        f'hits = ["{"確" * 100}。"]\n',
        encoding="utf-8",
    )
    return path


def sentence_hits_for(text: str, rules_path: Path) -> list[Hit]:
    rules = load_rules(rules_path)
    return find_hits(text, rules=rules.words, usage_rules=rules.usages)


def test_a_100_character_sentence_is_reported_at_threshold_100_with_its_length(
    sentence_rules: Path,
) -> None:
    # Arrange
    text = "確" * 100 + "。"

    # Act
    hits = sentence_hits_for(text, sentence_rules)

    # Assert
    assert hits == [Hit(1, "Long sentence", "100 字", "確" * 40)]


def test_a_99_character_sentence_is_not_reported_at_threshold_100(
    sentence_rules: Path,
) -> None:
    # Arrange
    text = "確" * 99 + "。"

    # Act
    hits = sentence_hits_for(text, sentence_rules)

    # Assert
    assert hits == []


def test_two_60_character_sentences_on_one_line_are_not_reported_at_threshold_100(
    sentence_rules: Path,
) -> None:
    # Arrange
    text = "確" * 60 + "。" + "認" * 60 + "。"

    # Act
    hits = sentence_hits_for(text, sentence_rules)

    # Assert
    assert hits == []


def test_a_long_sentence_with_code_spans_is_reported_and_counts_the_code_text(
    sentence_rules: Path,
) -> None:
    # Arrange
    text = "確" * 40 + "`result?`" + "認" * 35 + "`status`" + "済" * 12 + "。"

    # Act
    hits = sentence_hits_for(text, sentence_rules)

    # Assert
    assert hits == [Hit(1, "Long sentence", "100 字", "確" * 40)]


@pytest.mark.parametrize("linked", [True, False], ids=["link-target", "bare-url"])
def test_a_sentence_long_only_by_a_link_target_or_a_bare_url_is_not_reported(
    sentence_rules: Path, linked: bool
) -> None:
    # Arrange
    url = "https://example.test/" + "path" * 30
    text = f"予定は[こちら]({url})です。" if linked else f"予定は {url} です。"

    # Act
    hits = sentence_hits_for(text, sentence_rules)

    # Assert
    assert hits == []


@pytest.mark.parametrize("markup", ["# {}", "  | {} |", "> {}", "```\n{}\n```"])
def test_a_long_heading_table_row_quoted_line_or_code_block_line_is_not_reported(
    sentence_rules: Path, markup: str
) -> None:
    # Arrange
    text = markup.format("確" * 110 + "。")

    # Act
    hits = sentence_hits_for(text, sentence_rules)

    # Assert
    assert hits == []


def test_a_long_line_without_japanese_is_not_reported(sentence_rules: Path) -> None:
    # Arrange
    text = "A" * 120

    # Act
    hits = sentence_hits_for(text, sentence_rules)

    # Assert
    assert hits == []


def test_a_long_second_sentence_in_a_list_item_is_reported_at_the_item_line(
    sentence_rules: Path,
) -> None:
    # Arrange
    text = "予定です。\n\n- [x] 案を選ぶ。" + "認" * 100 + "。"

    # Act
    hits = sentence_hits_for(text, sentence_rules)

    # Assert
    assert hits == [Hit(3, "Long sentence", "100 字", "認" * 40)]


def test_a_long_sentence_split_across_two_lines_is_not_reported(
    sentence_rules: Path,
) -> None:
    # Arrange
    text = "確" * 60 + "\n" + "認" * 60 + "。"

    # Act
    hits = sentence_hits_for(text, sentence_rules)

    # Assert
    assert hits == []


@pytest.mark.parametrize(
    ("marker", "advice"),
    [("が、", "Split at the conjunction"), ("ので", None), ("`が、`", None)],
)
def test_a_sentence_length_hit_carries_reason_advice_only_when_the_marker_matches(
    sentence_rules: Path, marker: str, advice: str | None
) -> None:
    # Arrange
    text = "確" * 50 + marker + "認" * 48 + "。"

    # Act
    hits = sentence_hits_for(text, sentence_rules)

    # Assert
    assert hits == [Hit(1, "Long sentence", "100 字", "確" * 40, advice)]


@pytest.mark.parametrize("warn_first", [True, False])
def test_a_sentence_matching_two_length_rules_is_reported_once_by_the_higher_threshold(
    sentence_rules: Path, warn_first: bool
) -> None:
    # Arrange
    required = sentence_rules.read_text(encoding="utf-8")
    warning = required.replace("Long sentence", "Advisory length").replace(
        "threshold = 100", 'threshold = 60\nlevel = "warn"'
    )
    both = warning + required if warn_first else required + warning
    sentence_rules.write_text(
        both + required.replace("Long sentence", "Equal threshold"), encoding="utf-8"
    )
    text = "確" * 120 + "。"

    # Act
    hits = sentence_hits_for(text, sentence_rules)

    # Assert
    assert hits == [Hit(1, "Long sentence", "120 字", "確" * 40)]


def test_a_100_character_line_without_a_final_mark_is_reported(
    sentence_rules: Path,
) -> None:
    # Arrange
    text = "確" * 100

    # Act
    hits = sentence_hits_for(text, sentence_rules)

    # Assert
    assert hits == [Hit(1, "Long sentence", "100 字", "確" * 40)]


def test_crlf_line_endings_give_the_same_sentence_reports_and_line_numbers(
    sentence_rules: Path,
) -> None:
    # Arrange
    lf = f"# {'確' * 100}\n\n{'認' * 100}。\n- {'済' * 101}\n"
    crlf = lf.replace("\n", "\r\n")

    # Act
    lf_hits = sentence_hits_for(lf, sentence_rules)
    crlf_hits = sentence_hits_for(crlf, sentence_rules)

    # Assert
    assert (
        crlf_hits
        == lf_hits
        == [
            Hit(3, "Long sentence", "100 字", "認" * 40),
            Hit(4, "Long sentence", "101 字", "済" * 40),
        ]
    )
