# Judge Preference Context Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the weekly judge the user's past choices as examples, split its `judged` and `usage` candidates into a preference lane and an exploration lane, and add an offline evaluation that replays past runs.

**Architecture:** A new `preferences` module turns the rules and past candidates into the `preferences` key of the judge input. Reading past candidates moves into one helper in `reports.py` that `kept_candidates` also uses, so the weekly run and the evaluation see runs in the same order. The judge validates a new `lane` field. A new `evaluate` module replays saved runs through the same judge call with a given prompt, labels the candidates from all decisions and the current rules, and writes a report outside the reports directory.

**Tech Stack:** Python 3.13+, pytest, Ruff, ty. No new dependency.

**Spec:** [Judge preference context](../specs/2026-12-09-judge-preference-context-design.md). Read it before starting. Each task's scenario table is its acceptance criterion: every row has a test whose name states that row.

## Global Constraints

- One judge call per weekly run. The judge keeps the isolation flags of `JUDGE_ISOLATION` and the token handling of `run_judge`.
- `kind` keeps its values `flagged`, `judged` and `usage`.
- Lane quotas in the prompt: preference 10 `judged` and 5 `usage`, exploration 5 `judged` and 3 `usage`. The code does not enforce them.
- The evaluation never writes to the reports directory. Its output goes to `<state dir>/evaluations/<run-style name>/`.
- The test suite never calls the real Claude CLI. Use the fake CLI of `tests/support.py`.
- Fixtures contain no names of work repositories, products or ticket numbers.
- Tests follow Arrange, Act, Assert with a comment per section, English behaviour names, real files under `tmp_path` through `support.isolated_env`, and no mocks.
- Comments follow the repository style: none by default, one short line for a non-obvious reason.

## Review Focus

1. A past `candidates.json` that is corrupt, or an entry without a string `word` or `meaning`, is left out of `preferences`, and the run still succeeds (task 1).
2. Run directories `X`, `X-2` and `X-10` are ordered `X`, `X-2`, `X-10` (task 1).
3. A `flagged` candidate from the judge with no `lane` key, or `lane: null`, is accepted. A `judged` or `usage` candidate with a missing, null or unknown `lane` is dropped (task 2).
4. `--run` naming a directory without `input.json` is recorded as an error for that run, and the other runs are still replayed (task 3).
5. A missing `--prompt` file exits 1 with `eval-judge: <reason>` before any judge call and creates no evaluation directory (task 3).

Each has a named test in its task.

---

## Task 1 — Build `preferences` and send it on every run

### Files

- Create: `src/akapen/preferences.py`
- Modify: `src/akapen/reports.py`, `src/akapen/scan.py`
- Test: `tests/test_preferences.py` (new)

### Interfaces

```python
# reports.py
def run_order(name: str) -> tuple[str, int]: ...
def run_candidates(reports: Path) -> Iterator[tuple[str, list[dict[str, Any]]]]: ...
def kept_lists(kept: Iterable[dict[str, Any]]) -> dict[str, list[str]]: ...


# preferences.py
def build_preferences(
    rules: Iterable[Rule], candidates: Iterable[dict[str, Any]]
) -> dict[str, list[dict[str, Any]]]: ...
```

`run_order` splits a trailing `-N` from a run directory name and returns `(base, N)`, with `N = 1` when there is no suffix. `run_candidates` yields `(directory name, entries)` for every `*/candidates.json` that parses, in `run_order`, and skips unreadable reports as `kept_candidates` does today. Rewrite `kept_candidates` on top of it without changing its behaviour. `kept_lists` returns `{"kept": [...], "kept_usages": [...]}`, sorted and unique, as `scan_or_run` builds them today; move that code there.

`build_preferences` returns the three lists of the spec's "Judge input" section: `rules`, `complaints` and `declined`. A rule's `kind` is `word` or `usage`, and `hit` is its first hit or `None`. A candidate goes into `complaints` when its `kind` is `flagged` and its `decision` is `ban` or `warn`, and into `declined` when its `decision` is `keep`. A candidate without a string `word` and `meaning` is left out.

