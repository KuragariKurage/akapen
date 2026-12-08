# Lint Command and Sentence Length Rules Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a person or a skill check any text against the akapen rules with `akapen lint`, and measure sentence length as a built-in check with shipped default rules.

**Architecture:** A new `lint` module runs the existing matcher on files or standard input and prints reports at both levels. A new `sentences` module reads sentences line by line from the masked document and measures them with the length measure the list checks already use. The matcher turns sentences at or above a rule's threshold into ordinary hits, so hooks, the example checker and `lint` need no special path.

**Tech Stack:** Python 3.13+, TOML, pytest, Ruff, ty. No new dependency.

**Spec:** [Lint command and sentence length rules](../specs/2026-12-08-lint-and-sentence-length-design.md). Read it before starting. Its "Acceptance cases" table is the acceptance criterion: every row has a test whose name states that row. The tables in each task below assign the rows.

## Global Constraints

- Hooks keep reading `error` rules only. A `warn` rule gives no output on edit, on publication or at the end of a response.
- A hook failure never blocks the agent. `hook.run` keeps ending without output on every error.
- `lint` gives the same reports as a hook would for the same text and level, because both call `matching.find_hits`.
- Shipped Japanese text is fixed by the spec: three rule entries, two document passages, the message header. Copy it verbatim.
- `[[word]]` rules, pattern matching, `excludes`, `filter`, the two list checks, the weekly scan and the installers keep their behaviour.
- Example sentences and fixtures contain no names of work repositories, products or ticket numbers.
- Tests follow Arrange, Act, Assert with a comment per section, English behaviour names, real objects and no mocks.
- Files and standard input are real in tests: write rules and documents under `tmp_path` and run the CLI as a subprocess.

## Review Focus

1. A line of 100 characters with no closing sentence mark is one sentence and is reported (task 2 and task 3).
2. A document with CRLF line endings gives the same sentence reports and line numbers as the LF document (task 3).
3. An opening bracket with no closing partner does not swallow the rest of the line; later marks still end sentences (task 2).
4. `lint` on a directory, or on a file that is not valid UTF-8, exits 2 with a reason and no traceback (task 1).
5. `lint` on an empty file or on empty standard input prints the summary line with zero counts and exits 0 (task 1).

Each of the five has a named test in its task.

---

## Task 1 — The `lint` command

### Files

- Create: `src/akapen/lint.py`
- Modify: `src/akapen/cli.py`, `README.md`
- Test: `tests/test_lint.py` (new)

### Interfaces

Consumes `matching.find_hits`, `matching.detecting`, `rules.load_rules`, `rules.RuleSet`, `rules.RulesError`. Produces:

```python
@dataclass(frozen=True)
class Report:
    path: str
    line: int
    level: str
    label: str
    matched: str
    excerpt: str
    advice: str


def lint_text(path: str, text: str, rule_set: RuleSet) -> list[Report]: ...
def lint(paths: list[str], rules: Path, as_json: bool, fail_on: str) -> int: ...
```

`lint_text` applies every detecting rule at both levels. `level` comes from the rule that owns the hit's label. `advice` is the hit's own advice when set, otherwise the rule's `suggestion`.

`lint` reads every input before it prints anything. An empty `paths`, or the entry `-`, means standard input, shown as `-`. Inputs are decoded as UTF-8 without replacement. The CLI is `akapen lint [--rules PATH] [--json] [--fail-on {error,warn}] [PATH ...]`, with `--fail-on` defaulting to `error` and `--rules` defaulting to `rules_path()`.

| Output | Exact form |
|---|---|
| Report line | `f"{path}:{line} [{level}] 「{matched}」: {excerpt} → {advice}"` |
| Summary line | `f"error {errors} 件、warn {warns} 件"`, always printed last in text mode |
| JSON mode | One object `{"reports": [...], "counts": {"error": n, "warn": m}}` with `ensure_ascii=False`; each report has the seven `Report` fields |
| Failure | `f"akapen lint: {reason}"` on standard error, nothing on standard output, exit code 2 |

Reports are ordered by the position of the file in the arguments, then by line. The exit code is 1 when a report at or above `--fail-on` exists, otherwise 0.

Tests use a rules file under `tmp_path` with one `error` word rule, one `warn` pattern rule and one `error` list check with a `reason_` pair.

