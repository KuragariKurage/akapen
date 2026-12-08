# Rule statistics charts

## Intent

The trend view of the review page lists numbers only. The user wants to see at a glance whether the rules work. Two charts answer two questions: one line chart for the whole picture, and one small line per rule for the detail. The user chose this pair from a mockup drawn with real data.

## Goals

- Show the total rate of `error` rules and of `warn` rules per week in one line chart at the top of the view.
- Show the trend of each rule as a small line in its table row.
- Keep the page one HTML file with no external script, and keep its content security policy.

## Non-goals

- A chart library, export, zoom, or a chooser for the number of weeks.
- Charts in the terminal output of `akapen stats`.
- A separate chart per rule in a grid. The user saw that option and did not choose it.

## Approaches

Three forms were drawn in the mockup: a line chart of totals, a small line per table row, and a grid of small bar charts. The user chose the first two together. The grid takes much space and cannot hold every rule.

The totals are computed on the server and added to the report object, so a Python test covers them. The page only draws.

## Report object

`stats.build_report` adds one key, `totals`, after `weeks`. `akapen stats --json` and `GET <route>stats` both carry it. The text output of `akapen stats` does not change.

```json
{
  "totals": [
    {"level": "error", "rates": [69.9, 19.8]},
    {"level": "warn", "rates": [43.8, 50.7]}
  ]
}
```

The two entries always come in this order. A rate is the sum of the counts of all listed rules at that level in the week, times 10,000, divided by the week's characters, rounded to one decimal. A `null` count adds nothing. A week with no characters gives `null`. With no weeks, `totals` is an empty list.

## Line chart of totals

The chart sits above the table, inside the same card, with the caption `全体の推移（1 万字あたりの件数）`.

| Part | Decision |
|---|---|
| Series | `必須ルールの合計` from the `error` entry and `推奨ルールの合計` from the `warn` entry |
| Legend | Both names with a colour mark, above the plot |
| Axes | One y axis from zero to a rounded maximum with four grid lines; week dates on the x axis |
| Marks | Lines 2px wide; a round marker per week with a ring in the surface colour |
| Partial week | The last segment is dashed and its marker is hollow |
| End labels | `必須` and `推奨` with the latest value, in the text colour, right of the last marker |
| Hover | A vertical guide and a tooltip with the week and both values |
| Missing value | A `null` rate breaks the line at that week |

The series colours are CSS variables on the page, with a light and a dark value each. They come from a palette that was checked for colour-blind separation in both modes.

| Variable | Light | Dark |
|---|---|---|
| `--series-1` | `#257de0` | `#338ced` |
| `--series-2` | `#f47230` | `#e76624` |

## Table with a small line per rule

The table keeps one row per rule with a match, in the order of the report. Its columns change.

| Column | Content |
|---|---|
| `ルール` | The rule label |
| (no heading) | `必須` or `推奨` |
| `推移` | A small line of the rule's weekly rates, scaled to the row's own maximum |
| `最大` | The highest rate in the listed weeks |
| `直近の完了週` | The rate in the latest complete week, or in the partial week when no week is complete |

The small line is drawn in a quiet colour, with one marker in `--series-1` on the latest complete week. Hovering it shows every week with its rate. The same list is the accessible name of the drawing, so the numbers are not available by hover only. A `null` rate is drawn as zero and shown as `-` in the list.

The line below the table that names rules without a match, the note about the partial week, and the empty message stay as they are.

## Acceptance cases

| Case | Expected result |
|---|---|
| Rules at both levels with counts in two weeks | `totals` has the `error` and `warn` entries, in that order, with the rates defined above |
| A rule with a `null` count in one week | That week's total counts it as zero |
| A week with zero characters | `null` in both total rates for the week |
| No listed week | `totals` is an empty list |
| `akapen stats --json` | The object carries `totals` |
| `akapen stats` without `--json` | The text output is unchanged |
| `GET <route>stats` | The object carries `totals` |
| The page source | Defines `--series-1` and `--series-2` for light and dark, names both series, has the column `推移`, and uses no `innerHTML` |

Drawing cannot be checked by the Python tests. The orchestrator opens the page in a browser with real data after the build.

## Plan

1. Add `totals` to `build_report` with tests in `tests/test_stats_cli.py` and `tests/test_review_stats.py`.
2. Draw the line chart and the small lines in `review_page.html`, replace the week columns of the table, and extend the page test.
3. Update the JSON example in the README section on `stats` and the description of the view.

## Left to the builder

- Sizes, spacing and helper names in the page script.
- How the y axis maximum is rounded.
