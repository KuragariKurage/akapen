# List Structure Rules Implementation Plan

> **For agentic workers:** Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task by task. Track progress with the checkboxes.

The goal is to report Markdown lists whose items are paragraphs or are very uneven in length, and to tell the agent which layout to use instead.

A `[[usage]]` rule names a built-in measure with `check` and a `threshold`. A new list reader turns the masked document into lists of items, two measures count sentences and reader-visible length, and the matcher turns measures at or above the threshold into ordinary hits. Hooks, the example checker and the rule document treat those hits like any other usage rule.

The project uses Python 3.13+, TOML, pytest, Ruff and ty. No new dependency.

Approved design — [List structure rules](../specs/2026-12-03-list-structure-rules-design.md). Read it before starting. Its "Acceptance cases" table is the acceptance criterion: every row has a test whose name states that row.

## Global constraints

- Only Markdown lists are read. HTML lists, paragraph length and sentence length stay out.
- `[[word]]` rules, regular-expression matching, `excludes`, `filter`, the weekly scan, the judge prompt, the review page and the installers do not change behaviour.
- A hook failure never blocks the agent. `run` keeps ending silently on every error.
- A rule at level `warn` produces no output on edit or publication, also when it has `check`.
- Shipped Japanese text is fixed by the design: the three rule entries under "Shipped rules" and the section under "Rule document". Copy them verbatim.
- Example sentences and fixtures contain no names of work repositories, products or ticket numbers.
- Tests follow Arrange, Act, Assert with a comment per section, English behaviour names, real objects, and no mocks. Hook tests go through `support.run_hook`.

## Review focus

1. An item with two full sentences and trailing text without a final mark (`A。B。C`) counts three sentences and is reported (task 2).
2. `threshold = true`, a negative number, zero or a string is rejected with the rule location. TOML booleans are integers in Python, so test the boolean explicitly (task 1).
3. A list that contains an empty item, or an item made only of a bare URL, does not raise and is not reported for unevenness because of that item. Items with length 0 are left out of the ratio (task 3).
4. A document with CRLF line endings gives the same reports and line numbers as the LF document (task 3).
5. Lists written with `*`, `+`, `1)` markers, task checkboxes, and tab-indented nested items are read like `-` and `1.` lists (task 2).

## Task 1 — Load structure rule keys

Work in `src/akapen/rules.py`, `tests/test_rules.py`.

Interface contract — `Rule` gains trailing fields `check: str | None = None`, `threshold: float | None = None`, `min_length: int = 0`, `reason_pattern: re.Pattern[str] | None = None`, `reason_suggestion: str | None = None`, and a property `detects -> bool` that is true when the rule has a `pattern` or a `check`. `KNOWN_CHECKS = frozenset({"list-item-sentences", "list-length-ratio"})`. `load_rules(path)` and `RuleSet` keep their signatures.

- [x] Add loader tests: a valid `list-item-sentences` rule and a valid `list-length-ratio` rule load with the given `threshold`, `min_length`, compiled `reason_pattern` and `reason_suggestion`; a multi-line `hits` example loads unchanged. Assert `RulesError` naming the entry for each of: `check` in `[[word]]`; unknown `check` name; `check` with `pattern`; `check` with `excludes`; `check` with `filter`; `check` without `threshold`; `threshold` without `check`; `threshold` of `0`, `-1`, `"3"` and `true`; `min_length` with `list-item-sentences`; `min_length` of `-1` or `1.5`; `reason_pattern` without `reason_suggestion` and the reverse; the `reason_` pair without `check`; a `reason_pattern` that does not compile; `check` without `hits`.
- [x] Run `uv run pytest tests/test_rules.py`. Expect failures on unknown keys.
- [x] Extend `ALLOWED_KEYS` and `parse_rule` with the validation above. The existing rule "`hits` requires `pattern`" becomes "`hits` requires `pattern` or `check`". Run the command again and require it to pass.
- [x] Commit: `feat: load structure check keys for usage rules`.