| Acceptance row or review focus | Test in `tests/test_lint.py` |
|---|---|
| `lint` on a file with an `error` report | `test_lint_prints_the_report_line_and_exits_1_for_an_error_rule` |
| `lint` on a file with only `warn` reports | `test_lint_prints_warn_reports_and_exits_0_by_default` |
| The same file with `--fail-on warn` | `test_lint_exits_1_for_warn_reports_with_fail_on_warn` |
| `lint` on a file with no reports | `test_lint_prints_only_the_zero_summary_for_clean_text` |
| `lint` with no path, text on standard input | `test_lint_reads_standard_input_and_shows_a_dash_as_the_path` |
| `lint` with two files | `test_lint_groups_reports_by_file_in_argument_order` |
| `lint --json` | `test_lint_json_prints_one_object_with_reports_and_counts` |
| A banned word inside a code span or a quoted line | `test_lint_ignores_a_banned_word_in_a_code_span_or_a_quoted_line` |
| A missing file, or rules that do not load | `test_lint_exits_2_with_a_reason_for_a_missing_file`, `test_lint_exits_2_with_a_reason_when_the_rules_do_not_load` |
| Advice chosen as in the hooks | `test_lint_shows_the_reason_suggestion_when_the_reason_pattern_matches` |
| Review focus 4 | `test_lint_exits_2_for_a_directory_or_a_file_that_is_not_utf8` |
| Review focus 5 | `test_lint_prints_the_zero_summary_for_empty_input` |

- [x] Write the tests in the table above. Assert exact output lines and exit codes.
- [x] Run `uv run pytest tests/test_lint.py`. Expect failures on the unknown command.
- [x] Implement `lint.py` and register the command in `cli.py` with a lazy import.
- [x] Run `uv run pytest tests/test_lint.py` again and require it to pass.
- [x] Add `lint` to the README command table and a short section with one example.
- [x] Commit: `feat: add the lint command for files and standard input`.

## Task 2 — Read and measure sentences

### Files

- Create: `src/akapen/sentences.py`
- Modify: `src/akapen/lists.py`, `src/akapen/markup.py`, `src/akapen/transcripts.py`
- Test: `tests/test_sentences.py` (new)

### Interfaces

```python
# markup.py: the expression moves here unchanged; transcripts.py imports it.
JAPANESE: re.Pattern[str]


# lists.py: reader_length(item) becomes visible_length(item.text).
def visible_length(text: str) -> int: ...


# sentences.py
@dataclass(frozen=True)
class Sentence:
    line: int  # 1-based line in the document
    text: str  # source text of the sentence
    visible: str  # the same span from the masked text


def read_sentences(source: str, masked: str) -> list[Sentence]: ...
def sentence_length(sentence: Sentence) -> int: ...
```

`source` and `masked` have the same length and line breaks, as `matching.mask_markup` guarantees. `read_sentences` works line by line on `masked` and takes the same offsets from `source`.

| Rule | Decision |
|---|---|
| Lines not read | A heading (one to six `#` then a space) and a table row (first visible character `\|`) |
| List lines | The `lists.LIST_MARKER` match, including a task checkbox, is cut before splitting |
| Sentence end | A run of `lists.SENTENCE_END` marks outside every `lists.bracket_spans` span, or the end of the line |
| Sentence text | The span without the closing marks, stripped of white space; an empty span is dropped |
| Japanese filter | A sentence whose `visible` text has no `JAPANESE` match is dropped |
| Length | `sentence_length` returns `visible_length(sentence.text)` |

Quoted lines, code blocks, code spans and HTML tags are already masked, so they need no rule here. A fully masked line has no Japanese in `visible` and is dropped by the filter.

