import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from support import AKAPEN, TEMPLATE_MARKDOWN, TEMPLATE_RULES, run_hook

from akapen.rules import RulesError, load_rules

USAGE_REMINDER = "次の書き方をしない: "
HOOK_MODES = ("prompt", "post-edit", "pre-tool", "stop")
MARKDOWN_TEMPLATE = (
    "# Title\n\nIntro line.\n\n"
    "<!-- generated:words -->\n| old |\n<!-- /generated:words -->\n\n"
    "Middle prose.\n\n"
    "<!-- generated:usages -->\n<!-- /generated:usages -->\n\n"
    "Closing prose.\n"
)
WORD_ENTRY = (
    '[[word]]\nlabel = "版"\npattern = "版"\nsuggestion = "バージョン"\n'
    'hits = ["新版"]\n'
)
PATTERNLESS_USAGE = '[[usage]]\nlabel = "定型句で始める"\nsuggestion = "要点から書く"\n'


def write_rules(directory: Path, content: str) -> Path:
    path = directory / "rules.toml"
    path.write_text(content, encoding="utf-8")
    return path


def run_render(
    *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*AKAPEN, "render", *args],
        capture_output=True,
        check=False,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=10,
    )


def render_into(directory: Path, rules: Path, markdown: str) -> str:
    path = directory / "rules.md"
    path.write_text(markdown, encoding="utf-8")
    result = run_render("--rules", str(rules), "--output", str(path))
    assert result.returncode == 0, result.stderr
    return path.read_text(encoding="utf-8")


def test_the_real_rules_file_loads_without_validation_errors() -> None:
    # Arrange
    path = TEMPLATE_RULES

    # Act
    rule_set = load_rules(path)

    # Assert
    assert len(rule_set.words) > 0 and len(rule_set.usages) > 0
    assert all(entry.suggestion for entry in rule_set.all)
    assert [entry.label for entry in rule_set.all if entry.level == "warn"] == [
        "太字ラベルの箇条書き",
        "「〜は〜。」を名詞で言い切る",
        "一文に埋もれた 3 つ以上の列挙",
        "60 字以上の文",
        "根拠のないぼかし",
        "「見る」で確認をぼかす",
    ]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (
            WORD_ENTRY + '[[usage]]\nlabel = "版"\nsuggestion = "別"\n',
            "duplicate label '版'",
        ),
        (
            (
                '[[word]]\nlabel = "壊れた"\npattern = "(壊れ"\nsuggestion = "x"\n'
                'hits = ["壊れ"]\n'
            ),
            "pattern does not compile",
        ),
        (
            (
                '[[word]]\nlabel = "語"\npattern = "語"\nfilter = "noun"\n'
                'suggestion = "x"\nhits = ["語"]\n'
            ),
            "unknown filter 'noun'",
        ),
        (
            '[[usage]]\nlabel = "書き方"\nsuggestion = "x"\nhits = ["例"]\n',
            "'hits' requires 'pattern' or 'check'",
        ),
        (
            '[[word]]\nlabel = "語"\npattern = "語"\nsuggestion = "x"\nhits = []\n',
            "'pattern' requires at least one 'hits' example",
        ),
        (
            '[[word]]\nlabel = "語"\nsuggestion = "x"\nnote = "extra"\n',
            "unknown key(s) note",
        ),
    ],
    ids=[
        "duplicate_label_across_word_and_usage",
        "regex_that_does_not_compile",
        "unknown_filter_name",
        "hits_without_pattern",
        "pattern_with_empty_hits",
        "unknown_key_in_an_entry",
    ],
)
def test_loader_rejects_invalid_rules_with_a_validation_error(
    tmp_path: Path, content: str, message: str
) -> None:
    # Arrange
    path = write_rules(tmp_path, content)

    # Act
    with pytest.raises(RulesError) as raised:
        load_rules(path)

    # Assert
    assert message in str(raised.value)


def test_empty_rules_file_loads_to_zero_rules_and_prompt_still_succeeds(
    tmp_path: Path,
) -> None:
    # Arrange
    path = write_rules(tmp_path, "")

    # Act
    rule_set = load_rules(path)
    stdout = run_hook("prompt", "{}", path)

    # Assert
    assert rule_set.all == ()
    context = json.loads(stdout)["hookSpecificOutput"]["additionalContext"]
    assert context.splitlines() == [context]


