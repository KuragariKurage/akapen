# Sparse weeks in the rule statistics

## Intent

A week with very few replies gives rates that mean little. In the first real use, the two oldest weeks held only a small fraction of the replies of an ordinary week. Their rates set the `最大` column of several rules and bent the small lines in the table. The total chart also started from those two points.

Such weeks appear when old transcripts have been deleted, and after a break from work. They should not shape the report. This work also replaces measured numbers in the README examples with sample values.

## Goals

- Leave weeks with too little text out of the report, and say that they were left out.
- Keep those weeks in the stored file.
- Show sample values, not measurements, in the README examples.

## Non-goals

- A setting for the cut-off.
- Drawing sparse weeks in a fainter style. Leaving them out keeps the scales and the `最大` column simple.
- Changing what is counted or stored.

## Which weeks are left out

Take the stored weeks inside the listed range. The largest character count among the complete weeks is the reference. A complete week is sparse when its characters are fewer than one tenth of the reference. Sparse weeks are left out of the report.

The partial week is never left out. It is already marked as provisional. With no complete week, or only one, nothing is left out.

## Report object

`stats.build_report` adds one key, `omitted_weeks`, after `weeks`. It lists the weeks that were left out, oldest first, and is an empty list when there are none. The empty report carries it as an empty list too.

```json
{
  "weeks": [
    {"week": "2026-11-23", "partial": false, "messages": 900, "characters": 300000}
  ],
  "omitted_weeks": ["2026-11-16"]
}
```

Everything else is computed from the listed weeks only: counts, rates, totals, the rule order and the rules without a match. The latest complete week is the latest listed complete week.

## Text output

When weeks were left out, one line names them, placed directly before the line about the partial week.

```text
返答の少ない週 2 件を省略: 10-19、10-26
```

The line is absent when no week was left out.

## Review page

Below the table, the view shows the same sentence with dates written as `10/19、10/26`. It is placed before the note about the partial week and is absent when no week was left out. The text is set with `textContent`.

## README

The text example in the section on `stats` shows measured numbers. Replace the three numeric header rows and the rate rows with round sample values that agree with each other, and add the line about left-out weeks to the example. Add `omitted_weeks` to the JSON example. Say in one sentence that weeks with fewer than a tenth of the characters of the largest complete week are left out.

## Acceptance cases

| Case | Expected result |
|---|---|
| A complete week with fewer than a tenth of the characters of the largest complete week | Not in `weeks`; named in `omitted_weeks` |
| A complete week with exactly a tenth | Listed |
| A partial week with very few characters | Listed, and never in `omitted_weeks` |
| A range with one complete week only | Nothing is left out |
| A sparse week whose rule counts are high | Rates, totals, the `最大` data and the rule order ignore it |
| `akapen stats --json` | Carries `omitted_weeks`, also as an empty list |
| `akapen stats` with a sparse week | Prints the line that names the left-out weeks before the partial week line |
| `akapen stats` without a sparse week | Does not print that line |
| The stored file after an update | Still holds the sparse week |
| `GET <route>stats` | Carries `omitted_weeks` |
| The page source | Has the sentence about left-out weeks and sets it as text |

## Plan

1. Leave sparse weeks out in `stats.build_report` and print the line in `format_report`, with tests in `tests/test_stats_cli.py`.
2. Show the note on the review page, with tests in `tests/test_review_stats.py`.
3. Update the README examples and text.

## Left to the builder

- Helper names.
- The sample values in the README, as long as they are round and consistent.
