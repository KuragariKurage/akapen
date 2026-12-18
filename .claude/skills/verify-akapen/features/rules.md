# Rule maintenance

Users keep their rules in `~/.config/akapen/rules.toml`. `akapen init` copies the template there. `akapen check` runs each rule's `hits` and `misses` examples. `akapen render` rewrites the word tables inside a rule document's generated section, and `--check` fails when that section is out of date. A project can raise or lower rule levels with `.akapen/rules.toml`.

## Sub-features

- `rules-init` creates the rules file from the template and refuses to overwrite without `--force`.
- `rules-check` prints how many entries and examples matched expectations, and fails on a broken example.
- `rules-render` rewrites the generated tables of an existing rule document.
- `rules-render-check` exits `1` when the generated tables differ from the rules.
- `rules-project-levels` applies `[levels]` from the nearest `.akapen/rules.toml` above the cwd.

## How to get to it (user POV)

- A new user runs `akapen init`, then `akapen check` after editing rules.
- A user who manages the rule document by hand runs `akapen render --output <doc>`. CI runs `akapen render --output <doc> --check`.
- A project owner commits `.akapen/rules.toml` with a `[levels]` table.

## Driving it with verify-akapen

Preconditions:

- A fresh run `<id>` from `$S/scripts/new-run.sh rules`. It already ran `init` once; see `evidence/<id>/init.out`.
- `<repo>/src/akapen/data/templates/ja-banned-words.md` exists. It is the template of the rule document.

1. Init refuses overwrite. Run `$S/scripts/ak <id> init`. It exits non-zero and leaves `<run>/config/rules.toml` unchanged. Run `$S/scripts/ak <id> init --force`. Exit `0`.
2. Check. Run `$S/scripts/ak <id> check`. Exit `0`. Stdout reads `akapen check: <path> の N 件、例文 M 件はすべて期待どおりです`.
3. Render. Copy the rule document template to `<run>/work/doc.md`. Run `$S/scripts/ak <id> render --output <run>/work/doc.md`, then the same with `--check`. Both exit `0`.
4. Stale document. Delete one `| error` row from `<run>/work/doc.md`. Run `render --output <run>/work/doc.md --check`. Exit `1` with `akapen render: <path> is out of date`. Run `render` without `--check`. The row comes back and `--check` exits `0` again.
5. Project levels. Write `<run>/work/.akapen/rules.toml` with `[levels]` and `"60 字以上の文" = "error"`. Run `hook prompt < $S/fixtures/hook-prompt.json`. The second line of `additionalContext` (`次の書き方をしない: ...`) now includes `60 字以上の文`. Remove the file and run it again. The label moves back to the advisory list.
6. Proof. Keep the step directories, and `final/config/rules.toml` after cleanup.

## Gotchas

- `render` does not create a document. On a file without `<!-- generated:words -->` markers, it exits `2` with `expected exactly one <!-- generated:words --> ... section`. Start from the template.
- `render --check` ignores text outside the generated section. Appending a line at the end is not a stale document.
- Text outside the markers is the user's. `render` keeps it, and a proof should show it survives.
- `.akapen/rules.toml` is looked up in every parent directory. A run base inside a repo that has one changes every result. `doctor.sh` checks for this.
