# Rule Statistics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Count, per week and per rule, how often the agent's Japanese replies match each rule, keep the numbers, and show the trend with `akapen stats` and on the review page.

**Architecture:** A new `stats` module reads assistant replies through the transcript reader of the weekly scan, counts matcher reports per calendar week, and merges the buckets into `stats.json` in the reports directory. One function turns the stored buckets and the current rules into a report object. The `stats` command prints that object as text or JSON, the weekly run updates the file, and the review server serves the same object to a new view of the page.

**Tech Stack:** Python 3.13+, TOML, pytest, Ruff, ty, one HTML page with inline JavaScript. No new dependency.

**Spec:** [Rule statistics](../specs/2026-12-08-rule-stats-design.md). Read it before starting. Its "Acceptance cases" table is the acceptance criterion: every row has a test whose name states that row. The tables in each task below assign the rows.

## Global Constraints

- The stored file holds counts only. No reply text is written anywhere by this work.
- Nothing here runs inside a hook, and `hook.py` does not change.
- The review server reads the stored file only. It never reads transcripts and never writes the file.
- A failed statistics update never changes the exit code of `akapen run`.
- A stored bucket is replaced only by a recount with at least as many messages.
- The Japanese output text and the JSON shapes are fixed by the spec. Copy them verbatim.
- Example replies and fixtures contain no names of work repositories, products or ticket numbers.
- Tests follow Arrange, Act, Assert with a comment per section, English behaviour names, real objects and no mocks.
- Transcripts, rules and the state directory are real files under `tmp_path`, set up with `support.isolated_env`.

## Review Focus

1. A transcript with a broken JSON line or a record without a timestamp is read past, and the other replies are counted (task 1).
2. A stored bucket with zero characters gives `null` rates instead of a division error (task 2).
3. On a machine with no transcript directories, `stats` prints the empty message and exits 0 (task 2).
4. A week that has replies but none in Japanese gets no bucket and no column (task 1).
5. A rule label with `<`, `|` or quotes reaches the page as text, never as markup (task 3).

Each of the five has a named test in its task.

---

## Task 1 — Count replies per week and store the buckets

### Files

- Create: `src/akapen/stats.py`
- Modify: `src/akapen/transcripts.py`
- Test: `tests/test_stats.py` (new)

### Interfaces

```python
# transcripts.py
def assistant_replies(since: datetime, now: datetime) -> Iterator[Message]: ...


# stats.py
STATS_FILE = "stats.json"
DEFAULT_WEEKS = 8


def week_of(when: datetime, now: datetime) -> str: ...
def range_start(now: datetime, weeks: int) -> datetime: ...
def count_weeks(
    since: datetime, now: datetime, rule_set: RuleSet
) -> dict[str, dict[str, Any]]: ...
def read_stats(reports: Path) -> dict[str, Any]: ...
def update_stats(
    reports: Path, now: datetime, weeks: int, rule_set: RuleSet
) -> dict[str, Any]: ...
```

`assistant_replies` yields the assistant messages of Claude Code and Codex transcripts with `since <= when <= now`, read through `eligible_messages`. `week_of` returns the Monday of the message's date in the time zone of `now`. `range_start` returns that Monday at 00:00 for the week `weeks - 1` weeks before the current one, so the range covers `weeks` calendar weeks.

`count_weeks` returns one bucket per week that has a counted reply, with the keys `messages`, `characters`, `counts` and `computed_at` as in the spec. A reply is counted when `transcripts.japanese_prose` returns text for it. `counts` has an entry for every rule that `matching.detecting` keeps, zero included.

`read_stats` returns `{"weeks": {}}` when the file does not exist and raises when it cannot be parsed. `update_stats` recounts from `range_start`, applies the three merge rules of the spec under `reports.report_lock`, writes with `reports.write_json`, and returns the stored document.

