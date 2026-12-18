# Install

`akapen install --agent claude|codex` writes the rule document and registers the hooks for one agent. For Claude Code, the targets are `~/.claude/rules/ja-banned-words.md` and `~/.claude/settings.json`. For Codex, they are `~/.codex/AGENTS.md` and `~/.codex/hooks.json`. `--dry-run` prints a unified diff and writes nothing. Running it twice changes nothing. A changed file keeps its previous content as `.bak`.

## Sub-features

- `install-dry-run` prints the diff for both files and leaves HOME unchanged.
- `install-claude` writes the managed block of the rule document and five hooks: SessionStart `akapen notice`, plus prompt, pre-tool, post-edit and stop with `--doc`.
- `install-idempotent` prints `変更なし` for both files on a second run and writes no `.bak`.
- `install-codex` writes `AGENTS.md` and `hooks.json`, and warns when `config.toml` lacks `[features] hooks = true`.
- `install-refuse-foreign` exits `1` and changes nothing when the target document has content but no managed block.

## How to get to it (user POV)

- A user follows the README install steps: `akapen install --agent claude`, or `--agent codex`.
- A user checks first with `--dry-run`, or points at other files with `--settings` and `--doc`.

## Driving it with verify-akapen

Preconditions:

- A fresh run `<id>` from `$S/scripts/new-run.sh install`. `<run>/home` has no `.claude` or `.codex` directory.

1. Dry run. Run `find <run>/home -type f | sort > <run>/before`, then `$S/scripts/ak <id> install --agent claude --dry-run`, then `find <run>/home -type f | sort > <run>/after` and `diff <run>/before <run>/after`. Stdout starts with `--- <run>/home/.claude/rules/ja-banned-words.md (現在)`, and `diff` prints nothing.
2. Install for Claude Code. Run `$S/scripts/ak <id> install --agent claude`. Stdout has `更新しました: ` for both target files. `<run>/home/.claude/settings.json` has `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse` and `Stop` hooks. Each `akapen hook` command ends with `--doc <run>/home/.claude/rules/ja-banned-words.md`. The document starts with `<!-- akapen:begin -->`.
3. Second install. Run the same command again. Stdout has `変更なし: ` for both files, and `find <run>/home -name '*.bak'` prints nothing.
4. Codex. Run `$S/scripts/ak <id> install --agent codex`. Stdout has `更新しました: ` for `.codex/AGENTS.md` and `.codex/hooks.json`, and stderr warns that `config.toml` has no `[features] hooks = true`. Exit `0`.
5. Foreign document. Write `my own rules` to `<run>/work/x.md`. Run `$S/scripts/ak <id> install --agent claude --doc <run>/work/x.md --settings <run>/work/s.json --dry-run`. Exit `1`, stderr says the document has no managed block and nothing changed, and `x.md` still reads `my own rules`.
6. Proof. After cleanup, `evidence/<id>/final/home/` holds the written settings and documents next to the step directories.

## Gotchas

- The registered hooks call `akapen` by name, so an agent session uses whichever `akapen` is on PATH, usually the released one. This journey proves what install writes. It does not prove that an agent runs this checkout's code; use the hook journeys for that.
- `install` reads `~/...` from `HOME`. Without the run's `HOME`, it would edit the user's real settings. Use `ak` or `--settings`/`--doc` with paths inside the run.
- `--dry-run` also exits `1` on a foreign document, so a dry run is not a safe way to detect conflicts in a script.
- The rule document comes from the template plus the run's rules. A rule change shows up as a diff on the next install.