## Task 2 — Read lists and measure items

Work in `src/akapen/lists.py` (new), `tests/test_lists.py` (new).

Interface contract —

```python
@dataclass(frozen=True)
class ListItem:
    line: int  # 1-based line of the marker
    ordered: bool
    text: str  # source text without marker and task checkbox; continuation lines joined with "\n"
    visible: str  # the same span taken from the masked text


def read_lists(source: str, masked: str) -> list[tuple[ListItem, ...]]: ...
def sentence_count(item: ListItem) -> int: ...
def reader_length(item: ListItem) -> int: ...
```

`source` and `masked` have the same length and line breaks, as `matching.mask_markup` guarantees. Markers are recognised on `masked`, so a marker inside a code block or a quoted line starts no item. `sentence_count` reads `visible`; `reader_length` reads `text`. Both follow the design section "Reading lists" exactly.

- [x] Write tests through `read_lists(text, mask_markup(text))`, one behaviour each: items separated by blank lines form one list; an ordered list directly followed by an unordered list gives two lists; a paragraph line at the same indentation ends the list; a nested list is its own list and its text is absent from the parent's `text`; continuation lines are part of the item; lists in a fenced block or a quoted line are not read; `*`, `+`, `1)`, `- [x]`, `- [x]` and tab-indented nested items are read. For `sentence_count`: three sentences; two sentences; `A。B。C` is 3; marks inside a code span, `（）`, `()`, `「」` and `『』` do not count, including a 「」 quotation longer than eight characters and one that continues on a continuation line; an unclosed `「` is ignored and later marks count; `？` `！` `?` `!` count. For `reader_length`: `[guide](./docs/long/path.md)` adds 5; a bare `https://` URL adds 0; an HTML tag adds 0; code span text and a bare file path count.
- [x] Run `uv run pytest tests/test_lists.py`. Expect an import error.
- [x] Implement the module. Reuse `HTML_MARKUP` and `URL_CHAR` from `matching` for the length measure if that does not create an import cycle; otherwise move the shared expressions into `lists.py` and import them from `matching`. Run the command again and require it to pass.
- [x] Commit: `feat: read Markdown lists and measure their items`.

## Task 3 — Report structure checks from the matcher and the example checker

Work in `src/akapen/matching.py`, `src/akapen/check.py`, `tests/test_matching.py`, `tests/test_init_check.py`.

Interface contract — `Hit` gains a trailing field `advice: str | None = None`. `detecting(rules: tuple[Rule, ...]) -> tuple[Rule, ...]` replaces the pattern-only selector and keeps every rule whose `detects` is true; update every caller and test import, and search the repository for the old name. `find_hits(text, *, rules, usage_rules)` keeps its signature. It also runs the check rules found in `usage_rules` and returns all hits in line order.

Report contents:

| Check | Reported when | `line` | `matched` | `excerpt` |
|---|---|---|---|---|
| `list-item-sentences` | `sentence_count(item) >= threshold`, once per item | item line | `f"{count} 文"` | first 40 characters of the item text |
| `list-length-ratio` | list has two or more items of non-zero length, `longest / shortest >= threshold` and `longest >= min_length`, once per list | line of the longest item | `f"{ratio:.1f} 倍"` | first 40 characters of the longest item |

`advice` is `reason_suggestion` when the rule has a `reason_pattern` that matches the reported item's `visible` text, otherwise `None`. Compare the unrounded ratio with the threshold.

