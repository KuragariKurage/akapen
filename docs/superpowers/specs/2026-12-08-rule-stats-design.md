# Rule statistics

## Intent

akapen turns the user's complaints into rules and tells the agent those rules before it writes. Nothing shows whether a rule works. The user adds a rule, and cannot see if the agent then writes that word or habit less often. Without that number the loop of complaint, rule and review has no feedback, and the list of rules only grows.

This work measures, per week and per rule, how often the agent's Japanese replies match each rule, and shows the trend in the terminal and on the review page. The user can then see which rules took effect, which did not, and which never match. It is the third project that followed the comparison with the yomiyasu skill. A skill for revising existing documents and rules scoped by destination come later.

## Evidence

A prototype counted the matches in this user's transcripts with the current personal rules. It read 7,478 Japanese replies from the last six weeks in 6.8 seconds. Most rules were deployed around the week of 2026-11-30.

| Rule | Level | 11-09 | 11-16 | 11-23 | 11-30 | 12-07 |
|---|---|---|---|---|---|---|
| `確かめる、確かめ` | error | 12.5 | 15.1 | 7.7 | 0.2 | 0.6 |
| `太字ラベルの箇条書き` | error | 12.6 | 13.8 | 10.3 | 1.8 | 0.0 |
| `版` | error | 3.6 | 3.1 | 1.2 | 0.2 | 0.2 |
| `1 項目に 3 文以上ある箇条書き` | error | 11.1 | 12.0 | 10.0 | 8.2 | 4.8 |
| `100 字以上の文` | error | 4.6 | 6.2 | 4.7 | 4.9 | 4.1 |
| `60 字以上の文` | warn | 36.1 | 42.9 | 37.9 | 41.5 | 34.7 |

The values are matches per 10,000 characters of reply text. Word rules dropped to almost zero once they were deployed. The list rule fell slowly. The sentence rules were added on 2026-12-08, so their rows are the baseline before any effect. Four of the 87 detecting rules had no match in six weeks.

Three facts shape the design.

- Counting from transcripts works for past weeks, so a new rule gets its baseline without waiting.
- The count is fast enough for a weekly run and for a command run by hand.
- Claude Code deletes old transcripts, so the weekly numbers must be stored to keep a trend.

## Goals

- Count matches per rule and per week in the agent's Japanese replies, at both levels.
- Keep the weekly numbers after the transcripts are gone.
- Print the trend with one command, as text and as JSON.
- Show the trend on the review page next to the candidates.
- Update the numbers on every weekly run without extra setup.

## Non-goals

- Counting hook reports for documents and publications. A blocked text is corrected before it stays.
- Dropping rules from the prompt reminder, or any other automatic change to rules.
- Recording when a rule was added, and marking that date in the trend.
- A breakdown by project, agent or session.
- Showing how often a new candidate would have matched in past replies.

## Anti-goals

- Storing reply text. The stored file holds counts only.
- A review page that reads transcripts and makes the user wait.
- A failed count that makes the weekly candidate run fail.
- Losing stored weeks because of a later, smaller recount.

## Constraints

- Transcripts are read as the weekly scan reads them: main-thread replies of Claude Code and final answers of Codex.
- Old transcript files disappear over time, so a recount of an old week can see fewer replies than before.
- The review server stays local, token-protected and free of external requests. Its content security policy does not change.
- A hook must not become slower. Nothing in this work runs inside a hook.

## Approaches

Two sources for the numbers were considered.

1. Log every hook report as it happens. It also covers documents, but it starts empty, sees `error` rules only, and adds a write to every hook call.
2. Count matches in the transcripts with the current rules. **Chosen.** It gives past weeks at once, covers `warn` rules, and reuses the reader of the weekly scan.

Two ways to keep the numbers were considered.

1. One snapshot per run, covering the period since the last run. Periods then differ in length and cannot be compared.
2. One bucket per calendar week in a single file, recounted while the transcripts exist. **Chosen.**

The user handed the choice of method to the designer.

## What is counted