@pytest.mark.parametrize("mode", HOOK_MODES)
@pytest.mark.parametrize("content", [None, "[[word]\nbroken"], ids=["missing", "bad"])
def test_hook_prints_nothing_when_the_rules_file_is_missing_or_invalid(
    tmp_path: Path, mode: str, content: str | None
) -> None:
    # Arrange
    path = tmp_path / "rules.toml"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    payload = {
        "session_id": "session-1",
        "last_assistant_message": "新版",
        "tool_name": "Write",
        "tool_input": {"file_path": "a.md", "content": "新版"},
    }

    # Act
    stdout = run_hook(mode, json.dumps(payload), path)

    # Assert
    assert stdout == ""


def test_usage_without_pattern_is_listed_and_rendered_but_never_reported(
    tmp_path: Path,
) -> None:
    # Arrange
    rules = write_rules(tmp_path, WORD_ENTRY + PATTERNLESS_USAGE)
    edit = {
        "tool_name": "Write",
        "tool_input": {"file_path": "a.md", "content": "定型句で始める"},
    }

    # Act
    prompt = json.loads(run_hook("prompt", "{}", rules))
    edited = run_hook("post-edit", json.dumps(edit), rules)
    markdown = render_into(tmp_path, rules, MARKDOWN_TEMPLATE)

    # Assert
    context = prompt["hookSpecificOutput"]["additionalContext"].splitlines()
    assert context[1] == USAGE_REMINDER + "定型句で始める"
    assert edited == ""
    assert "| error | 定型句で始める | 要点から書く |" in markdown


def test_suggestion_with_a_pipe_is_escaped_in_markdown_and_plain_in_the_reason(
    tmp_path: Path,
) -> None:
    # Arrange
    rules = write_rules(
        tmp_path,
        '[[word]]\nlabel = "版"\npattern = "版"\nsuggestion = "A | B"\n'
        'hits = ["新版"]\n',
    )
    payload = {"tool_name": "Bash", "tool_input": {"command": "gh pr create -b 新版"}}

    # Act
    markdown = render_into(tmp_path, rules, MARKDOWN_TEMPLATE)
    output = json.loads(run_hook("pre-tool", json.dumps(payload), rules))

    # Assert
    assert "| error | 版 | A \\| B |" in markdown
    reason = output["hookSpecificOutput"]["permissionDecisionReason"]
    assert reason.splitlines()[3].endswith(" → A | B")


def test_render_check_passes_on_the_template_rules_and_markdown() -> None:
    # Arrange
    args = (
        "--check",
        "--rules",
        str(TEMPLATE_RULES),
        "--output",
        str(TEMPLATE_MARKDOWN),
    )

    # Act
    result = run_render(*args)

    # Assert
    assert result.returncode == 0, result.stderr


def out_of_date_copy(directory: Path) -> tuple[Path, Path]:
    markdown = Path(shutil.copyfile(TEMPLATE_MARKDOWN, directory / "rules.md"))
    extra = '\n[[word]]\nlabel = "追加した語"\nsuggestion = "別の語"\n'
    rules = write_rules(directory, TEMPLATE_RULES.read_text(encoding="utf-8") + extra)
    return rules, markdown


def test_render_updates_an_out_of_date_table_and_check_then_passes(
    tmp_path: Path,
) -> None:
    # Arrange
    rules, markdown = out_of_date_copy(tmp_path)
    original = markdown.read_text(encoding="utf-8")

    # Act
    rendered = run_render("--rules", str(rules), "--output", str(markdown))
    checked = run_render("--check", "--rules", str(rules), "--output", str(markdown))

    # Assert
    assert rendered.returncode == 0, rendered.stderr
    assert checked.returncode == 0, checked.stderr
    updated = markdown.read_text(encoding="utf-8")
    assert "| error | 追加した語 | 別の語 |" in updated
    assert updated.replace("| error | 追加した語 | 別の語 |\n", "") == original


def test_render_check_fails_without_writing_on_an_out_of_date_markdown(
    tmp_path: Path,
) -> None:
    # Arrange
    rules, markdown = out_of_date_copy(tmp_path)
    original = markdown.read_text(encoding="utf-8")

    # Act
    result = run_render("--check", "--rules", str(rules), "--output", str(markdown))

    # Assert
    assert result.returncode == 1
    assert "out of date" in result.stderr
    assert markdown.read_text(encoding="utf-8") == original


def test_render_reads_the_rules_from_akapen_rules_when_rules_is_omitted(
    tmp_path: Path,
) -> None:
    # Arrange
    rules, markdown = out_of_date_copy(tmp_path)
    env = {**os.environ, "AKAPEN_RULES": str(rules)}

    # Act
    result = run_render("--output", str(markdown), env=env)

    # Assert
    assert result.returncode == 0, result.stderr
    assert "| error | 追加した語 | 別の語 |" in markdown.read_text(encoding="utf-8")


