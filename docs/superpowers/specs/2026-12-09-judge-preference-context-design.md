# Judge preference context

## Intent

The weekly judge finds `judged` and `usage` candidates in the agent's Japanese replies. Today it knows the user's past choices only as lists of words to exclude: `banned`, `banned_usages`, `kept` and `kept_usages`. It does not see why a rule was adopted, which words the user complained about, or what the user declined. Its notion of "hard to read" is the fixed examples in the prompt.

This work gives the judge the user's past choices as examples, so that its candidates come closer to what the user adopts. It must not narrow the judge to the user's known preferences. Part of every run keeps looking for kinds of poor Japanese that the examples do not cover, including phrasing typical of AI-written Japanese. Adopted candidates of that kind become examples in later runs, so the preferences widen over time.

An offline evaluation replays past runs and compares the new judge with the current one before the change is trusted.

## Evidence

Four runs exist in the reports directory, from 2026-11-27 to 2026-12-04.

| Kind | Candidates | Adopted (ban or warn) | Declined (keep) | Adoption rate |
|---|---|---|---|---|
| `judged` | 25 | 19 | 6 | 76% |
| `usage` | 13 | 4 | 9 | 31% |
| `flagged` | 5 | 3 | 2 | 60% |

`usage` has the most room to improve.

Each run directory keeps `input.json` and `candidates.json`. The input holds the `banned` and `banned_usages` snapshot of its time, so a run can be replayed with the rules it had. `kept` and `kept_usages` appear only in the input of 2026-12-04, but they can be rebuilt from the decisions of earlier runs.

The sample is the largest part of the judge input: the last two runs hit the 120,000-character limit. The adopted rules, reduced to label, suggestion and one hit, take about 8,500 characters for the current 89 rules.

## Goals

- Give the judge, per run, the adopted rules, the user's past complaints and the declined candidates as examples.
- Split the `judged` and `usage` candidates of one judge call into a preference lane and an exploration lane, and record the lane of each candidate.
- Keep the cost of a weekly run close to today's: one judge call per run.
- Provide an offline evaluation that replays past runs with a given prompt and scores the candidates against the user's decisions.

## Non-goals

- A reason field for declined candidates. If added later, it is optional for the user.
- Showing the lane on the review page.
- Changing `flagged` candidates or the complaint detection.
- Alternating preference and exploration runs.
- A second judge call per run.
- Matching `usage` candidates to rules by meaning in the evaluation.

The alternating runs and the second call are the fallbacks if the evaluation shows that the exploration lane is anchored by the examples.

## Anti-goals

- A judge that only proposes variants of adopted words.
- An evaluation that leaks the future: context for a replayed run built from decisions made after it.
- An evaluation that changes the reports directory: `state.json`, `latest.json`, or any run's `candidates.json`.
- Asking the user to label new candidates to make the evaluation work.

## Constraints

- The judge keeps its isolation: no tools, no MCP, no user settings, no saved session.
- The judge input is untrusted transcript text. The new example data comes from the user's rules and from candidates the user already reviewed, but the prompt still tells the judge to ignore instructions inside the input.
- Candidate validation stays strict. A candidate that does not fit the schema is dropped, as today.
- `kind` keeps its values `flagged`, `judged` and `usage`, because the akapen-review skill writes rules by `kind`.
- The evaluation calls the real Claude CLI. It needs network access and the user's login, so it is run by hand outside the sandbox, never by the weekly schedule or the test suite.

## Approaches

Three ways to keep exploration from being narrowed by the examples were considered.

1. One judge call with two lanes. The prompt sets a quota per lane, and each candidate names its lane. **Chosen.** The cost stays near today's. The exploration lane reads the same examples and may lean toward them; the evaluation measures this.
2. Two judge calls per run: one with the examples, one without. Exploration is free of the examples, but the run reads the sample twice and doubles the cost. The user rejected the doubled cost.
3. Alternate runs between preference and exploration. The cost stays the same, but each lane runs every other week. Kept as the first fallback.

For the evaluation labels, three options were considered.

1. Score only candidates that match an original candidate of the replayed run.
2. Also use the decisions of later runs and the current rules as labels, and list what stays unlabeled. **Chosen by the user.** It scores new candidates without extra work for the user.
3. Ask the user to label new candidates. Rejected: it adds review work.

## Judge input

`akapen run` adds one key, `preferences`, to the judge input. The existing keys keep their meaning.

```json
{
  "preferences": {
    "rules": [
      {"kind": "word", "label": "...", "suggestion": "...", "hit": "..."}
    ],
    "complaints": [
      {"word": "...", "meaning": "..."}
    ],
    "declined": [
      {"kind": "judged", "word": "...", "meaning": "..."}
    ]
  }
}
```

| Key | Source | Content |
|---|---|---|
| `rules` | The current rule file, word and usage rules | `kind` (`word` or `usage`), `label`, `suggestion`, the first hit or null |
| `complaints` | `flagged` candidates of all runs whose decision is `ban` or `warn` | `word`, `meaning` |
| `declined` | Candidates of all runs whose decision is `keep` | `kind`, `word`, `meaning` |

