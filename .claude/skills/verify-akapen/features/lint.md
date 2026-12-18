# Draft lint

`akapen lint` checks files, or stdin when no path is given, against the rules. It prints one line per hit with the path, line number, level, matched text and advice, then a count line. It exits `1` on an `error` hit, or on a `warn` hit when `--fail-on warn` is given.

## Sub-features

- `lint-file` reports hits in a file with `path:line [level]`.
- `lint-stdin` reads stdin and reports its path as `-`.
- `lint-json` prints `{"reports": [...]}` with `path`, `line`, `level`, `label`, `matched`, `excerpt`, `advice`.
- `lint-exit` exits `1` on `error`, `0` on `warn` only, and `1` on `warn` with `--fail-on warn`.

## How to get to it (user POV)

- A user runs `akapen lint docs/memo.md` before sending a draft.
- An agent pipes a draft with `akapen lint < draft.md`, or reads `akapen lint --json` output.

## Driving it with verify-akapen

Preconditions:

- A fresh run `<id>` from `$S/scripts/new-run.sh lint`.
- `$S/fixtures/draft.input` has a clean line 1 and a line 2 with one required-level word.

1. Lint a file. Run `$S/scripts/ak <id> lint $S/fixtures/draft.input`. Exit `1`. Stdout has exactly one hit line, `.../draft.input:2 [error] 「<word>」: <line> → <suggestion>`, then `error 1 件、warn 0 件`.
2. Lint clean stdin. Run `printf 'API のエンドポイントを追加する。\n' | $S/scripts/ak <id> lint`. Exit `0` and `error 0 件、warn 0 件`.
3. JSON output. Run `$S/scripts/ak <id> lint --json $S/fixtures/draft.input`. Exit `1`. Stdout parses as JSON with one report whose `line` is `2` and `level` is `error`.
4. Warn only. Run `printf -- '- **原因**: 設定の誤り\n' | $S/scripts/ak <id> lint`. Stdout has `-:1 [warn]` for the bold-label usage rule. Exit `0`.
5. Warn as failure. Run the same input with `lint --fail-on warn`. Exit `1`, with the same stdout.
6. Proof. Keep the five step directories. Their `exit` files read `1 0 1 0 1`.

## Gotchas

- Lint has no document filter. Unlike the post-edit hook, it checks any path you pass, including `.py` files.
- The sample warn rule depends on the template. If a rule change moves `太字ラベルの箇条書き` to `error`, pick another `warn` rule's `hits` example from `<run>/config/rules.toml`.
- Rule levels come from `.akapen/rules.toml` above the cwd, as with hooks. Run lint from `<run>/work`, which `ak` does by default.
