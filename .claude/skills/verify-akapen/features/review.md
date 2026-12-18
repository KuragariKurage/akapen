# Candidate review

After a weekly `akapen run`, the user opens `akapen review`. A page on `127.0.0.1` lists the candidates. For each candidate, the user picks required (`ban`), advisory (`warn`) or skip (`keep`), then presses done. Each choice is saved into `candidates.json` at once. The server prints a summary and exits on done. The agent then reads `akapen decisions`, adds the rules, and runs `akapen mark-applied <id>...`.

## Sub-features

- `review-serve` prints `http://127.0.0.1:<port>/<secret route>/` and serves the page, `candidates` and `stats`.
- `review-decide` saves `ban`, `warn`, `keep` or `null` with `decided_at`, and returns the updated candidate.
- `review-done` ends the server, which prints `必須 N / 推奨 N / 見送り N / 未選択 N`.
- `review-decisions` lists decided, not yet applied candidates with `level` `error` or `warn`.
- `review-mark-applied` marks candidates applied. Later decisions on them return `409`, and `decisions` drops them.
- `review-reject` returns `404` for an unknown route or candidate id.

## How to get to it (user POV)

- A user runs `akapen review`. It opens the browser unless `--no-open` is given.
- The page's buttons send `POST <route>decide` and `POST <route>done`, and it loads `GET <route>candidates` and `GET <route>stats`.
- The `akapen-review` skill runs `akapen decisions` and `akapen mark-applied` for the user.

## Driving it with verify-akapen

Preconditions:

- A fresh run `<id>` from `$S/scripts/new-run.sh review`.
- The sandbox is disabled for every step from 2 to 6, because the server binds a port.
- `$S/scripts/seed-candidates.sh <id>` has copied three open candidates `c1`, `c2`, `c3` and written `latest.json`.

1. Seed. Run `$S/scripts/seed-candidates.sh <id>`. It prints `<run>/state/reports/<today>/candidates.json`.
2. Open the page. Run `$S/scripts/review-start.sh <id> 120`. It prints the URL. Run `$S/scripts/review-call.sh <id> GET` and `... GET candidates`. Both return `HTTP 200`. The candidates response has `week: <today>` and three candidates with `decision: null`.
3. Decide. Run `$S/scripts/review-call.sh <id> POST decide '{"id":"c1","decision":"ban"}'` and the same with `c2` and `warn`. Both return `HTTP 200` and the candidate with `decision` and `decided_at` set. `<run>/state/reports/<today>/candidates.json` shows the same values.
4. Unknown targets. Run `... POST decide '{"id":"zz","decision":"keep"}'` and `... GET nope`. Both return `HTTP 404`.
5. Applied candidates. Run `$S/scripts/ak <id> mark-applied c1`. Exit `0`. Then run `... POST decide '{"id":"c1","decision":"keep"}'`. It returns `HTTP 409`. Run `$S/scripts/ak <id> decisions`. It lists only `c2`, with `level: warn`.
6. Done. Run `$S/scripts/review-call.sh <id> POST done '{}'`. It returns `HTTP 200 {}`. Within a second, the last line of `<run>/review.out` is `必須 1 / 推奨 1 / 見送り 0 / 未選択 1`, and `doctor.sh <id>` no longer shows the server as up.
7. Proof. After `cleanup.sh <id>`, `evidence/<id>/final/review.out` holds the summary and `final/state/reports/` holds the decided file. `final/calls/open.log` does not exist.

## Gotchas

- The server cannot bind a port inside the Claude Code sandbox and exits with `Operation not permitted`. `review-start.sh` prints that error. Rerun with the sandbox disabled.
- A sandboxed shell cannot see the unsandboxed server process. `doctor.sh` and `cleanup.sh` report it as not running there. Run them unsandboxed too.
- JSON responses from the page escape Japanese as `\uXXXX`. Parse them with a JSON tool before comparing words. The candidates file on disk keeps the words as is.
- `POST` requests need `Content-Type: application/json`. An `Origin` header, when present, must match the server. `review-call.sh` sends both. A hand-written curl without them gets `415` or `403`.
- `stats` returns empty lists in a fresh run, because the run has no conversation logs. That is expected, not a failure.
- The server stops after the idle timeout (default 300 seconds in `review-start.sh`) with no requests. A long pause between steps ends the journey. Start it again with `review-start.sh`; the decisions saved so far remain.
