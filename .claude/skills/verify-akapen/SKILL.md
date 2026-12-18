---
name: verify-akapen
description: Drive the akapen CLI from this checkout in an isolated HOME and record evidence. Use it to prove a change to akapen works the way a user or a coding agent sees it, including hooks (prompt, post-edit, pre-tool, stop), lint, init/check/render, install, and the local review page with decisions and mark-applied. Use it before claiming an akapen change is done, or when a test passes but you need to see the real command output.
---

# Verify akapen

akapen is a Python CLI (`src/akapen/cli.py`). Coding agents call it as a hook that reads JSON on stdin and writes JSON on stdout. People call `lint`, `install` and the rest directly. `akapen review` is the only long-running process. It serves a page on `127.0.0.1` with a random port and a secret route.

Drive the code in this checkout through `.venv/bin/python -m akapen`. Never use the `akapen` on PATH, which is the released CLI installed by mise and says nothing about your change. The helpers in `scripts/` do this for you.

Every run gets its own directory under `~/.cache/verify-akapen/runs/<id>/` with its own `HOME`, `AKAPEN_*` paths and stubbed external commands. Several runs can exist side by side, and they never touch the user's real `~/.config/akapen`, `~/.claude`, `~/.codex`, keychain or launchd.

All paths below are relative to this skill directory. `S=<repo>/.claude/skills/verify-akapen` keeps commands short.

## Launch

1. Install dependencies once per checkout or worktree, from the repo root: `uv sync`. In a worktree that already has `.venv`, skip it.
2. Create a run. The last stdout line is the run id. Every other helper takes it.

   ```sh
   $S/scripts/new-run.sh hooks          # label: [A-Za-z0-9_-]+
   # run dir:      ~/.cache/verify-akapen/runs/20261218-132607-hooks-41665
   # evidence dir: ~/.cache/verify-akapen/evidence/20261218-132607-hooks-41665
   # 20261218-132607-hooks-41665
   ```

   The run is ready when the id is printed: `new-run.sh` has already run `akapen init`, so `$HOME/.config/akapen/rules.toml` exists from the packaged template. That is the state a new user has after the README install steps.

There is no server to keep alive for the CLI. Each `ak` call is its own process.

For the review page only, start the server after seeding candidates (see `features/review.md`):

```sh
$S/scripts/seed-candidates.sh <id>
$S/scripts/review-start.sh <id> [idle-seconds, default 300]   # prints the URL when ready
```

The server is ready when `review-start.sh` prints `http://127.0.0.1:<port>/<route>/`. It stops by itself after `POST done`, or after the idle timeout with no requests.

Binding a port fails inside the Claude Code sandbox with `Operation not permitted`. Run `review-start.sh`, `review-call.sh` and any `ak` call made while the server is up with the sandbox disabled. Hooks, lint, check, render and install work inside the sandbox.

## Doctor

Run this first, and again whenever output looks wrong:

```sh
$S/scripts/doctor.sh [<id>]
```

It is read-only. Without an id, it checks the checkout:

| Check | Why it matters |
|---|---|
| venv imports `akapen` from this checkout's `src/` | otherwise you drive some other build |
| `akapen --help` exits 0 | the package imports and parses arguments |
| no `.akapen/rules.toml` above the run base | such a file would change rule levels in every run |
| `127.0.0.1` can be bound | the review page needs it |

With an id, it also checks the run:

| Check | Why it matters |
|---|---|
| `HOME` and every `AKAPEN_*` path are inside the run | the user's real files stay untouched |
| the run's rules file passes `akapen check` | hooks read this file and print nothing when it is broken |
| a recorded review pid is still `akapen review` | the server is up before you send requests |

`FAIL` lines exit 1; fix them before driving. `WARN` lines are informational. Two are expected: an installed `akapen` on PATH, and "cannot bind 127.0.0.1" inside the sandbox.

## Drive

`ak` runs this checkout's akapen inside a run. It forwards piped stdin and runs in `<run>/work` (override with `AK_CWD=<dir>`). It records the step and passes the exit code through.

```sh
$S/scripts/ak <id> hook post-edit < $S/fixtures/hook-post-edit-hit.json
$S/scripts/ak <id> lint $S/fixtures/draft.input
$S/scripts/ak <id> install --agent claude --dry-run
```

`review-call.sh` sends the same requests the review page's buttons send, with the right `Content-Type` and `Origin` headers:

```sh
$S/scripts/review-call.sh <id> GET candidates
$S/scripts/review-call.sh <id> POST decide '{"id":"c1","decision":"ban"}'   # ban | warn | keep | null
$S/scripts/review-call.sh <id> POST done '{}'
```

Fixtures in `fixtures/` hold the agent-side inputs. One banned word (the 「入り口」 entry of the template) appears in every `*-hit` fixture and in `draft.input`; the clean variants use its suggested rewrite.