A reply is counted when it is an assistant message that the weekly scan would read and its prose contains Japanese, by the same test the scan uses for its sample. Replies after `now` are left out.

| Measure | Definition |
|---|---|
| Week | The Monday, as `YYYY-MM-DD`, of the reply's date in the time zone of `now` |
| Messages | The number of counted replies in the week |
| Characters | The non-space characters of the reply prose, after the scan's removal of code, quotes and URLs |
| Count | The number of matcher reports for a rule in the full reply text |
| Rate | Count times 10,000 divided by characters, rounded to one decimal |

Every rule with a `pattern` or a `check` is counted, at both levels, through `matching.find_hits`. A week's bucket has an entry for each such rule, zero included. Rules that are guidance only have no entry.

## Stored file

The numbers live in `stats.json` in the reports directory.

```json
{
  "weeks": {
    "2026-11-30": {
      "messages": 1771,
      "characters": 546759,
      "counts": {"版": 12, "100 字以上の文": 268},
      "computed_at": "2026-12-09T10:00:00+09:00"
    }
  }
}
```

An update recounts N calendar weeks: the week that contains `now` and the N - 1 weeks before it. N is 8 unless given. The recount starts at 00:00 on the Monday of the earliest week, in the time zone of `now`. A week with no counted reply gets no bucket. For each recounted week:

- when the file has no bucket for the week, the new bucket is stored;
- when the new bucket has at least as many messages as the stored one, it replaces the stored one;
- when it has fewer messages, the stored bucket stays, because transcripts were deleted since.

Weeks outside the recounted range are not touched. The file is written atomically under the lock the reports directory already uses. A stored file that cannot be parsed is an error and is left as it is.

## The `stats` command

```text
akapen stats [--weeks N] [--json]
```

`stats` updates the stored file from the transcripts, then prints the recounted range, oldest first. Only weeks that have a bucket are listed. The week that contains `now` is marked as partial.

`--weeks` takes a positive integer, and any other value is a usage error with exit code 2. `now` is the current local time. A hidden `--now` option sets it, as for `scan` and `run`.

`--json` prints one object.

```json
{
  "weeks": [
    {"week": "2026-11-30", "partial": false, "messages": 1771, "characters": 546759}
  ],
  "rules": [
    {"label": "版", "kind": "word", "level": "error", "counts": [12], "rates": [0.2]}
  ]
}
```

`rules` lists the detecting rules of the current rules file. `counts` and `rates` have one value per listed week. A value is `null` when the week's bucket has no entry for the rule, and a rate is also `null` when the week has no characters. Labels that are stored but no longer in the rules file are left out.

Rules are ordered by the unrounded rate in the latest complete week, highest first. A missing rate counts as zero. Ties are ordered by the total count over the listed weeks, then by rule order: word rules first, then usage rules, each in file order. When no complete week is listed, the partial week is used.

Text output shows the same data.

```text
週                 11-23  11-30  12-07*
返答                1172   1771    787
文字数            519246 546759 219104
1 万字あたりの検出件数
warn    37.9   41.5   34.7  60 字以上の文
error   10.0    8.2    4.8  1 項目に 3 文以上ある箇条書き
error    7.7    0.2    0.6  確かめる、確かめ
検出なし 4 件: 白リスト、黒リスト、床、手番
* は集計中の週
```

A rule whose counts are all zero or `null` in the listed weeks has no match. It is not printed as a row, and is named on the `検出なし` line. A `null` value is printed as `-`. When no week is listed, the command prints `集計できる返答がありません` and exits 0.

| Exit code | Meaning |
|---|---|
| 0 | The numbers were updated and printed |
| 1 | The rules or the stored file cannot be read, or the file cannot be written. The reason goes to standard error |

## Weekly run

`akapen run` updates the stored file with the default range, after it has written its input file and before it calls the judge. A judge failure therefore does not skip the update. A failure of the update does not change the result of the run: the reason is printed to standard error with the prefix `run: stats:`, and the run continues. `akapen scan` does not update the numbers.

