# Rule levels by project

## Intent

A rule has one level everywhere. Some writing deserves a stricter standard than the rest: text for a public repository or a personal blog, for example. Today the only way to hold that text to a stricter standard is to raise the level for every session, which also stops work where the rule is only advice.

This work lets a project carry a small file that changes the level of rules for sessions inside that project.

## Goals

- A rule can be `error` in one project and `warn` elsewhere, or the reverse.
- The setting lives in the project, so nothing central has to list projects.
- Hooks and `akapen lint` use the level that applies to the working directory.
- Without a project file, everything behaves exactly as before.

## Non-goals

- Rules of their own in a project file. The file changes levels only. Its format leaves room for `[[word]]` and `[[usage]]` later.
- Turning a rule off for a project.
- Choosing the level by the destination of a command, such as the repository named in `gh pr create --repo`.
- Project levels in statistics and in the rendered document.
- Merging the files of nested projects.

The weekly scan, `akapen stats`, the review page and `akapen render` keep the level written on the rule.

## Approaches

1. A file in the project, `.akapen/rules.toml`, that holds the levels for that project. Chosen: the setting sits next to the writing it governs, travels with the project, and needs no central list.
2. A `[[scope]]` table in the user's rules file that names a directory and its levels. Built first and withdrawn: every project has to be listed in one central file, which is tedious to maintain.
3. A `levels` key on each rule that lists directories. Rejected: the same directory is repeated on every rule.

## Project file

```toml
[levels]
"カタカナ語の語尾の長音" = "error"
"60 字以上の文" = "error"
```

The file is `.akapen/rules.toml`. `levels` maps a rule label to `error` or `warn`. It is the only key the file may hold, and it may be empty or absent.

## Which file applies

Start at the working directory and walk up through its parents. The first directory that holds `.akapen/rules.toml` is the project, and only that file applies. A file further up is not read.

## Working directory

- Hooks use the `cwd` field of the payload when it is a non-empty string. Otherwise they use the working directory of the hook process.
- `akapen lint` and `akapen check` use the working directory of the process.

## Problems in the project file

A project file may be committed to a repository that several people open, each with a different rules file. A hook must also never fail the agent. So the three readers treat problems differently.

| Problem | Hooks | `akapen lint` | `akapen check` |
|---|---|---|---|
| A label that the rules file does not have | Ignore that label, apply the rest | Ignore that label, apply the rest | Error that names the label and the file |
| Malformed file | Use the levels written on the rules | Error on stderr that names the file, exit status 2 | Error that names the file |

Malformed means any of these: the file cannot be read or is not valid TOML, it holds a top-level key other than `levels`, `levels` is not a table, or a level is neither `error` nor `warn`.

`akapen check` validates the project file for its working directory after the rules file, and names the project file in its success line. Without a project file its output is unchanged.

A project file holds no patterns, so opening someone else's project cannot run their regular expressions in a hook. It can lower rules to `warn` for sessions in that project. That is accepted.

## Where the level is used

Loading the rules is unchanged. The hook entry point and `lint` replace the levels once after loading, from the project file for the working directory. Everything downstream reads `rule.level` as today, so:

- `pre-tool` and `post-edit` stop text that breaks a rule raised to `error`, and let through text that breaks a rule lowered to `warn`
- `stop` records what the `error` rules of the project detect
- `prompt` lists a raised rule with the required rules, and a lowered rule with the advice
- `akapen lint` prints and counts the project level, and its exit status follows

The `[[scope]]` table of the withdrawn approach is removed. The user's rules file accepts the same keys as before this work.

## README

A short section after the description of rule levels. It shows the project file, says that the nearest `.akapen/rules.toml` above the working directory applies, and that statistics and the rendered document keep the level written on the rule.

## Acceptance cases

| Case | Expected result |
|---|---|
| `pre-tool`, `cwd` is a directory whose project file raises a `warn` rule to `error`, text breaks only that rule | Denied |
| `cwd` is a subdirectory of that project | Denied |
| `cwd` has no project file in it or above it | Allowed |
| A project file lowers an `error` rule to `warn` | Allowed |
| Nested projects | The nearest file decides, and levels from the outer file are not applied |
| Payload without `cwd` | The working directory of the hook process decides |
| `post-edit` in a project that raises the rule | Blocked |
| `stop` then `prompt` in that project | The next prompt reports the word used |
| `prompt` in that project | The rule is listed with the required rules, not with the advice |
| `prompt` outside | The rule is listed with the advice |
| Hook, project file names one unknown label and one known label | The known label applies, the hook does not fail |
| Hook, malformed project file | The levels written on the rules apply |
| `akapen lint` in a project that raises the rule | Reports the hit as `error`, exit status 1 |
| `akapen lint` outside | Reports the hit as `warn`, exit status 0 |
| `akapen lint`, malformed project file | Error on stderr that names the file, exit status 2 |
| `akapen check`, valid project file | Success line names the project file, exit status 0 |
| `akapen check`, project file with an unknown label | Error that names the label and the file, exit status 1 |
| `akapen check`, malformed project file | Error that names the file, exit status 1 |
| `akapen stats` in a project that raises the rule | Lists the rule with the level written on the rule |
| Rules file with a `[[scope]]` table | Rejected as an unknown top-level key |

## Plan

1. Remove `[[scope]]` and read levels from the project file.
2. Use the project levels in the hooks, `lint` and `check`.
3. Rewrite the README section.

## Left to the builder

- Names of functions and helpers.
- The wording of error messages, as long as each names the file and the problem.
