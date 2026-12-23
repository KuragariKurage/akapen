# Rule statistics by agent

## Intent

`akapen stats` adds the replies of Claude Code and Codex together. The two agents have different habits: a habit can appear many times in one week and come from one agent only. The combined rate hides that. It also cannot show the effect of a change that reaches one agent, such as a different hook registration.

This work stores the weekly numbers per agent next to the combined ones, and lets the user list the numbers of one agent.

## Goals

- Store messages, characters and counts per agent for each recounted week.
- Print the report of one agent with `akapen stats --agent claude` or `--agent codex`, as text and as JSON.
- Name the stored weeks that have no numbers per agent, instead of showing wrong or empty numbers for them.

## Non-goals

- A breakdown by model, project or session.
- A switch on the review page. It keeps showing the combined numbers.
- Estimating the numbers per agent of a week whose transcripts are gone.
- Any change to hooks, rules, or what is counted.

## Constraints

- The combined numbers, their meaning and the default text output do not change.
- A `stats.json` written before this work stays valid and is read without a migration.
- The stored file still holds counts only, never reply text.
- The rule for replacing a stored week does not change: a recount replaces the whole bucket when its combined messages are at least as many as the stored ones.

## Stored file

A bucket gets one more key, `agents`.

```json
{
  "weeks": {
    "2026-11-30": {
      "messages": 120,
      "characters": 60000,
      "counts": {"旧称": 12},
      "agents": {
        "claude": {"messages": 90, "characters": 50000, "counts": {"旧称": 4}},
        "codex": {"messages": 30, "characters": 10000, "counts": {"旧称": 8}}
      },
      "computed_at": "2026-12-04T17:00:00+09:00"
    }
  }
}
```

The agent names are the transcript sources, `claude` and `codex`. An agent without a counted reply in the week has no entry. `counts` of an agent has an entry for every detecting rule, zero included, like the combined `counts`. The combined numbers are the sums over the agents.

A bucket without `agents` is valid. A bucket whose `agents` is not an object of valid numbers makes the stored file invalid, as other broken values do.

## The `--agent` option

```text
akapen stats [--weeks N] [--agent claude|codex] [--json]
```

Any other value is a usage error with exit code 2. The update of the stored file is the same with and without the option.

With `--agent`, every number of the report comes from that agent's entry: messages, characters, counts, rates, totals, the rule order and the reference for sparse weeks.

| Stored week in the listed range | With `--agent claude` |
|---|---|
| Has `agents.claude` | Used like a bucket of the combined report |
| Has `agents` but no `claude` entry | Not listed, like a week without a bucket |
| Has no `agents` | Not listed; named in `unsplit_weeks` |

## Report object

`stats.build_report` adds one key, `unsplit_weeks`, after `omitted_weeks`. It lists the weeks in the range that have no numbers per agent, oldest first. Without `--agent` it is always an empty list. The empty report carries the key too, and with `--agent` it can name weeks there.

## Text output

With `--agent`, the first line names the agent. The rest keeps its layout. When there are unsplit weeks, one line names them, after the line about sparse weeks and before the line about the partial week.

```text
エージェント: claude
週       11-23  11-30*
返答        90      40
文字数   50000   20000
1 万字あたりの検出件数
error      0.8     0.5  旧称
エージェント別の集計がない週 2 件を省略: 11-09、11-16
* は集計中の週
```

When no week is listed, the command prints the agent line, then `集計できる返答がありません`, then the line about unsplit weeks when there are any. It exits 0.

## Documentation

README: describe `--agent` in the section `検出の推移`, say that weeks stored before this feature are left out when their transcripts are gone, add `unsplit_weeks` to the JSON example, and update the command table.

## Acceptance cases

| Case | Expected result |
|---|---|
| Replies of both agents in one week | `agents` holds each agent's messages, characters and counts; the combined numbers are their sums |
| Replies of one agent only | `agents` holds that agent only |
| A detecting rule that matches only in the other agent | Zero in this agent's `counts` |
| A stored file without `agents` | Read without an error; the combined report is the same as before |
| A stored bucket whose `agents` is broken (not an object, an entry that is not an object, a negative count) | `stats` exits 1 with the reason; the file is unchanged |
| A recount with as many messages as a stored bucket without `agents` | The bucket is replaced and gets `agents` |
| A recount with fewer messages than a stored bucket without `agents` | The stored bucket stays without `agents` |
| `stats --agent claude --json` with replies of both agents | Messages, characters, counts, rates and totals of Claude Code only |
| `stats --agent codex --json` with the same replies | The numbers of Codex only |
| `--agent` and a week in which that agent has no reply | The week is in neither `weeks` nor `unsplit_weeks` |
| `--agent` and a stored week without `agents` | The week is named in `unsplit_weeks` and is not in `weeks` |
| `--agent` and a week that is sparse for that agent but not in the combined numbers | The week is in `omitted_weeks` |
| `stats --json` without `--agent` and a stored week without `agents` | The week is listed; `unsplit_weeks` is empty |
| Text output with `--agent` | Starts with the agent line; names unsplit weeks before the partial week line |
| Text output without `--agent` | No agent line and no line about unsplit weeks |
| `--agent` when only unsplit weeks are in range | The agent line, the empty message and the unsplit line; exit 0 |
| `stats --agent other` | A usage error; exit 2 |
| `GET <route>stats` | The combined numbers, with an empty `unsplit_weeks` |

## Plan

1. Count, store and validate the numbers per agent in `stats.py`.
2. Add `--agent` to the command, the report and the text output.
3. Describe the option and the new JSON key in the README.

The tests of step 1 go to `tests/test_stats.py`, those of step 2 to `tests/test_stats_cli.py`.

## Left to the builder

- How a reply carries its source from `transcripts.assistant_replies` to `stats`.
- Internal helper names.
