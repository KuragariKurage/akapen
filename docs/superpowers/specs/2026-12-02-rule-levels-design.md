# Required and advisory writing rules

## Intent

Authors can require a correction or recommend one when context determines whether a revision improves the text. For example, a bold label can repeat a sentence, while a deadline label helps the reader interpret a date. An agent may publish the original wording on its first attempt when every match is advisory.

## Approaches

Use two levels per rule. An `error` requires a correction. A `warn` recommends one and gives the agent discretion to retain the wording. This choice covers the two author decisions discussed. A third informational level would add a choice without a distinct action in this workflow. Requiring a second submission after a warning would add a mandatory review step to an optional correction.

## Rule configuration

Both `[[word]]` and `[[usage]]` accept an optional string field named `level`. Omission means `error`, including for existing files. Validate explicit values against `error` and `warn` when loading rules. Report an invalid value with the rule location through the existing configuration error path.

Use the existing `suggestion` field to explain when an advisory rule applies and when the original wording makes sense. Ship the bold-list-label rule as `warn` and explain the difference between a redundant label and a label identifying a value. Limit the initial reclassification to this example. Existing user-managed files can opt in by editing the individual rule.

## Writing and publishing

| Event | Required rule | Advisory rule |
|---|---|---|
| User prompt | Give the agent the required rules before it writes. | Give the agent the rule label and its suggestion before it writes, including for rules without a pattern. |
| Supported document edit | Request correction after an edit with a matching error. | Complete the edit on the first attempt. The author can keep the text without an explanation. |
| Supported publication | Deny the attempt if an error matches and identify the required corrections. | Allow the first attempt when all matches are warnings. |
| Chat response completion | Record matches for a one-time reminder on the next prompt. | The ordinary prompt guidance is sufficient. Only required matches need a previous-response reminder. |

Apply these decisions in the existing hook registrations for each agent. A warning-only edit or publication produces no hook output. The agent already received the advice at prompt time. When both levels match, report only the required corrections in the blocking response. Preserve the existing match exclusions and the current behavior of rules without a pattern, which provide writing guidance. Rule example checks must still exercise every configured pattern, including warning patterns.

Render the level and suggestion in the generated rule document. Adjust packaged instructions that currently describe every entry as a prohibition. Keep the existing generated-section markers so users can render into their managed documents. Limit updates to user-managed prose to the user's own edits.

## Weekly review

Offer three actions for each candidate, whether it concerns a word or a writing practice.

| Review action | Saved decision | Level returned by `akapen decisions` |
|---|---|---|
| 修正を必須にする | `ban` | `error` |
| 修正を勧める | `warn` | `warn` |
| 見送る | `keep` | Omitted from the result |

Reuse the existing `decision` field and add `warn` as one accepted value. Derive the level when exporting accepted candidates. This gives old reports containing `ban`, `keep`, or an undecided entry their existing meaning without rewriting them. Preserve candidate IDs and existing response fields. Undo returns either accepted choice to undecided until it has been applied.

Update the review page, counts, completion summary and CLI help to cover both accepted choices. The review skill reads the exported level, writes it to the selected rule, checks the examples and marks the candidate applied through the existing workflow. A warning suggestion should explain the judgment to make. Applied candidates stay read-only and are excluded from subsequent exports. The scanner treats configured rules at either level as already known and retains the existing handling of skipped candidates.

## Acceptance cases

- Load a legacy file, an explicit error, a warning for each rule kind and a patternless warning. Reject an explicit unsupported level.
- Deliver the bold-label advice before drafting. Allow a deadline label on the first edit and on the first supported publication, with no acknowledgement. A mixed submission is denied until the error is corrected, even when the warning remains.
- On chat completion, report the required match once on the next prompt. The advisory guidance includes the reason an author may keep the wording.
- Check examples for both levels and generate consistent guidance through both agent installers and `render --check`.
- In weekly review, select each action, undo or change a selection, reload and inspect counts. Export an old ban and a new warning, apply the rules, and verify that subsequent exports omit applied candidates and skipped entries.

The implementation plan may choose internal types, helper functions and page layout. Changes to rule enforcement, default classifications and review decisions are specified above.
