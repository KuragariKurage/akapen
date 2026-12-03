import pytest

from akapen.lists import ListItem, read_lists, reader_length, sentence_count
from akapen.matching import mask_markup


def lists(text: str) -> list[tuple[ListItem, ...]]:
    return read_lists(text, mask_markup(text))


def test_items_separated_by_blank_lines_form_one_list() -> None:
    # Arrange
    text = "- First\n\n- Second"

    # Act
    (items,) = lists(text)

    # Assert
    assert [(item.line, item.text) for item in items] == [(1, "First"), (3, "Second")]


def test_adjacent_ordered_and_unordered_items_form_two_lists() -> None:
    # Arrange
    text = "1. First\n2. Second\n- Third\n- Fourth"

    # Act
    ordered, unordered = lists(text)

    # Assert
    assert [item.line for item in ordered if item.ordered] == [1, 2]
    assert [item.line for item in unordered if not item.ordered] == [3, 4]


def test_a_paragraph_at_the_same_indentation_ends_the_list() -> None:
    # Arrange
    text = "  - First\n  Explanation\n  - Second"

    # Act
    (first,), (second,) = lists(text)

    # Assert
    assert first.text == "First"
    assert second.text == "Second"


def test_nested_items_form_their_own_list_and_are_excluded_from_parent_text() -> None:
    # Arrange
    text = "- Parent\n  - Child A\n  - Child B\n  Parent detail\n- Sibling"

    # Act
    (parent, sibling), children = lists(text)

    # Assert
    assert parent.text == "Parent\nParent detail"
    assert sibling.text == "Sibling"
    assert [child.text for child in children] == ["Child A", "Child B"]


def test_indented_continuation_lines_contribute_sentences_to_the_item() -> None:
    # Arrange
    text = "- A。\n  B。\n    C。"

    # Act
    ((item,),) = lists(text)

    # Assert
    assert item.text == "A。\nB。\nC。"
    assert sentence_count(item) == 3


def test_fenced_and_quoted_list_items_are_not_read() -> None:
    # Arrange
    text = "```markdown\n- Fenced\n```\n  > - Quoted\n- Visible"

    # Act
    ((item,),) = lists(text)

    # Assert
    assert (item.line, item.text) == (5, "Visible")


def test_alternative_markers_checkboxes_and_tab_indented_nested_items_are_read() -> (
    None
):
    # Arrange
    text = "* First\n+ Second\n\t- Child\n- [ ] Pending\n- [x] Done\n1) Step"

    # Act
    unordered, (child,), (step,) = lists(text)

    # Assert
    assert [item.text for item in unordered] == ["First", "Second", "Pending", "Done"]
    assert all(not item.ordered for item in unordered)
    assert (child.line, child.text, child.ordered) == (3, "Child", False)
    assert (step.line, step.text, step.ordered) == (6, "Step", True)


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        pytest.param("A。B。C。", 3, id="three_complete_sentences"),
        pytest.param("A。B。", 2, id="two_complete_sentences"),
        pytest.param("A。B。C", 3, id="trailing_text_counts_as_a_sentence"),
        pytest.param("A？B！C?D!", 4, id="question_and_exclamation_marks_count"),
        pytest.param("A「B。C。D", 3, id="an_unclosed_quote_leaves_marks_visible"),
    ],
)
def test_items_count_visible_sentence_marks_and_trailing_text(
    content: str, expected: int
) -> None:
    # Arrange
    ((item,),) = lists(f"- {content}")

    # Act
    count = sentence_count(item)

    # Assert
    assert count == expected


@pytest.mark.parametrize(
    "content",
    [
        pytest.param("A？！B。", id="fullwidth_mixed_marks"),
        pytest.param("A!?B。", id="ascii_mixed_marks"),
        pytest.param("A？？B。", id="repeated_question_marks"),
    ],
)
def test_an_item_with_adjacent_question_and_exclamation_marks_counts_two_sentences(
    content: str,
) -> None:
    # Arrange
    ((item,),) = lists(f"- {content}")

    # Act
    count = sentence_count(item)

    # Assert
    assert count == 2


def test_repeated_periods_and_trailing_text_count_as_three_sentences() -> None:
    # Arrange
    ((item,),) = lists("- A。。B。C")

    # Act
    count = sentence_count(item)

    # Assert
    assert count == 3


def test_an_item_with_three_marks_separated_by_text_counts_three_sentences() -> None:
    # Arrange
    ((item,),) = lists("- A！B？C。")

    # Act
    count = sentence_count(item)

    # Assert
    assert count == 3


@pytest.mark.parametrize(
    "content",
    [
        pytest.param("選択肢は`A。B！`の二つ", id="code_span"),
        pytest.param("`A。B！`", id="code_span_only"),
        pytest.param("選択肢は（A。B！）の二つ", id="fullwidth_parentheses"),
        pytest.param("選択肢は(A。B！)の二つ", id="parentheses"),
        pytest.param("選択肢は「A。B！」の二つ", id="single_quotes"),
        pytest.param("選択肢は『A。B！』の二つ", id="double_quotes"),
    ],
)
def test_an_item_with_sentence_marks_only_in_code_brackets_or_quotes_counts_once(
    content: str,
) -> None:
    # Arrange
    ((item,),) = lists(f"- {content}")

    # Act
    count = sentence_count(item)

    # Assert
    assert count == 1


def test_an_item_with_marks_only_in_a_quote_longer_than_eight_characters_counts_once() -> (
    None
):
    # Arrange
    ((item,),) = lists("- 「優先順位を決める。全員で共有する！」という意見")

    # Act
    count = sentence_count(item)

    # Assert
    assert count == 1


def test_a_quote_continuing_on_the_next_line_hides_its_sentence_marks() -> None:
    # Arrange
    ((item,),) = lists("- 「優先順位を決める。\n  全員で共有する！」という意見")

    # Act
    count = sentence_count(item)

    # Assert
    assert count == 1


@pytest.mark.parametrize(
    "target",
    [
        pytest.param("./docs/long/path.md", id="plain_relative_target"),
        pytest.param(
            "<./docs/long/path(.md>", id="angle_delimited_target_with_parenthesis"
        ),
    ],
)
def test_a_link_with_a_long_relative_target_adds_only_its_five_label_characters(
    target: str,
) -> None:
    # Arrange
    ((item,),) = lists(f"- [guide]({target})")

    # Act
    length = reader_length(item)

    # Assert
    assert length == 5


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        pytest.param("https://example.com/long/path", 0, id="bare_url_adds_nothing"),
        pytest.param("<span title='item'>", 0, id="html_tag_adds_nothing"),
        pytest.param("`guide`", 5, id="inline_code_text_counts"),
        pytest.param("./docs/guide.md", 15, id="bare_file_path_counts"),
    ],
)
def test_item_length_counts_reader_visible_characters(
    content: str, expected: int
) -> None:
    # Arrange
    ((item,),) = lists(f"- {content}")

    # Act
    length = reader_length(item)

    # Assert
    assert length == expected
