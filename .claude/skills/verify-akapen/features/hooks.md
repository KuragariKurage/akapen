# Agent hooks

`akapen hook <mode>` is what Claude Code and Codex run on each prompt, edit, tool call and stop. It reads the agent's JSON payload on stdin and writes the agent's hook JSON on stdout. Agents see a reminder before each prompt and get blocked or denied when Japanese text uses a required-level rule. A word used in a final reply comes back as a reminder on the next prompt of the same session.

## Sub-features

- `hook-prompt` adds the required words, usage rules and advisory rules as `additionalContext` for UserPromptSubmit.
- `hook-post-edit` blocks a document write that hits a required rule, with a reason that names the line and the suggestion.
- `hook-post-edit-skip` stays silent for a non-document file such as `main.py`.
- `hook-pre-tool` denies a publish command (`gh pr|issue create|edit|comment`) whose body hits a rule, and allows a clean one.
- `hook-stop-memory` records a hit in the final reply, and the next prompt of the same `session_id` lists it once.
- `hook-doc` names the rule document in the reminder and reason when `--doc <path>` is given.

## How to get to it (user POV)

- A coding agent runs the hook commands that `akapen install` registered: `akapen hook prompt|pre-tool|post-edit|stop --doc <rule document>`.
- A user checks the reminder from a terminal with `echo '{}' | akapen hook prompt`, as the README's install check says.

## Driving it with verify-akapen

Preconditions:

- A fresh run `<id>` from `$S/scripts/new-run.sh hooks`, with `doctor.sh <id>` clean.
- The fixtures `hook-*.json` exist in `$S/fixtures/` and share `session_id: verify-session`.

1. Prompt reminder. Run `$S/scripts/ak <id> hook prompt < $S/fixtures/hook-prompt.json`. Exit `0`. Stdout is one JSON object with `hookSpecificOutput.hookEventName == "UserPromptSubmit"`. Its `additionalContext` starts with `日本語で書くときは次の語を使わない: ` and shows Japanese as is, with no `\u` escapes.
2. Document write with a hit. Run `$S/scripts/ak <id> hook post-edit < $S/fixtures/hook-post-edit-hit.json`. Exit `0`. Stdout is `{"decision": "block", "reason": ...}`. The reason has a `- 「<word>」 L1: <line> → <suggestion>` line for the fixture's word.
3. Non-document write. Run `$S/scripts/ak <id> hook post-edit < $S/fixtures/hook-post-edit-code.json`. Exit `0` and empty stdout. The text is the same as in step 2, so only the file type differs.
4. Publish command. Run `$S/scripts/ak <id> hook pre-tool < $S/fixtures/hook-pre-tool-gh-hit.json`. Stdout has `hookSpecificOutput.permissionDecision == "deny"` and a `permissionDecisionReason` naming the word. Then run it with `hook-pre-tool-gh-clean.json`. Stdout is empty.
5. Stop then prompt. Run `$S/scripts/ak <id> hook stop < $S/fixtures/hook-stop-hit.json`. Exit `0` and empty stdout, and `ls <run>/sessions` shows `verify-session.json`. Run step 1 again. The last line of `additionalContext` starts with `前回の返答で次の語を使った。` and lists the word with its suggestion. `<run>/sessions/` is now empty, because a consumed record is deleted. Run step 1 a third time. That line is gone.
6. Rule document name. Run `$S/scripts/ak <id> hook prompt --doc /tmp/rules.md < $S/fixtures/hook-prompt.json`. The first line of `additionalContext` contains `（言い換えは /tmp/rules.md の表）`.
7. Proof. Keep the step directories for steps 1 to 6, and save `ls <run>/sessions` output before and after the second prompt into `evidence/<id>/`. After `cleanup.sh <id>`, `final/calls/` is empty: no Claude CLI, keychain or browser was called.

## Gotchas

- Hooks never fail. A broken rules file, invalid stdin or an unknown mode all give exit `0` and empty stdout. Run `doctor.sh <id>` before you read a silent result as correct.
- The levels depend on `.akapen/rules.toml` in the payload `cwd` or any parent of it. Driving from inside the akapen repo picks up its project file and turns some `warn` rules into `error`. `ak` runs in `<run>/work` to avoid that.
- The pre-tool hook checks publish commands and their heredoc or `--body` text. A plain `echo` of the same text is allowed by design.
- The session memory is keyed by `session_id`. Payloads without it never record or report previous hits.
- The installed `akapen` on PATH also runs as a hook in your own agent session. Writing a banned word into a Markdown or shell command while building fixtures gets blocked by it. Generate such text with escapes (`"\u5165..."`) or keep it in non-document files.