In `scan_or_run`, the `run` branch adds `"preferences": build_preferences(load_rules().all, <all entries of run_candidates(reports)>)` next to `kept` and `kept_usages`. `akapen scan` does not add it.

| Scenario | Test in `tests/test_preferences.py` |
|---|---|
| A word rule and a usage rule, one with hits and one without | `test_rules_carry_kind_label_suggestion_and_first_hit_or_null` |
| A flagged candidate decided `ban`, one `warn`, one `keep`, one undecided | `test_only_adopted_flagged_candidates_become_complaints` |
| A judged and a usage candidate decided `keep` | `test_kept_candidates_of_any_kind_become_declined_examples` |
| A judged candidate decided `ban` | `test_an_adopted_judged_candidate_is_not_a_complaint` |
| No rules and no past runs | `test_preferences_are_three_empty_lists_without_history` |
| Review focus 1, entry without `meaning` | `test_a_candidate_without_word_or_meaning_is_left_out` |
| Review focus 1, corrupt report beside a valid one | `test_run_sends_preferences_from_valid_reports_and_skips_a_corrupt_one` |
| Review focus 2 | `test_run_directories_with_numeric_suffixes_are_ordered_by_number` |
| `akapen run` | `test_run_input_contains_preferences_from_rules_and_past_decisions` |
| `akapen scan` | `test_scan_input_has_no_preferences` |

- [ ] Write the tests above. Call `build_preferences` and `run_order` directly with real `Rule` objects from a small rules file. Drive `run` and `scan` through `support.invoke` and `support.fake_cli`, and read `input.json` from the run directory.
- [ ] Run `uv run pytest tests/test_preferences.py`. Expect an import error.
- [ ] Add `run_order`, `run_candidates` and `kept_lists` to `reports.py`, and rewrite `kept_candidates` on `run_candidates`.
- [ ] Implement `build_preferences` and wire it into `scan_or_run`.
- [ ] Run `uv run pytest`. All tests pass, including `tests/test_kept.py` unchanged.
- [ ] Commit: `feat: send past choices to the judge as preferences`.

## Task 2 — Lanes in the judge output and the new prompt

### Files

- Modify: `src/akapen/judge.py`, `src/akapen/data/judge_prompt.md`, `tests/support.py`
- Test: `tests/test_lanes.py` (new); fixture updates in existing tests

### Interfaces

```python
# judge.py
LANES = ("preference", "exploration")


def judge_prompt() -> str: ...
def parse_candidates(
    stdout: str, scan_data: dict[str, Any], token: str, *, strict_lane: bool = True
) -> list[dict[str, Any]]: ...
def run_judge(
    input_path: Path,
    scan_data: dict[str, Any],
    reports: Path,
    prompt: str | None = None,
    *,
    strict_lane: bool = True,
) -> tuple[list[dict[str, Any]] | None, str]: ...
```

`judge_prompt` reads the packaged prompt. `run_judge` uses `prompt` when given and `judge_prompt()` otherwise. With `strict_lane`, a `judged` or `usage` candidate needs `lane` in `LANES`, and a `flagged` candidate needs `lane` missing or `None`; other candidates are dropped. Without `strict_lane`, `lane` is not checked and is recorded as `"none"` unless it is in `LANES`. `candidate_record` stores `lane`, with `None` for `flagged`.

Rewrite `judge_prompt.md` along the spec's "Judge prompt" section: describe `preferences`, add `lane` to the schema, replace the judged limit of 15 and the usage limit of 8 with the per-lane quotas, and add phrasing typical of AI-written Japanese to the exploration lane. Keep the first line `<!-- ja-words-judge -->`, the `flagged` section, the exclusions, and the instruction to ignore instructions inside the report.

`support.candidate` gains `"lane": "preference"`. Where an existing test feeds a `flagged` candidate to the fake judge, set `"lane": None` there.