## Review page

The review server answers `GET <route>stats` with the object that `akapen stats --json` prints, built from the stored file and the current rules. It does not read transcripts and does not update the file. The server gets the reports directory from the command and loads the rules from the default rules path on each request. When the stored file or the rules cannot be read, it answers with empty `weeks` and `rules`.

The page gets a fourth view button, `検出の推移`, next to the three candidate views. The view shows one table.

```text
検出の推移（1 万字あたりの件数）
                                        11/23  11/30  12/07*
60 字以上の文                    推奨    37.9   41.5   34.7
1 項目に 3 文以上ある箇条書き    必須    10.0    8.2    4.8
確かめる、確かめ                 必須     7.7    0.2    0.6

検出のないルール 4 件: 白リスト、黒リスト、床、手番
* は集計中の週
```

Rows follow the order of the JSON. The level is shown as `必須` or `推奨`. Rules with no match in the listed weeks are named below the table. With no weeks, the view says `まだ集計がありません。akapen stats を実行してください。` The candidate views, the tally and the done button behave as before.

## Documentation

Update the README: the feature list, a short section on `stats`, the command table, and the review section. Add one step to the `akapen-review` skill: after the user has chosen, run `akapen stats --json` and name the `error` rules whose rate did not fall.

## Unchanged

- Rules, the matcher, the hooks and the `lint` command.
- What the weekly scan collects and what the judge receives.
- Candidate decisions, `decisions`, `mark-applied` and the notice.
- The security checks of the review server.

## Acceptance cases

| Case | Expected result |
|---|---|
| Japanese replies in two different weeks | Two buckets, keyed by the Mondays, with their messages and characters |
| A reply on Sunday 23:59 and one on Monday 00:00 in the time zone of `now` | Counted in different weeks |
| A reply with a banned word, a `warn` pattern and a three-sentence list item | Each rule's count rises by one |
| A banned word inside a code span or a quoted line | Not counted |
| A reply without Japanese, a user message, a sidechain message | Not counted in messages, characters or counts |
| A Codex final answer in Japanese | Counted |
| A detecting rule with no match in a week | Its entry in the bucket is zero |
| A rule with neither `pattern` nor `check` | No entry in any bucket |
| A reply older than the recounted range, or later than `now` | Not counted |
| First update | The stored file is created with the recounted weeks |
| Recount with at least as many messages as stored | The bucket is replaced, and a newly added rule gets its count |
| Recount with fewer messages than stored | The stored bucket stays |
| A stored week outside the recounted range | Untouched |
| A stored file that cannot be parsed | `stats` exits 1 with the reason; the file is unchanged |
| `stats --json` | The object described above, weeks oldest first, the current week partial |
| A stored week that has no entry for a newer rule | `null` in that rule's `counts` and `rates` for the week |
| Rule order | By unrounded rate in the latest complete week, then total count, then word rules first and usage rules second, each in file order |
| Text output | Header with `*` on the partial week, one row per matching rule, the `検出なし` line |
| `stats --weeks 4` | Four weeks are recounted and listed |
| No week in the listed range | The empty message; exit 0 |
| `stats --weeks 0`, a negative number or a word | A usage error; exit 2 |
| Rules that do not load | `stats` exits 1 with the reason |
| `akapen run` with a working judge | The stored file is updated |
| `akapen run` when the stored file cannot be parsed | Candidates are written; exit 0; the reason on standard error |
| `akapen run` with a failing judge | The stored file is updated; exit 1 as before |
| `akapen scan` | The stored file is not created |
| `GET <route>stats` with a stored file | The same object as `stats --json`, without reading transcripts |
| `GET <route>stats` with no stored file | Empty `weeks` and `rules`, status 200 |
| The review page | Contains the `検出の推移` view and requests `stats` |

## Left to the builder

- Internal types and helper names beyond the interfaces in the plan.
- Column widths of the text output.
- The markup and styling of the new view, within the look of the page.
- The exact wording of the README and the skill step.