def test_render_leaves_prose_outside_the_markers_unchanged(tmp_path: Path) -> None:
    # Arrange
    rules = write_rules(tmp_path, WORD_ENTRY + PATTERNLESS_USAGE)

    # Act
    rendered = render_into(tmp_path, rules, MARKDOWN_TEMPLATE)

    # Assert
    before, _, rest = rendered.partition("<!-- generated:words -->\n")
    _, _, middle_and_after = rest.partition("<!-- /generated:words -->")
    middle, _, usage_rest = middle_and_after.partition("<!-- generated:usages -->\n")
    _, _, after = usage_rest.partition("<!-- /generated:usages -->")
    assert before == "# Title\n\nIntro line.\n\n"
    assert middle == "\n\nMiddle prose.\n\n"
    assert after == "\n\nClosing prose.\n"
    assert "| old |" not in rendered


@pytest.mark.parametrize("kind", ["word", "usage"])
@pytest.mark.parametrize(
    "value, expected",
    [("", "error"), ('level="error"', "error"), ('level="warn"', "warn")],
)
def test_rules_resolve_the_authors_level(
    tmp_path: Path, kind: str, value: str, expected: str
) -> None:
    # Arrange
    rules = write_rules(
        tmp_path, f'[[{kind}]]\nlabel="sample"\nsuggestion="rewrite"\n{value}'
    )

    # Act
    (entry,) = load_rules(rules).all

    # Assert
    assert entry.level == expected


@pytest.mark.parametrize("value", ['"info"', '""', "3", "[]"])
def test_invalid_level_names_the_rule(tmp_path: Path, value: str) -> None:
    # Arrange
    rules = write_rules(tmp_path, WORD_ENTRY + f"level = {value}\n")

    # Act
    with pytest.raises(RulesError) as error:
        load_rules(rules)

    # Assert
    assert "word[0]" in str(error.value)
    assert "版" in str(error.value)
    assert "level" in str(error.value)


SENTENCE_CHECK = 'check = "list-item-sentences"\n'
RATIO_CHECK = 'check = "list-length-ratio"\n'
REASON_PATTERN = 'reason_pattern = "ので、"\n'
REASON_SUGGESTION = 'reason_suggestion = "Explain the reason separately"\n'
MULTILINE_HIT = "- A。B。C。\n- D。"


@pytest.mark.parametrize(
    ("check", "settings", "threshold", "min_length"),
    [
        ("list-item-sentences", "threshold = 3\n", 3, 0),
        ("list-length-ratio", "threshold = 4.5\nmin_length = 100\n", 4.5, 100),
    ],
    ids=["sentence_check", "ratio_check"],
)
def test_structure_checks_load_measure_options_advice_and_multiline_hits(
    tmp_path: Path, check: str, settings: str, threshold: float, min_length: int
) -> None:
    # Arrange
    path = write_rules(
        tmp_path,
        '[[usage]]\nlabel = "list layout"\nsuggestion = "Use shorter items"\n'
        f'check = "{check}"\n{settings}{REASON_PATTERN}{REASON_SUGGESTION}'
        f"hits = ['''{MULTILINE_HIT}''']\n",
    )

    # Act
    (rule,) = load_rules(path).usages

    # Assert
    assert rule.detects
    assert rule.check == check
    assert rule.threshold == threshold
    assert rule.min_length == min_length
    assert rule.reason_pattern is not None
    assert rule.reason_pattern.search("変更するので、説明します") is not None
    assert rule.reason_suggestion == "Explain the reason separately"
    assert rule.hits == (MULTILINE_HIT,)