| Fixture | Shape |
|---|---|
| `hook-prompt.json` | UserPromptSubmit payload with `session_id: verify-session` |
| `hook-post-edit-hit.json` | Claude Code `Write` of `notes.md` containing the word |
| `hook-post-edit-code.json` | same text written to `main.py`, which is not a document |
| `hook-pre-tool-gh-hit.json` / `-clean.json` | `Bash` running a GitHub PR create command with the word / its rewrite in the body |
| `hook-stop-hit.json` | Stop payload whose `last_assistant_message` uses the word |
| `draft.input` | a Markdown draft with one clean line and one hit line |
| `candidates.json` | three open candidates `c1`, `c2`, `c3`, copied in by `seed-candidates.sh` |

The rule levels a hook applies depend on the payload's `cwd`, or on the process cwd when `cwd` is absent. akapen walks up from there to the first `.akapen/rules.toml`. The fixtures have no `cwd`, and `ak` runs in `<run>/work`, so the global levels apply. To test project levels, write `<run>/work/.akapen/rules.toml`, or set `AK_CWD` to a directory that has one.

The feature map in `features/` lists each user-facing feature and the journey that proves it. Start there.

## Evidence

Each run keeps its evidence in `~/.cache/verify-akapen/evidence/<id>/`:

- `meta.txt` holds the repo path, HEAD and the count of uncommitted files at run creation. It ties the proof to a revision.
- `steps/NNN-<command>/` holds one directory per `ak` or `review-call.sh` call: `command` (argv and cwd), `stdin`, `stdout`, `stderr`, `exit`; for HTTP, `request`, `response`, `status` and the server's stdout so far.
- `candidates.seeded.json` and `review.url` are written when the review page is used.
- `final/` is a copy of the run's `state`, `home`, `config`, `sessions` and stub `calls` logs, taken by `cleanup.sh` just before it deletes the run.

A proof meets these standards:

- Drive the path a user or agent takes: the CLI subcommand, hook stdin JSON, or the page's HTTP requests. Do not import akapen functions or edit report JSON by hand to fake a state that a command should have produced.
- Record the action and the resulting state. For hooks, the stdout JSON is the result. For `install`, `decide` and `mark-applied`, also read the files they changed (`final/home/.claude/settings.json`, the `candidates.json` under `final/state/reports/`).
- A silent hook is a valid result only when the journey expects silence. Hooks exit 0 with empty stdout on any error, so empty output on a hit fixture is a failure, not a pass.
- Check that the stubs saw what you expect. `final/calls/claude.log` must be absent unless a journey calls `run`. `final/calls/open.log` must be absent, because every review start passes `--no-open`.
- `install --dry-run` is meant to write nothing. Prove it by listing `$HOME` in the run before and after (`find <run>/home -type f`), not by trusting the flag.

## Cleanup

```sh
$S/scripts/cleanup.sh <id>
```

It kills the review server only if the pid recorded in `<run>/review.pid` is still an `akapen review` process. It never kills by name. It copies the run's files into `evidence/<id>/final/`, then deletes `runs/<id>/`. Evidence is never deleted by cleanup. After a failed attempt, run cleanup for that id too, so no server or run dir is left behind.

Run it with the sandbox disabled when a review server was started outside the sandbox; the sandboxed shell cannot see or signal that process.

To list leftover runs: `ls ~/.cache/verify-akapen/runs/`. Evidence directories are kept until someone deletes them on purpose.

## Helpers

All helpers are executable POSIX sh scripts in `scripts/`. `common.sh` is sourced by the others and is not run directly.

| Helper | Use |
|---|---|
| `new-run.sh [label]` | create an isolated run, seed rules with `akapen init`, print the id |
| `doctor.sh [<id>]` | read-only health check of the checkout, and of a run if given |
| `ak <id> <args...>` | run this checkout's `akapen <args>` in the run and record a step |
| `seed-candidates.sh <id>` | copy `fixtures/candidates.json` into the run's reports and point `latest.json` at it |
| `review-start.sh <id> [idle]` | start `akapen review --no-open` in the background and print its URL |
| `review-call.sh <id> GET\|POST <route> [json]` | send one request to the run's review page and record it |
| `cleanup.sh <id>` | stop the run's server, snapshot files into evidence, delete the run |

Set `VERIFY_AKAPEN_BASE` to move runs and evidence somewhere other than `~/.cache/verify-akapen`. Do not put it inside a repo that has `.akapen/rules.toml`.

## Not covered by stubs

- `akapen run` and `eval-judge` call the Claude CLI. The run's `claude` is a stub that exits 97, so `run` fails by design. Driving the real judge costs money and needs the user's login; do it only when the user asks, by pointing `AKAPEN_CLAUDE_BIN` at the real CLI for that one call.
- `akapen schedule install` writes to `$HOME/Library/LaunchAgents` (inside the run) and calls the stub `launchctl`. It never registers a real job, so it proves the plist content, not that launchd accepts it.
