# Rule levels by working directory

## Intent

A rule has one level everywhere. Some writing deserves a stricter standard than the rest: text for a public repository or a personal blog, for example. Today the only way to hold that text to a stricter standard is to raise the level for every session, which also stops work where the rule is only advice.

This work lets the rules file change the level of a rule for sessions under a given directory.

## Goals

- A rule can be `error` under one directory and `warn` elsewhere, or the reverse.
- Hooks and `akapen lint` use the level that applies to the working directory.
- A rules file without the new table behaves exactly as before.

## Non-goals

- Turning a rule off for a directory.
- Choosing the level by the destination of a command, such as the repository named in `gh pr create --repo`.
- Scoped levels in statistics and in the rendered document.
- Glob patterns in paths.

The weekly scan, `akapen stats`, the review page and `akapen render` keep the level written on the rule.

## Approaches

1. A top-level `[[scope]]` table that names a directory and the levels that apply under it. Chosen: one entry shows everything that is stricter for one place, and rules stay unchanged.
2. A `levels` key on each rule that lists directories. Rejected: the same directory is repeated on every rule, and a reader cannot see what holds for one place.
3. One rules file per directory, picked up from the project. Rejected: rules and their examples would be copied between files, and a project file changes behaviour for everyone who opens the project.

## Rules file

```toml
[[scope]]
path = "~/writing/public-notes"
levels = { "カタカナ語の語尾の長音" = "error", "60 字以上の文" = "error" }
```

- `path` is a directory. It must start with `/` or `~/`, or be exactly `~`. A leading `~` stands for the home directory. A trailing `/` is allowed.
- `levels` maps a rule label to `error` or `warn`. It must name at least one rule.
- `[[scope]]` may appear any number of times, including zero.

Loading fails with a `RulesError` that names the entry when:

- a key other than `path` and `levels` is present, or one of them is missing
- `path` is empty or uses a form other than those listed above
- two entries have the same path after normalization
- `levels` is empty, names a label that no rule has, or holds a value other than `error` and `warn`

`akapen check` reports these through its existing error line and exit status.

## Which level applies

A scope applies to a working directory when the directory is the scope path or lies below it. The comparison is by path components after normalization (`~` expanded, `.` and `..` and repeated separators removed), so `/a/notes-old` is not below `/a/notes`. Symbolic links are not resolved.

When several scopes apply and set the same label, the scope with the longest path wins. A label set only by a shorter scope still applies.

## Working directory

- Hooks use the `cwd` field of the payload when it is a non-empty string. Otherwise they use the working directory of the hook process.
- `akapen lint` uses the working directory of the process.

## Where the level is used

`RuleSet` keeps the scopes and gains one method that returns the rule set for a directory, with the levels replaced. The hook entry point and `lint` call it once after loading. Everything downstream reads `rule.level` as today, so:

- `pre-tool` and `post-edit` stop text that breaks a rule raised to `error`, and let through text that breaks a rule lowered to `warn`
- `stop` records what the scoped `error` rules detect
- `prompt` lists a raised rule with the required rules, and a lowered rule with the advice
- `akapen lint` prints and counts the scoped level, and its exit status follows

`akapen stats`, the weekly scan, the review page, `akapen render` and `akapen check` examples use the rule set as loaded.

## README

Add a short section after the description of rule levels. It shows one `[[scope]]` entry with a generic path, says that the working directory decides, that the longest path wins, and that statistics and the rendered document keep the level written on the rule.

## Acceptance cases

| Case | Expected result |
|---|---|
| `pre-tool` with `cwd` below a scope that raises a `warn` rule to `error`, text breaks only that rule | Denied |
| The same payload with `cwd` outside every scope | Allowed |
| `cwd` equal to the scope path | Denied |
| `cwd` is a sibling directory whose name starts with the scope directory name | Allowed |
| A scope lowers an `error` rule to `warn`, `cwd` below it, text breaks only that rule | Allowed |
| Two scopes apply and set the same label | The longer path decides |
| Two scopes apply and only the shorter sets a label | The shorter scope's level applies |
| Scope path written with `~` | Applies below the home directory |
| Payload without `cwd` | The working directory of the hook process decides |
| `post-edit` with `cwd` below a raising scope | Blocked |
| `stop` then `prompt` with `cwd` below a raising scope | The next prompt reports the word used |
| `prompt` with `cwd` below a raising scope | The rule is listed with the required rules, not with the advice |
| `prompt` with `cwd` outside | The rule is listed with the advice |
| `akapen lint` run below a raising scope | Reports the hit as `error`, exit status 1 |
| `akapen lint` run outside | Reports the hit as `warn`, exit status 0 |
| `akapen check` with a scope that names an unknown label | Error line that names the label, exit status 1 |
| `akapen check` with a level other than `error` and `warn` | Error line, exit status 1 |
| `akapen check` with a relative path | Error line, exit status 1 |
| `akapen check` with two entries for one path | Error line, exit status 1 |
| `akapen check` with an empty `levels` | Error line, exit status 1 |
| `akapen stats` run below a raising scope | Lists the rule with the level written on the rule |

## Plan

1. Parse `[[scope]]` and return the rule set for a directory.
2. Use the scoped rule set in the hooks and in `lint`.
3. Document the table in the README.

Step 1 carries the tests for loading and `akapen check`. Step 2 carries the tests through the hooks and the CLI.

## Left to the builder

- Names of the new type, method and helpers.
- The wording of error messages, as long as each names the entry and the problem.