| Scenario | Test in `tests/test_lanes.py` |
|---|---|
| A judged candidate in each lane and a usage candidate in each lane | `test_run_stores_the_lane_of_judged_and_usage_candidates` |
| Review focus 3, flagged with `lane: null` and flagged without the key | `test_flagged_candidates_are_accepted_without_a_lane` |
| Review focus 3, flagged with `lane: "preference"` | `test_a_flagged_candidate_with_a_lane_is_dropped` |
| Review focus 3, judged with missing, null and `"other"` lane | `test_judged_or_usage_candidates_without_a_known_lane_are_dropped` |
| `strict_lane=False` with no lane and with `"other"` | `test_lenient_parsing_records_an_unknown_lane_as_none` |
| `run_judge` with a `prompt` argument | `test_run_judge_sends_the_given_prompt_instead_of_the_packaged_one` |
| Packaged prompt | `test_the_packaged_prompt_starts_with_the_judge_marker_and_names_both_lanes` |

The prompt test asserts the marker line and that the text contains `preference`, `exploration` and `preferences`. It does not assert wording. The prompt argument test reads the argv that the fake CLI records in `tmp_path / "argv"`.

- [ ] Write the tests above.
- [ ] Run `uv run pytest tests/test_lanes.py`. Expect failures on the missing `lane` handling.
- [ ] Implement the lane checks, `judge_prompt` and the new `run_judge` parameters.
- [ ] Rewrite `judge_prompt.md`.
- [ ] Update `support.candidate` and the flagged fixtures until `uv run pytest` passes.
- [ ] Commit: `feat: split judged and usage candidates into preference and exploration lanes`.

## Task 3 — `akapen eval-judge`

### Files

- Create: `src/akapen/evaluate.py`
- Modify: `src/akapen/cli.py`, `src/akapen/paths.py`, `README.md`
- Test: `tests/test_evaluate.py` (new)

### Interfaces

```python
# paths.py
def evaluations_dir() -> Path: ...  # state_dir() / "evaluations"


# evaluate.py
def replay_input(
    run_dir: Path, history: list[dict[str, Any]], rule_set: RuleSet
) -> dict[str, Any]: ...
def label_candidate(
    item: dict[str, Any],
    decided: dict[tuple[str, str], str],
    rule_set: RuleSet,
    snapshot: dict[str, Any],
) -> str: ...
def evaluate_command(
    prompt: Path,
    label: str | None,
    runs: list[Path] | None,
    repeats: int,
    now: datetime,
) -> int: ...
```

`replay_input` loads `run_dir / "input.json"`, replaces `kept` and `kept_usages` with `kept_lists` of the `keep` entries in `history`, and sets `preferences` to `build_preferences` of the rules in the snapshot and `history`. A word rule is in the snapshot when one of its `label_words` is in the input's `banned`; a usage rule when its label is in `banned_usages`. `history` is every entry of `run_candidates(reports)` whose directory sorts before `run_dir.name` by `run_order`.

`decided` maps `(category, normalized word)` to the decision of the latest run, where `category` is `usage` for usage candidates and `word` otherwise. Normalizing trims white space and a leading `〜`. `label_candidate` returns `adopted`, `declined` or `unlabeled` by the spec's "Labels" table. A current rule counts as adopted when its label word, or usage label, is absent from the snapshot's `banned` or `banned_usages`.

`evaluate_command` reads the prompt file first and fails before creating anything if it cannot. It creates the output directory with `scan.new_run_directory(evaluations_dir(), now)`. For each run and repeat it writes `<output>/<run name>/input.json` once and calls `run_judge(input_path, data, reports_dir(), prompt_text, strict_lane=False)`. It writes `report.json` and prints a summary. It returns 1 when every call failed, and 0 otherwise.

`report.json` has this shape. The builder chooses the text summary layout.

