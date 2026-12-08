# Scope of the measured checks

## Intent

The `sentence-length` check stops text that is not Japanese prose. Two cases appeared on the first day of use.

- A `gh pr edit` command with a Japanese title and a body file was denied, because the whole command line was measured as one sentence.
- A long English line with one Japanese word in it was reported, because any Japanese character makes a sentence measurable.

Both are false reports. They interrupt ordinary work, such as opening a pull request with a Japanese title.

## Goals

- In a publication command, run the measured checks on the body only.
- Measure a sentence only when a real share of it is Japanese.
- Keep every word rule and pattern rule working on the whole command text.

## Non-goals

- Deciding whether a command that merely mentions `gh pr edit` inside a script is a publication. The match stays as it is.
- Reading a body that comes from a file or a shell variable.
- Changing the thresholds of the shipped rules.

## Approaches

For publication commands, two ways were considered. The first skips the lines that belong to the command and measures the rest. It needs a shell parser to know which lines those are. The second measures only a body that can be taken from the command text. **Chosen**, because a body is easy to find and everything else in a command is not prose.

For the language test, a ratio was chosen over a list of excluded patterns. The weekly scan already uses a ratio of one fifth to decide whether a reply is Japanese, and the same value is used here.

## Publication commands

This applies to a Bash command that matches the existing publication pattern (`gh pr` or `gh issue` with `create`, `edit` or `comment`).

The body of the command is the first of these that exists.

1. The literal value of `--body` or `-b`, as today.
2. The text of the first here-document whose `<<` operator comes after the matched publication command.

A here-document starts with `<<` or `<<-` and a delimiter word, quoted or not. Its text is the lines after that line, up to the line that holds only the delimiter. With `<<-`, leading tabs of the closing line are allowed.

Rules with a `check` read the body only. When the command has no such body, no `check` rule runs. Line numbers in their reports count from the first line of the body, as they do today for a literal body.

Word rules and pattern rules read the whole command text, as today. A banned word in a title is still denied.

## Japanese share of a sentence

A sentence is measured only when Japanese characters are at least one fifth of its visible characters. Visible characters are the characters of the masked sentence that are neither masked nor white space. Code spans, URLs and HTML tags are masked, so they do not lower the share. The length of a measured sentence is counted as before.

## Documentation

The README says that `sentence-length` counts sentences that contain Japanese. Change it to say that Japanese must make up at least one fifth of the sentence.

## Acceptance cases

| Case | Expected result |
|---|---|
| `gh pr edit` with `--body-file`, one command line over 100 characters with a Japanese title, `error` sentence rule | No output |
| `gh pr create --body "$(cat <<'EOF' ...)"` whose here-document has a sentence of 100 characters | Denied; the reason shows `100 字` |
| The same form with a short here-document and a command line over 100 characters | No output |
| `gh pr create --body-file - <<'EOF'` whose here-document has a three-sentence list item, `error` list rule | Denied; the reason shows `3 文` |
| `gh pr edit` with `--body-file` and a banned word in the title | Denied for the word |
| A script whose own here-document mentions `gh pr edit` and has long Japanese lines | No report from a `check` rule |
| A literal `--body` value | Unchanged; the existing tests keep passing |
| An English sentence of 120 characters with one Japanese word | Not measured |
| A sentence whose Japanese share is exactly one fifth | Measured |
| A sentence whose Japanese share is just under one fifth | Not measured |
| A Japanese sentence of 100 characters that contains code spans and a bare URL | Measured; masked text does not lower the share |

## Plan

1. Limit `check` rules to the body in `hook.py`, with tests in `tests/test_rule_level_hooks.py`.
2. Add the share test in `sentences.py`, with tests in `tests/test_sentences.py`, and update the README sentence.

## Left to the builder

- Helper names and where the here-document reader lives.
- The exact wording of the README sentence.
