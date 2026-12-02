# Required and Advisory Rule Levels Implementation Plan

> **For agentic workers:** Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task by task. Track progress with the checkboxes.

The goal is to let authors choose whether a writing rule requires a correction or leaves the decision to the agent.

Store the level on each rule. Give all advisory guidance at prompt time and select required rules when enforcing edits, publications and response reminders. Store weekly choices in the existing decision field and derive the rule level when exporting a candidate.

The project uses Python 3.13+, TOML, JSON, the existing HTML/JavaScript review page, pytest, Ruff and ty.

Approved design — [Required and advisory writing rules](../specs/2026-12-02-rule-levels-design.md)

## Global constraints

- Both rule kinds accept `error` and `warn`. An omitted level means `error`. A missing pattern means prompt guidance only.
- A warning-only edit or supported publication succeeds on its first attempt with empty hook output. Keep error handling, matcher exclusions and host registrations intact.
- Change only the bundled bold-list-label rule to `warn`. Existing user configuration is opt-in. Use temporary rule files, reports and installation destinations for verification.
- Preserve the weekly report format, IDs, lock discipline and applied status. Use the existing review skill to apply decisions.

## Review focus

1. An invalid non-string level produces a rule validation error with the rule location (task 1).
2. Fixing the last required match permits the identical remaining warning on retry (task 2).
3. A saved previous-response match for a newly advisory rule must not be presented as a required correction or hide another required match (task 2).
4. Rendering into a managed document with custom prose and a suggestion containing a pipe preserves prose and Markdown columns (task 3).
5. A report containing a legacy ban, a new warning, a skip and an already-applied warning survives reload, export and application (tasks 4 and 5).

## Task 1 — Load rule levels and validate examples

Work in `src/akapen/rules.py`, `tests/test_rules.py`, `tests/test_init_check.py`.

Interface contract — Extend `Rule` with a trailing field `level: Literal["error", "warn"] = "error"`. Existing callers keep using `load_rules(path)` and `RuleSet.all`.

- [x] Extend the loader tests for both kinds, omitted and explicit error levels, a warning with a pattern and a patternless warning. Use `assert entry.level == expected`. For `"info"`, an empty string, an integer or an array, assert `RulesError` names the entry and the invalid field. In the CLI example tests, verify a broken warning example still makes `akapen check` exit 1 and name the rule.
- [x] Run `uv run pytest tests/test_rules.py tests/test_init_check.py`. Observe failure on the new field or on a valid warning being rejected. Ensure the broken-example test reaches the example checker.
- [x] Add the allowed key and validate explicit values in the shared rule parser. Pass the resolved level to the frozen rule. Keep all patterns eligible for example validation. Repeat the same test command and require it to pass.

## Task 2 — Apply levels at each hook event

Work in `src/akapen/hook.py`, `tests/test_hook.py`, `tests/test_hook_doc.py`, `tests/test_matching.py`.

Interface contract — `hook_output(mode, payload, rule_set, doc)` retains its existing output contract. Consume `Rule.level` from task 1. The general-purpose matcher continues to report matching examples at both levels.

- [x] Use temporary rules containing one error, one patterned warning and one patternless warning. Assert that ordinary prompt guidance includes each warning label and full suggestion, separate from the required instructions. Exercise both word and usage warnings and the existing optional document path.
- [x] For a Markdown write, a Codex patch and supported publication payloads, assert warning-only stdout is `""`. For a mixed match assert the existing edit block or publication denial contains the required correction only. Remove the required match, resend the content and assert stdout is `""`. Use fixture payloads for publication.
- [x] Send a mixed response to `stop` and two prompts in the same session. Only the first prompt includes the required match in previous-response feedback. Repeat with two errors originally recorded and one subsequently reclassified as a warning. Check the ordinary warning guidance independently of previous-response feedback.
- [x] Run `uv run pytest tests/test_hook.py tests/test_hook_doc.py tests/test_matching.py tests/test_rules.py` and confirm the new cases expose the old behavior.
- [x] In `collect_hits`, select required rules before matching. In `prompt_output`, group required entries and append advisory labels and suggestions, including entries without patterns. When consuming an old session record, validate the existing record normally and filter its entries by current level before formatting feedback. Re-run the tests and require them to pass.