| Behaviour | Test in `tests/test_sentences.py` |
|---|---|
| Two sentences on one line | `test_a_line_with_two_sentences_gives_two_sentences_on_that_line` |
| Marks inside brackets, quotation marks or a code span | `test_marks_inside_brackets_quotes_or_a_code_span_do_not_end_the_sentence` |
| A line break ends a sentence | `test_a_line_break_ends_the_sentence` |
| Headings and table rows | `test_heading_lines_and_table_rows_are_not_read` |
| Quoted lines and fenced code blocks | `test_quoted_lines_and_fenced_code_blocks_are_not_read` |
| List marker and task checkbox | `test_a_list_marker_and_a_task_checkbox_are_not_part_of_the_sentence` |
| No Japanese character | `test_a_sentence_without_a_japanese_character_is_not_read` |
| Code span text counts | `test_code_span_text_counts_toward_the_length` |
| Link target, bare URL, HTML tag | `test_a_link_target_a_bare_url_and_an_html_tag_do_not_count` |
| Closing marks and white space | `test_closing_marks_and_surrounding_white_space_do_not_count` |
| Review focus 1 | `test_text_without_a_final_mark_is_read_as_one_sentence` |
| Review focus 3 | `test_marks_after_an_unclosed_bracket_still_end_the_sentence` |
| `#123` at the start of a paragraph | `test_a_hash_without_a_following_space_does_not_start_a_heading` |

- [x] Write the tests above through `read_sentences(text, mask_markup(text))`.
- [x] Run `uv run pytest tests/test_sentences.py`. Expect an import error.
- [x] Move `JAPANESE` to `markup.py` and extract `visible_length` in `lists.py`.
- [x] Implement `sentences.py` following the decision table.
- [x] Run `uv run pytest tests/test_sentences.py tests/test_lists.py tests/test_scan.py` and require it to pass.
- [x] Commit: `feat: read sentences and measure their visible length`.

## Task 3 — The `sentence-length` check

### Files

- Modify: `src/akapen/rules.py`, `src/akapen/matching.py`
- Test: `tests/test_rules.py`, `tests/test_matching.py`, `tests/test_rule_level_hooks.py`, `tests/test_lint.py`

### Interfaces

Consumes `sentences.read_sentences` and `sentences.sentence_length` from task 2, and `lint` from task 1. `KNOWN_CHECKS` gains `"sentence-length"`. `find_hits(text, *, rules, usage_rules)` keeps its signature and also runs the `sentence-length` rules found in `usage_rules`.

| Hit field | Value |
|---|---|
| `line` | `sentence.line` |
| `label` | The label of the reporting rule |
| `matched` | `f"{length} 字"` |
| `excerpt` | The first `EXCERPT_LENGTH` characters of `sentence.text` |
| `advice` | `reason_suggestion` when the rule's `reason_pattern` matches `sentence.visible`, otherwise `None` |

A sentence is reported when its length is equal to or above the threshold. When several `sentence-length` rules in `usage_rules` match one sentence, only the rule with the highest threshold reports it. With equal thresholds the first rule in file order reports. `min_length` stays rejected for this check by the existing validation.

| Acceptance row or review focus | Test |
|---|---|
| Exactly 100 characters, rule at 100 | `test_matching.py::test_a_100_character_sentence_is_reported_at_threshold_100_with_its_length` |
| 99 characters, rule at 100 | `test_matching.py::test_a_99_character_sentence_is_not_reported_at_threshold_100` |
| Two sentences of 60 characters on one line | `test_matching.py::test_two_60_character_sentences_on_one_line_are_not_reported_at_threshold_100` |
| Code spans in the middle | `test_matching.py::test_a_long_sentence_with_code_spans_is_reported_and_counts_the_code_text` |
| Long only by a link target or a bare URL | `test_matching.py::test_a_sentence_long_only_by_a_link_target_or_a_bare_url_is_not_reported` |
| Heading, table row, quoted line, code block | `test_matching.py::test_a_long_heading_table_row_quoted_line_or_code_block_line_is_not_reported` |
| No Japanese character | `test_matching.py::test_a_long_line_without_japanese_is_not_reported` |
| List item whose second sentence is long | `test_matching.py::test_a_long_second_sentence_in_a_list_item_is_reported_at_the_item_line` |
| Across two lines, each under the threshold | `test_matching.py::test_a_long_sentence_split_across_two_lines_is_not_reported` |
| `reason_pattern` | `test_matching.py::test_a_sentence_length_hit_carries_reason_advice_only_when_the_marker_matches` |
| Rules at 60 and 100, sentence of 120 | `test_matching.py::test_a_sentence_matching_two_length_rules_is_reported_once_by_the_higher_threshold` |
| Rules at 60 and 100, sentence of 70, `lint` | `test_lint.py::test_lint_reports_a_70_character_sentence_at_warn_under_both_length_rules` |
| The same sentence in hooks | `test_rule_level_hooks.py::test_a_70_character_sentence_is_silent_in_hooks_under_the_warn_rule` |
| `min_length`, or no `threshold` | `test_rules.py::test_sentence_length_with_min_length_or_without_threshold_is_rejected_with_the_rule_location` |
| A valid rule loads | `test_rules.py::test_a_sentence_length_rule_loads_with_its_threshold` |
| Document edit, `error` rule | `test_rule_level_hooks.py::test_edit_adding_a_100_character_sentence_is_blocked_and_shows_the_length` |
| `gh pr create --body` literal | `test_rule_level_hooks.py::test_publication_with_a_literal_body_measures_only_the_body` |
| Chat response, `error` rule | `test_rule_level_hooks.py::test_stop_with_a_100_character_sentence_reminds_once_on_the_next_prompt` |
| Review focus 1 | `test_matching.py::test_a_100_character_line_without_a_final_mark_is_reported` |
| Review focus 2 | `test_matching.py::test_crlf_line_endings_give_the_same_sentence_reports_and_line_numbers` |