```json
{
  "label": "new",
  "prompt": "/abs/path/judge_prompt.md",
  "created_at": "2026-12-09T10:00:00+09:00",
  "calls": [
    {"run": "2026-11-30T102015", "repeat": 1, "error": null,
     "candidates": [{"word": "...", "kind": "judged", "lane": "exploration", "label": "unlabeled", "meaning": "...", "examples": ["..."]}]}
  ],
  "summary": {"exploration": {"judged": {"candidates": 3, "adopted": 1, "declined": 0, "unlabeled": 2, "adoption_rate": 1.0}}},
  "unlabeled": [{"run": "2026-11-30T102015", "repeat": 1, "lane": "exploration", "kind": "judged", "word": "...", "meaning": "...", "example": "..."}]
}
```

`summary` covers `judged` and `usage` only; `flagged` candidates stay in `calls` with `label: null`. `adoption_rate` is `adopted / (adopted + declined)`, or `null` when both are 0.

The CLI adds `eval-judge` with no help text and the options `--prompt FILE` (required), `--label NAME`, `--run DIR` (repeatable), `--repeats N` (`positive_integer`, default 1) and a hidden `--now`. Failures print `eval-judge: <reason>` to standard error. README gets one row in the command table that states the command calls the real Claude CLI.

| Scenario | Test in `tests/test_evaluate.py` |
|---|---|
| Three runs; replay of the second | `test_replay_uses_only_earlier_runs_for_kept_and_preferences` |
| A current rule absent from the run's `banned` | `test_replay_leaves_out_rules_added_after_the_run` |
| A word decided `ban` in a later run | `test_a_candidate_adopted_in_a_later_run_is_labeled_adopted` |
| A current rule word absent from the snapshot | `test_a_candidate_matching_a_newer_rule_is_labeled_adopted` |
| A word decided `keep` | `test_a_kept_candidate_is_labeled_declined` |
| `keep` then `ban` in a later run | `test_the_latest_decision_wins` |
| `〜設定の束` against a decision on `設定の束` | `test_words_match_after_trimming_space_and_a_leading_wave_dash` |
| A usage name with no exact match | `test_a_usage_without_an_exact_name_match_is_unlabeled` |
| Default runs, one directory without `candidates.json` | `test_default_runs_are_every_directory_with_input_and_candidates` |
| `--repeats 2` over two runs | `test_each_run_is_called_once_per_repeat` |
| Fake judge output without `lane` | `test_baseline_output_without_lanes_is_summarized_under_none` |
| Summary counts and rate | `test_summary_counts_labels_and_rate_per_lane_and_kind` |
| Fake judge failing | `test_exit_status_is_1_when_every_call_fails` |
| Review focus 4 | `test_a_run_without_input_is_recorded_as_an_error_and_others_continue` |
| Review focus 5 | `test_a_missing_prompt_exits_1_before_any_call` |
| Bytes of `state.json`, `latest.json` and each `candidates.json` before and after | `test_evaluation_leaves_the_reports_directory_unchanged` |

Build the reports directory by writing `input.json` and `candidates.json` files under `support.reports_of(env)`. The fake CLI returns the same output for every call; the label tests vary the decisions in the past reports, not the judge output.

- [ ] Write the tests above.
- [ ] Run `uv run pytest tests/test_evaluate.py`. Expect an import error.
- [ ] Add `evaluations_dir`, implement `evaluate.py`, and wire the CLI.
- [ ] Add the README row and run `akapen lint README.md`. It reports no `error`.
- [ ] Run the full check below. All pass.
- [ ] Commit: `feat: add eval-judge to replay past runs with a given prompt`.

The full check is `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .` and `uv run ty check src/`.

## After the tasks

The user runs the evaluation by hand, outside the sandbox, because it calls the real Claude CLI.

```bash
git show main:src/akapen/data/judge_prompt.md > "$TMPDIR/baseline_prompt.md"
akapen eval-judge --prompt "$TMPDIR/baseline_prompt.md" --label baseline
akapen eval-judge --prompt src/akapen/data/judge_prompt.md --label lanes
```
