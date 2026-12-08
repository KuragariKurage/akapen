import pytest

from akapen.matching import mask_markup
from akapen.sentences import Sentence, read_sentences, sentence_length


def test_a_line_with_two_sentences_gives_two_sentences_on_that_line() -> None:
    # Arrange
    text = "\n予定を決める。日程を伝える！？"

    # Act
    sentences = read_sentences(text, mask_markup(text))

    # Assert
    assert [(sentence.line, sentence.text) for sentence in sentences] == [
        (2, "予定を決める"),
        (2, "日程を伝える"),
    ]


@pytest.mark.parametrize(
    "parenthetical",
    ["（条件？）", "(条件!)", "「条件。」", "『条件！』", "`result?`"],
    ids=["full-width", "ascii", "quote", "nested-quote", "code"],
)
def test_marks_inside_brackets_quotes_or_a_code_span_do_not_end_the_sentence(
    parenthetical: str,
) -> None:
    # Arrange
    text = f"本文{parenthetical}を読む。次を読む。"

    # Act
    sentences = read_sentences(text, mask_markup(text))

    # Assert
    assert [sentence.text for sentence in sentences] == [
        f"本文{parenthetical}を読む",
        "次を読む",
    ]


def test_a_line_break_ends_the_sentence() -> None:
    # Arrange
    text = "日程を決めて\n参加者に連絡する。"

    # Act
    sentences = read_sentences(text, mask_markup(text))

    # Assert
    assert [(sentence.line, sentence.text) for sentence in sentences] == [
        (1, "日程を決めて"),
        (2, "参加者に連絡する"),
    ]


def test_heading_lines_and_table_rows_are_not_read() -> None:
    # Arrange
    text = "# 日程\n  ###### 詳細\n | 日時 | 会場 |\n日程を決める。"

    # Act
    sentences = read_sentences(text, mask_markup(text))

    # Assert
    assert sentences == [Sentence(4, "日程を決める", "日程を決める")]


def test_quoted_lines_and_fenced_code_blocks_are_not_read() -> None:
    # Arrange
    text = "  > 日程を決める。\n```\n会場を予約する。\n```\n準備を進める。"

    # Act
    sentences = read_sentences(text, mask_markup(text))

    # Assert
    assert sentences == [Sentence(5, "準備を進める", "準備を進める")]


def test_a_list_marker_and_a_task_checkbox_are_not_part_of_the_sentence() -> None:
    # Arrange
    text = "  - [x] 案を選ぶ。\n  2. [ ] 日時を決める。"

    # Act
    sentences = read_sentences(text, mask_markup(text))

    # Assert
    assert [sentence.text for sentence in sentences] == ["案を選ぶ", "日時を決める"]


def test_a_sentence_without_a_japanese_character_is_not_read() -> None:
    # Arrange
    text = "Check the schedule! 次を読む。\n`日程` is a field."

    # Act
    sentences = read_sentences(text, mask_markup(text))

    # Assert
    assert sentences == [Sentence(1, "次を読む", "次を読む")]


def test_code_span_text_counts_toward_the_length() -> None:
    # Arrange
    text = "`status?`を読む。"

    # Act
    (sentence,) = read_sentences(text, mask_markup(text))
    length = sentence_length(sentence)

    # Assert
    assert sentence.text == "`status?`を読む"
    assert sentence.visible == "\0" * len("`status?`") + "を読む"
    assert length == len("status?を読む")


def test_a_link_target_a_bare_url_and_an_html_tag_do_not_count() -> None:
    # Arrange
    text = (
        "[予定](https://example.test/schedule)は<b>確認</b>するhttps://example.test。"
    )

    # Act
    (sentence,) = read_sentences(text, mask_markup(text))
    length = sentence_length(sentence)

    # Assert
    assert length == len("予定は確認する")


def test_closing_marks_and_surrounding_white_space_do_not_count() -> None:
    # Arrange
    text = " \t 予定を決める ！？! \t"

    # Act
    (sentence,) = read_sentences(text, mask_markup(text))
    length = sentence_length(sentence)

    # Assert
    assert sentence.text == "予定を決める"
    assert length == len("予定を決める")


def test_text_without_a_final_mark_is_read_as_one_sentence() -> None:
    # Arrange
    text = "日程を決める"

    # Act
    sentences = read_sentences(text, mask_markup(text))

    # Assert
    assert sentences == [Sentence(1, text, text)]


def test_marks_after_an_unclosed_bracket_still_end_the_sentence() -> None:
    # Arrange
    text = "予定（案を読む。候補『日時を選ぶ。次を読む。"

    # Act
    sentences = read_sentences(text, mask_markup(text))

    # Assert
    assert [sentence.text for sentence in sentences] == [
        "予定（案を読む",
        "候補『日時を選ぶ",
        "次を読む",
    ]


def test_a_hash_without_a_following_space_does_not_start_a_heading() -> None:
    # Arrange
    text = "#123 の日程を決める。"

    # Act
    sentences = read_sentences(text, mask_markup(text))

    # Assert
    assert [sentence.text for sentence in sentences] == ["#123 の日程を決める"]