For the literal body test, put a 95-character sentence in the body of a one-line command, so the whole command line is over 100 characters and the body alone is not. Hook tests go through `support.run_hook` with a rules file under `tmp_path`.

- [x] Write the tests in the table above.
- [x] Run the four test files with `uv run pytest`. Expect failures on the unknown check.
- [x] Add the check name in `rules.py` and the sentence reports in `matching.py`.
- [x] Run `uv run pytest` and require the whole suite to pass.
- [x] Commit: `feat: report long sentences with the sentence-length check`.

## Task 4 — Ship the rules, the document text and the message header

### Files

- Modify: `src/akapen/data/templates/rules.toml`, `src/akapen/data/templates/ja-banned-words.md`, `src/akapen/hook.py`, `README.md`
- Test: `tests/test_templates.py`, `tests/test_hook.py`, `tests/test_rule_level_hooks.py`

### Interfaces

`hook.MESSAGE_HEADER` becomes the three lines under "Blocking message" in the spec, joined with line breaks. `format_reason` keeps its signature. The three rule entries under "Shipped rules" are appended to the rules template with `hits` and `misses`. A `hits` sentence for the rule at 60 is 60 to 99 characters long.

The section `## 文章の組み立て` goes directly after the section `## 書き方の原則` in the document template. The `lint` paragraph goes after the list of hook events in `## 機械チェック`. Both texts are fixed by the spec.

| Acceptance row | Test |
|---|---|
| A blocked edit or publication | `test_hook.py::test_a_blocked_edit_or_publication_starts_with_the_three_line_header` |
| `akapen check` on the packaged template | `test_templates.py::test_check_accepts_every_example_for_the_three_shipped_sentence_rules` |
| `akapen render` | `test_templates.py::test_render_generates_the_three_shipped_sentence_rules_with_their_levels` |
| The new document section | `test_templates.py::test_document_template_places_sentence_guidance_after_the_writing_principles` |
| The `lint` paragraph | `test_templates.py::test_document_template_mentions_lint_in_the_machine_check_section` |

Existing tests pin the old one-line header in `tests/test_hook.py` and `tests/test_rule_level_hooks.py`. Update those expectations to the new header. Search the tests for fixtures that use the template rules and now also match a new rule, and change an expectation only where the new report is correct by the spec.

- [x] Write the five tests above and update the tests that pin the old header.
- [x] Run the three test files with `uv run pytest`. Expect failures.
- [x] Append the three rule entries with examples, and add the two document passages.
- [x] Regenerate the usage table of the document template with `akapen render` on the template files.
- [x] Change `MESSAGE_HEADER`, then describe `sentence-length` and the new rules in the README.
- [x] Run `uv run akapen check --rules src/akapen/data/templates/rules.toml` and require success.
- [x] Run `uv run ruff check . && uv run ruff format --check . && uv run ty check src/ && uv run pytest`.
- [x] Commit: `feat: ship sentence rules, writing principles and rewrite guidance`.

## Delivery

Task 1 does not depend on tasks 2 to 4. Open two stacked pull requests: the `lint` command first, then the sentence check with the shipped text. The test `test_lint_reports_a_70_character_sentence_at_warn_under_both_length_rules` belongs to the second one.

The personal rules in the dotfiles repository are not part of this plan. They change after the release, in the order given under "Personal rules" in the spec.