@pytest.mark.parametrize(
    ("kind", "settings", "message"),
    [
        pytest.param("word", SENTENCE_CHECK, "only valid", id="check_in_word_rule"),
        pytest.param(
            "usage", 'check = "unknown"\n', "unknown check", id="unknown_check"
        ),
        pytest.param(
            "usage",
            SENTENCE_CHECK + 'pattern = "A"\n',
            "'pattern'",
            id="check_and_pattern",
        ),
        pytest.param(
            "usage",
            SENTENCE_CHECK + 'excludes = ["A"]\n',
            "'excludes'",
            id="check_with_excludes",
        ),
        pytest.param(
            "usage",
            SENTENCE_CHECK + 'filter = "standalone-noun"\n',
            "'filter'",
            id="check_with_filter",
        ),
        pytest.param(
            "usage", SENTENCE_CHECK, "'threshold'", id="check_without_threshold"
        ),
        pytest.param(
            "usage",
            "threshold = 3\n",
            "'threshold' requires",
            id="threshold_without_check",
        ),
        pytest.param(
            "usage",
            SENTENCE_CHECK + "threshold = 0\n",
            "positive number",
            id="zero_threshold",
        ),
        pytest.param(
            "usage",
            SENTENCE_CHECK + "threshold = -1\n",
            "positive number",
            id="negative_threshold",
        ),
        pytest.param(
            "usage",
            SENTENCE_CHECK + 'threshold = "3"\n',
            "positive number",
            id="string_threshold",
        ),
        pytest.param(
            "usage",
            SENTENCE_CHECK + "threshold = true\n",
            "positive number",
            id="boolean_threshold",
        ),
        pytest.param(
            "usage",
            SENTENCE_CHECK + "threshold = 3\nmin_length = 1\n",
            "'min_length'",
            id="min_length_for_sentences",
        ),
        pytest.param(
            "usage",
            RATIO_CHECK + "threshold = 4\nmin_length = -1\n",
            "non-negative integer",
            id="negative_min_length",
        ),
        pytest.param(
            "usage",
            RATIO_CHECK + "threshold = 4\nmin_length = 1.5\n",
            "non-negative integer",
            id="fractional_min_length",
        ),
        pytest.param(
            "usage",
            SENTENCE_CHECK + "threshold = 3\n" + REASON_PATTERN,
            "must be provided together",
            id="reason_pattern_without_suggestion",
        ),
        pytest.param(
            "usage",
            SENTENCE_CHECK + "threshold = 3\n" + REASON_SUGGESTION,
            "must be provided together",
            id="reason_suggestion_without_pattern",
        ),
        pytest.param(
            "usage",
            REASON_PATTERN + REASON_SUGGESTION,
            "requires 'check'",
            id="reason_pair_without_check",
        ),
        pytest.param(
            "usage",
            SENTENCE_CHECK
            + 'threshold = 3\nreason_pattern = "("\n'
            + REASON_SUGGESTION,
            "reason_pattern does not compile",
            id="invalid_reason_regex",
        ),
    ],
)
def test_invalid_structure_check_settings_are_rejected_with_the_rule_location(
    tmp_path: Path, kind: str, settings: str, message: str
) -> None:
    # Arrange
    path = write_rules(
        tmp_path,
        f'[[{kind}]]\nlabel = "list layout"\nsuggestion = "Use shorter items"\n'
        f'hits = ["A"]\n{settings}',
    )

    # Act
    with pytest.raises(RulesError) as raised:
        load_rules(path)

    # Assert
    assert f"{kind}[0] 'list layout'" in str(raised.value)
    assert message in str(raised.value)


def test_structure_check_without_hits_is_rejected_with_the_rule_location(
    tmp_path: Path,
) -> None:
    # Arrange
    path = write_rules(
        tmp_path,
        '[[usage]]\nlabel = "list layout"\nsuggestion = "Use shorter items"\n'
        f"{SENTENCE_CHECK}threshold = 3\n",
    )

    # Act
    with pytest.raises(RulesError) as raised:
        load_rules(path)

    # Assert
    assert "usage[0] 'list layout'" in str(raised.value)
    assert "'check' requires at least one 'hits' example" in str(raised.value)


@pytest.mark.parametrize(
    ("settings", "reason"),
    [
        (
            "threshold = 100\nmin_length = 5\n",
            "'min_length' requires 'list-length-ratio'",
        ),
        ("", "'threshold' must be a positive number"),
    ],
    ids=["min-length", "missing-threshold"],
)
def test_sentence_length_with_min_length_or_without_threshold_is_rejected_with_the_rule_location(
    tmp_path: Path, settings: str, reason: str
) -> None:
    # Arrange
    path = write_rules(
        tmp_path,
        PATTERNLESS_USAGE
        + '[[usage]]\nlabel = "Long sentence"\ncheck = "sentence-length"\n'
        + settings
        + 'suggestion = "Split the sentence"\nhits = ["長い文"]\n',
    )

    # Act
    with pytest.raises(RulesError) as caught:
        load_rules(path)

    # Assert
    assert str(caught.value) == f"usage[1] 'Long sentence': {reason}"


def test_a_sentence_length_rule_loads_with_its_threshold(tmp_path: Path) -> None:
    # Arrange
    path = write_rules(
        tmp_path,
        '[[usage]]\nlabel = "Long sentence"\ncheck = "sentence-length"\n'
        'threshold = 100\nsuggestion = "Split the sentence"\n'
        f'hits = ["{"確" * 100}。"]\n',
    )

    # Act
    rule_set = load_rules(path)

    # Assert
    (rule,) = rule_set.usages
    assert rule.check == "sentence-length"
    assert rule.threshold == 100