- [x] Add matcher tests for the design's acceptance rows about detection: three sentences reported and two not; five sentences with code spans between them reported with `5 文`; nested text not counted for the parent; ratio 4 with a 100-character longest item reported once at the longest item; the same ratio with 99 characters not reported; a one-item list not reported; an ordered procedure with one long step reported; `advice` set with 「ので、」 and `None` without. Add the review-focus tests 3 and 4. In `tests/test_init_check.py`, verify `akapen check` exits 1 and names the rule when a `check` rule's multi-line `hits` example is not reported, and when a `misses` example is reported.
- [x] Run `uv run pytest tests/test_matching.py tests/test_init_check.py`. Expect failures.
- [x] Implement. In `check.entry_failures`, skip a rule only when `detects` is false. Run the command again, then `uv run pytest`, and require both to pass.
- [x] Commit: `feat: report list structure checks as usage hits`.

## Task 4 — Show advice in hooks and check patches run by run

Work in `src/akapen/hook.py`, `tests/test_hook.py`, `tests/test_rule_level_hooks.py`.

Interface contract — `format_reason` prints `hit.advice` after the arrow when it is set, otherwise the rule's `suggestion`. `MESSAGE_HEADER` is reworded so it reads correctly for a banned word, a writing rule and a structure report. `patch_document_texts` yields one text per run of consecutive added lines; a context line, a removed line or a hunk header ends the run.

- [x] Add hook tests through `run_hook`: a post-edit `Write` with a three-sentence item blocks and the reason shows `3 文`, the line number, the start of the item and the `suggestion`; the same item with 「ので、」 shows the `reason_suggestion`; a `gh pr create` body with a structure report and a banned word is denied and lists both; a `check` rule at level `warn` appears with its suggestion at prompt time and gives empty output on post-edit and pre-tool; a stop event with a three-sentence item is recorded and the next prompt reminds once, and the prompt after that does not; an `apply_patch` that adds a short item to one list and a long item to another list of the same file, separated by context lines, gives no unevenness report; an `apply_patch` that adds a whole uneven list in one run is reported. Update existing tests that pin the old header text.
- [x] Run `uv run pytest tests/test_hook.py tests/test_rule_level_hooks.py tests/test_hook_doc.py`. Expect failures.
- [x] Implement. `collect_hits` and the session record code keep working with usage labels; change them only where they call the detection selector. Run the command again and require it to pass.
- [x] Commit: `feat: show layout advice for list structure reports`.

## Task 5 — Ship the rules, the document section and the README

Work in `src/akapen/data/templates/rules.toml`, `src/akapen/data/templates/ja-banned-words.md`, `README.md`, `tests/test_matching.py`, `tests/test_templates.py`, `tests/test_list_structure_example.py` (new).

- [x] Add tests: `rule_examples` in `tests/test_matching.py` also yields the examples of `check` rules, so every shipped `hits` and `misses` example is exercised; the document template contains the heading `## 情報の関係と書き方` before `<!-- generated:usages -->`; `akapen render` into a copy of the template lists the three new labels with their levels. In `tests/test_list_structure_example.py`, write the stand-in document described at the end of the design's acceptance section on a generic subject and assert with the template rules: items 1 and 6 are reported with `5 文`, item 1 carries the reason advice, the list is reported once for unevenness at item 1, and the five-step procedure gives no report.
- [x] Run `uv run pytest tests/test_matching.py tests/test_templates.py tests/test_list_structure_example.py`. Expect failures.
- [x] Append the three entries from the design to the rules template, each with `hits` and `misses` (multi-line strings for the two `check` rules; include a two-sentence item and an even list as `misses`). Add the fixed section to the document template and regenerate its usage table with `uv run akapen render --rules src/akapen/data/templates/rules.toml --output src/akapen/data/templates/ja-banned-words.md`. In the README section on rule editing, describe `check`, `threshold`, `min_length`, the `reason_` pair, the two measures and the three shipped rules, in Japanese, without the words the rule document bans.
- [x] Run `uv run akapen check --rules src/akapen/data/templates/rules.toml` and require every example to behave as declared. Run `uv run ruff check . && uv run ruff format --check . && uv run ty check src/ && uv run pytest` and require all four to pass.
- [x] Commit: `feat: ship list structure rules and layout guidance`.