## Task 3 — Ship and document the first advisory rule

Work in `src/akapen/data/templates/rules.toml`, `src/akapen/data/templates/ja-banned-words.md`, `src/akapen/render.py`, `README.md`; tests in `tests/test_rules.py`, `tests/test_install.py` and `tests/test_templates.py`.

Interface contract — Keep `render(markdown: str, rules_path: Path) -> str` and both existing section markers. Add a level column to each generated section. Both installers already use this renderer.

- [x] Assert that the bold-label rule is the only bundled warning. Test both installers in temporary destinations and verify the document explains when an author may keep a label identifying a value. Check a custom document containing prose outside the generated sections and a suggestion containing `|`. Confirm that `render --check` detects stale content and passes after rendering. Update assertions that depend on the old columns.
- [x] Run `uv run pytest tests/test_rules.py tests/test_install.py tests/test_templates.py` and confirm the tests fail for the expected missing level or rendered output.
- [x] Mark the bold-label rule advisory, keep its pattern and update its suggestion. Revise the packaged prose and headings so a warning reads as a recommendation. Document opt-in for existing rules, the default level and both publication outcomes in the README. Explain that owners of custom documents may need to update their own introductory prose.
- [x] Refresh the packaged sections with `uv run akapen render --rules src/akapen/data/templates/rules.toml --output src/akapen/data/templates/ja-banned-words.md`. Repeat the task tests and run the same render command with `--check`. Require exit 0 from both.

## Task 4 — Persist, export and apply weekly choices

Work in `src/akapen/reports.py`, `src/akapen/review.py`, `src/akapen/cli.py`, `skills/akapen-review/SKILL.md`, `skills/akapen-review/references/writing-patterns.md`; tests in `tests/test_scan.py`, `tests/test_report_dirs.py`, `tests/test_usage.py`, `tests/test_kept.py`.

Interface contract — The existing review POST accepts `{"id": ..., "decision": "warn"}` alongside `"ban"`, `"keep"` and null. `decisions(path: Path) -> list[dict[str, Any]]` adds `level` to each exported item, in report order.

- [x] Extend the local HTTP tests for warning selection, undo, reload, timestamps and the 409 response for an applied candidate. For a mixed legacy/new report, assert `[(i["id"], i["level"]) for i in exported] == [("old-ban", "error"), ("new-warn", "warn")]`. Verify original report fields survive. Mark both applied and assert the next export is empty. Include warning decisions in the completion summary and test idle exit.
- [x] Exercise the scan with configured word and usage warnings and a previously skipped candidate. Confirm existing scan and judge exclusions cover all three. Use the existing fake judge.
- [x] Run `uv run pytest tests/test_scan.py tests/test_report_dirs.py tests/test_usage.py tests/test_kept.py` to expose the review endpoint and export failures.
- [x] Extend review validation and summary counts, and derive the exported level from the decision. Reuse existing atomic updates and locks. Update CLI help and the skill's instructions to write the selected level, explain the exception for a warning, validate examples, and mark applied after successful application. Update old exact-output assertions to include the exported level. Repeat the task tests.

## Task 5 — Verify the weekly review experience

Work in `src/akapen/data/review_page.html`, `README.md`, `docs/review-screen.png`; reuse `tests/support.py` and the temporary server and reports in `tests/test_scan.py`.

Interface contract — Each card uses the decision values from task 4. The actions read “修正を必須にする”, “修正を勧める” and “見送る”.

- [x] With a temporary mixed report, open the locally served review page. Verify the missing warning action before editing it. Then update the buttons, decided labels, counters, filters, undo and completion copy. Refresh the existing sample screenshot and weekly README instructions together.
- [x] Have an independent verifier use the local page to select all three actions, reload, undo one accepted choice and select it again. Check visible counts and the CLI export. After applying the accepted candidates to temporary rules using the skill procedure, run `akapen check`, mark the candidates applied, reopen the page and verify read-only cards and empty export. Repeat the registered hook's warning-only and mixed publication checks with fixture payloads. Record what ran locally and distinguish that from live host validation.
- [x] Run `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, and `uv run ty check src/`. Require all four commands to exit 0.