All three lists are included in full; there is no sampling. A candidate with a missing or invalid `word` or `meaning` is left out of the lists, in the same way `kept_candidates` rejects malformed entries.

## Judge prompt

The prompt keeps the `flagged` section and the output schema, with one new field: `lane`. It is `"preference"` or `"exploration"` for `judged` and `usage` candidates, and `null` for `flagged` candidates.

| Lane | `judged` limit | `usage` limit | What it looks for |
|---|---|---|---|
| `preference` | 10 | 5 | Kinds the user adopted or complained about in `preferences`, avoiding kinds like the declined ones |
| `exploration` | 5 | 3 | Kinds not represented in `preferences`: literal translations, metaphors, vague nouns, phrasing typical of AI-written Japanese |

The exploration lane must not reuse a kind that `preferences.rules` already covers. The totals stay at today's limits of 15 `judged` and 8 `usage`. A word or habit appears in one lane only. Exclusions do not change: `banned`, `banned_usages`, `kept` and `kept_usages`.

`parse_candidates` drops a candidate whose `lane` does not match its `kind` as above. It does not enforce the quotas. The candidate record in `candidates.json` stores `lane`. The review page, the export and the akapen-review skill ignore it.

## Offline evaluation

A new command replays saved runs with a given prompt.

```text
akapen eval-judge --prompt FILE [--label NAME] [--run DIR ...] [--repeats N]
```

| Option | Meaning |
|---|---|
| `--prompt` | The judge prompt to evaluate. The new prompt is the packaged one; the baseline is the current prompt, saved by the user from Git before the change |
| `--label` | A name for this variant in the report, defaulting to the prompt's file name |
| `--run` | Run directories to replay, defaulting to every run directory with `input.json` and `candidates.json` |
| `--repeats` | Judge calls per run, defaulting to 1 |

The command is a developer tool. Like `notice` and `mark-applied`, it has no help text.

### Replaying a run

For a replayed run R, the input is R's `input.json` with two changes.

- `kept` and `kept_usages` are rebuilt from the `keep` decisions of runs before R, replacing any stored value.
- `preferences` is built from runs before R. Its `rules` are the current rules whose label words, or usage label, appear in R's `banned` or `banned_usages`. A rule added after R is therefore left out.

The baseline prompt reads the same input. It does not know `preferences` and ignores it, so both variants see the same data.

"Runs before R" means run directories whose names sort before R's name. Names are timestamps, and a `-N` suffix sorts after the name without it.

The baseline prompt returns no `lane`. The evaluation therefore parses judge output leniently: it applies the checks of `parse_candidates` except the `lane` check, and records a missing or invalid `lane` as `none`. The weekly run keeps the strict check.

### Labels

Each returned candidate of kind `judged` or `usage` gets a label from the decisions of all runs and the current rules.

| Label | Condition |
|---|---|
| `adopted` | The word, or usage name, was decided `ban` or `warn` in any run, or it is a label word of a current rule that is not in R's `banned` |
| `declined` | The word, or usage name, was decided `keep` in any run |
| `unlabeled` | Neither |

When a word has both decisions, the decision of the latest run wins. Words are compared after trimming white space and a leading `〜`. Usage names are compared exactly, so most new usage candidates stay unlabeled. This is a known limit.

### Report

Each invocation writes a directory under `<state dir>/evaluations/`, named like a run directory. It holds the input of each replayed run and `report.json`. The report keeps the parsed candidates, or the error, of every run and repeat. The command also prints a text summary.

Per variant, per lane (the baseline has a single lane `none`) and per kind, the report gives:

- the number of candidates;
- the number labeled `adopted`, `declined` and `unlabeled`;
- the adoption rate among labeled candidates;
- the unlabeled candidates.

Each unlabeled candidate is listed with `word`, `meaning` and the first example, for the user to read if they want. The report also lists, per replayed run, the candidates of each lane side by side. To judge whether the exploration lane is anchored, the user compares two reports: one from the baseline prompt and one from the new prompt. The decision is the user's.

A judge failure for one run and repeat is recorded in the report and does not stop the other calls. The command exits with status 1 if every call failed.

### Expected cost

With four runs and one repeat, one variant makes four judge calls, each about as large as a weekly run. Evaluating the baseline and the new prompt costs about as much as eight weekly runs.

## Decisions left to the builder

- The module that builds `preferences`.
- The exact wording of the new prompt, within the rules above.
- The text summary layout.
- How the evaluation reuses the judge call.

The code that builds `preferences` should share the reading of past candidates with `kept_candidates`. The evaluation must use the same isolation flags and token handling as `run_judge`.

Calls made by the designer and open to the user's correction:

- The lane quotas: 10 and 5 for preference, 5 and 3 for exploration.
- A candidate with a wrong `lane` is dropped.
- The evaluation output lives under `<state dir>/evaluations/`, outside the reports directory.
- The evaluation is a hidden `akapen` subcommand rather than a separate script.
- Run order follows the run directory names.
- The evaluation parses `lane` leniently, so the baseline prompt can be scored.