| Acceptance row or review focus | Test in `tests/test_stats.py` |
|---|---|
| Japanese replies in two different weeks | `test_replies_in_two_weeks_give_two_buckets_keyed_by_their_mondays` |
| Sunday 23:59 and Monday 00:00 in the zone of `now` | `test_the_week_boundary_follows_the_time_zone_of_now` |
| A banned word, a `warn` pattern and a three-sentence item | `test_each_matching_rule_is_counted_at_both_levels` |
| A banned word in a code span or a quoted line | `test_a_word_in_a_code_span_or_a_quoted_line_is_not_counted` |
| No Japanese, a user message, a sidechain message | `test_non_japanese_user_and_sidechain_messages_are_not_counted` |
| A Codex final answer in Japanese | `test_a_codex_final_answer_is_counted` |
| A detecting rule with no match | `test_a_detecting_rule_without_a_match_has_a_zero_entry` |
| A rule with neither `pattern` nor `check` | `test_a_guidance_only_rule_has_no_entry` |
| Older than the range, or later than `now` | `test_replies_outside_the_range_or_after_now_are_not_counted` |
| First update | `test_the_first_update_creates_the_stored_file` |
| Recount with at least as many messages | `test_a_recount_with_as_many_messages_replaces_the_bucket_and_counts_a_new_rule` |
| Recount with fewer messages | `test_a_recount_with_fewer_messages_keeps_the_stored_bucket` |
| A stored week outside the range | `test_a_stored_week_outside_the_range_is_untouched` |
| Review focus 1 | `test_a_broken_transcript_line_is_skipped_and_other_replies_are_counted` |
| Review focus 4 | `test_a_week_without_japanese_replies_gets_no_bucket` |

Build transcripts with `support.write_transcript`, `support.claude` and `support.codex`, and point `AKAPEN_CLAUDE_PROJECTS`, `AKAPEN_CODEX_SESSIONS`, `AKAPEN_RULES` and `AKAPEN_STATE_DIR` into `tmp_path`. Call the functions directly with an aware `now`.

- [x] Write the tests in the table above, each with its own small rules file.
- [x] Run `uv run pytest tests/test_stats.py`. Expect an import error.
- [x] Add `assistant_replies` to `transcripts.py` without changing what the scan collects.
- [x] Implement the five functions in `stats.py` as described above.
- [x] Run `uv run pytest tests/test_stats.py tests/test_scan.py` and require it to pass.
- [x] Commit: `feat: count rule matches per week and store them`.

## Task 2 — The `stats` command and the weekly run

### Files

- Modify: `src/akapen/stats.py`, `src/akapen/cli.py`, `src/akapen/scan.py`
- Test: `tests/test_stats_cli.py` (new)

### Interfaces

```python
# stats.py
def build_report(
    stored: dict[str, Any], now: datetime, weeks: int, rule_set: RuleSet
) -> dict[str, Any]: ...
def format_report(report: dict[str, Any]) -> str: ...
def stats_command(
    reports: Path, rules: Path, now: datetime, weeks: int, as_json: bool
) -> int: ...
```

`build_report` returns the object under "The `stats` command" in the spec: the stored weeks inside the range, oldest first, and the detecting rules in the spec's order. `format_report` returns the text form, and the empty message when the report has no weeks. `stats_command` loads the rules, calls `update_stats`, prints one of the two forms, and maps failures to exit code 1 with `akapen stats: <reason>` on standard error.

The CLI is `akapen stats [--weeks N] [--json]`, with `--weeks` a positive integer that defaults to `DEFAULT_WEEKS`, and a hidden `--now` as `scan` and `run` have. In `scan.scan_or_run`, the `run` branch calls `update_stats` right after it has written the input file and before it calls the judge. It catches `OSError`, `ValueError` and `RulesError`, prints `run: stats: <reason>` to standard error, and continues with the judge.

Rules are ranked by the unrounded rate in the latest complete week, then by total count. Remaining ties follow rule order: word rules first, then usage rules, each in file order. A rule whose counts are all zero or `null` in the listed weeks goes on the `検出なし` line.

| Acceptance row or review focus | Test in `tests/test_stats_cli.py` |
|---|---|
| `stats --json` | `test_stats_json_lists_weeks_oldest_first_and_marks_the_current_week_partial` |
| A stored week with no entry for a newer rule | `test_a_week_without_an_entry_for_a_rule_gives_null_count_and_rate` |
| Rule order, with tied word rules before usage rules and file order within each kind | `test_rules_are_ordered_by_latest_complete_rate_then_total_then_file_order` |
| Text output | `test_text_output_marks_the_partial_week_and_names_rules_without_a_match` |
| `stats --weeks 4` | `test_weeks_option_limits_the_recount_and_the_listing` |
| No week in the listed range | `test_stats_prints_the_empty_message_and_exits_0_without_replies` |
| Rules that do not load | `test_stats_exits_1_with_a_reason_when_the_rules_do_not_load` |
| A stored file that cannot be parsed | `test_stats_exits_1_and_leaves_an_unparseable_stored_file_unchanged` |
| `akapen run` with a working judge | `test_run_updates_the_stored_file` |
| `akapen run`, stored file unparseable | `test_run_writes_candidates_and_exits_0_when_the_stats_update_fails` |
| `akapen run` with a failing judge | `test_run_updates_the_stored_file_even_when_the_judge_fails` |
| `akapen scan` | `test_scan_does_not_create_the_stored_file` |
| Review focus 2 | `test_a_stored_week_with_zero_characters_gives_null_rates` |
| Review focus 3 | `test_stats_exits_0_with_the_empty_message_when_no_transcript_directory_exists` |
| `stats --weeks 0`, a negative number or a word | `test_weeks_must_be_a_positive_integer` |

