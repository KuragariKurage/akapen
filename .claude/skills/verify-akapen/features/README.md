# akapen verification map

This directory is the maintained source for verifying what akapen users and coding agents see. Read this index, then use the matching feature file as the recipe. `S` is this skill's directory and `<id>` is a run id from `$S/scripts/new-run.sh`.

## Baseline preconditions

- `.venv` exists in the checkout (`uv sync` once), and `$S/scripts/doctor.sh` prints no `FAIL`.
- Every journey starts from a fresh run: `$S/scripts/new-run.sh <feature>`. Its rules file is the packaged template, written by `akapen init`.
- Run `$S/scripts/doctor.sh <id>` and require that HOME and every `AKAPEN_*` path are inside the run.
- Never drive the user's real config, the installed `akapen` on PATH, or a review server this run did not start.

## Driving conventions

- Run akapen only through `$S/scripts/ak <id> ...`, and the review page only through `$S/scripts/review-call.sh <id> ...`. Both record evidence.
- In zsh, do not store the `ak` command in a variable. Define `ak() { $S/scripts/ak <id> "$@"; }` instead, because zsh does not split `$A` into words.
- Feed hook payloads from `$S/fixtures/` on stdin. Edit a copy in `<run>/work` when a journey needs a variant.
- Leave the fixtures' `cwd` unset unless the journey is about project levels.
- Run the review page journeys with the sandbox disabled, because the server binds a local port.
- Finish every journey with `$S/scripts/cleanup.sh <id>`, also after a failure.

## Proof and skip reporting

- CLI proof is the step directory: `command`, `stdin`, `stdout`, `stderr`, `exit`.
- Mutation proof adds a second, read-only view of the changed file or a follow-up command, such as `decisions` after `decide`.
- Hooks exit 0 with empty stdout on any internal error. Empty output on a fixture that should hit is a failure.
- Report the feature ID and entry point with each result.
- Report an entry point you could not reach with the command you ran and the missing precondition. Do not count it as verified through another entry point.

## Feature entry contract

Each feature file starts with an H1 title and one paragraph describing the user-visible behavior. It then uses four H2 sections in this order: `Sub-features`, `How to get to it (user POV)`, `Driving it with verify-akapen`, `Gotchas`. The driving section starts with `Preconditions:` and lists numbered steps. Each step pairs a user action with an exact command and the observable result.

## Features

- [Agent hooks](./hooks.md) covers the prompt reminder, post-edit block, pre-tool deny and the stop-to-prompt memory of previous hits.
- [Draft lint](./lint.md) covers file and stdin input, JSON output and exit codes for `error` and `warn`.
- [Rule maintenance](./rules.md) covers `init`, `check`, `render --check` and project-level rule levels.
- [Install](./install.md) covers the dry run, writing hooks and rule documents for Claude Code and Codex, idempotence and refusal on a foreign document.
- [Candidate review](./review.md) covers the review page, decisions, `done`, `decisions` and `mark-applied`.