Run the CLI as a subprocess with `--now` given explicitly. For the two `run` tests use the fake Claude CLI helpers of `tests/support.py`, as `tests/test_scan.py` does.

- [x] Write the tests in the table above.
- [x] Run `uv run pytest tests/test_stats_cli.py`. Expect failures on the unknown command.
- [x] Implement `build_report`, `format_report` and `stats_command`, and register the command.
- [x] Call the update from the `run` branch, before the judge, with the failure handling above.
- [x] Run `uv run pytest` and require the whole suite to pass.
- [x] Commit: `feat: add the stats command and update it on the weekly run`.

## Task 3 — Serve and show the trend on the review page

### Files

- Modify: `src/akapen/review.py`, `src/akapen/cli.py`, `src/akapen/data/review_page.html`
- Test: `tests/test_review_stats.py` (new)

### Interfaces

`review.review` gains a trailing parameter `reports: Path`, and `cli.review_command` passes the reports directory. `ReviewHandler.do_GET` answers `<route>stats` with `stats.build_report(stats.read_stats(reports), now, DEFAULT_WEEKS, load_rules())`, where `now` is the local time of the request. Any `OSError`, `ValueError` or `RulesError` gives `{"weeks": [], "rules": []}` with status 200.

The page gets a fourth button in `.tabs` with `data-view="stats"` and the label `検出の推移`. Choosing it requests `stats` once and shows the table of the spec in the list area. Labels and numbers are set with `textContent`. The three candidate views, the tally and the done button keep their behaviour.

| Acceptance row or review focus | Test in `tests/test_review_stats.py` |
|---|---|
| `GET <route>stats` with a stored file | `test_the_stats_route_serves_the_report_built_from_the_stored_file` |
| The same route, transcripts present but no stored file | `test_the_stats_route_does_not_read_transcripts` |
| `GET <route>stats` with no stored file | `test_the_stats_route_serves_empty_lists_without_a_stored_file` |
| The review page | `test_the_page_has_the_trend_view_and_requests_stats` |
| Review focus 5 | `test_a_label_with_markup_characters_is_served_verbatim_and_set_as_text` |

Start the server with the `support.review` helper and fetch with `support.request`, as the existing review tests do. For review focus 5, assert that the JSON carries the label unchanged and that the page source contains no `innerHTML`.

- [x] Write the five tests above.
- [x] Run `uv run pytest tests/test_review_stats.py`. Expect failures on the unknown route.
- [x] Add the route to the server and pass the reports directory from the CLI.
- [x] Add the view to the page in the style of the existing cards and tabs.
- [x] Run `uv run pytest` outside any sandbox and require the whole suite to pass.
- [x] Commit: `feat: show the rule trend on the review page`.

## Task 4 — Documentation

### Files

- Modify: `README.md`, `skills/akapen-review/SKILL.md`
- Test: `tests/test_skill.py` when it pins the changed text

README: add the statistics to the feature list, a short section on `akapen stats` with the text output of the spec as the example, the command in the command table, and one sentence about the new view in the review section. Skill: add the step the spec names, after the step that applies the chosen candidates.

- [ ] Update the README and the skill, in Japanese, without words the rule document bans.
- [ ] Run `uv run akapen lint README.md skills/akapen-review/SKILL.md` and fix new `error` reports.
- [ ] Run `uv run ruff check . && uv run ruff format --check . && uv run ty check src/ && uv run pytest`.
- [ ] Commit: `docs: describe the stats command and the trend view`.

## Delivery

Open two stacked pull requests. The first holds tasks 1 and 2, the command and the weekly run. The second holds tasks 3 and 4, the page and the documentation.
