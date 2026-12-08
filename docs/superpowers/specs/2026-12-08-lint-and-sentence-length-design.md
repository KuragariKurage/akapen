# Lint command and sentence length rules

## Intent

akapen checks the user's own writing rules while an agent writes. The user wants those rules to grow into a personal standard for clear technical prose, in the direction of 木下是雄『理科系の作文技術』: short sentences, plain assertions, conclusion first. Today that standard is only partly expressible. Nothing measures sentence length, nothing lets a person or a skill check a draft on demand, and the packaged rule document says nothing about how to build a sentence or a paragraph.

This work adds the missing pieces that belong in this repository: a command that checks any text against the rules, a measured check for sentence length, a few shipped rules and principles, and a blocking message that tells the agent how to rewrite. It is the second of three projects agreed with the user. The measurement report in `akapen review` and a thin skill for revising existing documents are separate projects and come later.

## Evidence

A comparison with the yomiyasu skill (version 3.4.1) showed where akapen's value lies. yomiyasu rewrites a finished document and spends most of its code on detecting meaning changes caused by that rewrite. akapen tells the agent the rules before it writes, so most text needs no rewrite. Rules that can be counted fit this model best, because a hook can enforce them at writing time.

Thirty days of this user's Japanese assistant replies (6,595 messages) give the current distribution of sentence length. A sentence here ends at a sentence mark or a line break. Headings, table rows, quoted lines and code blocks are left out.

| Measure | Paragraph text | List items |
|---|---|---|
| Sentences measured | 31,715 | 25,009 |
| Median length | 33 characters | 38 characters |
| 90th percentile | 65 characters | 71 characters |
| 95th percentile | 77 characters | 83 characters |
| 60 characters or more | 13.8% | 19.1% |
| 80 characters or more | 4.3% | 6.1% |
| 100 characters or more | 1.4% | 2.1% |

Published guidance supports a limit in this range. The Agency for Cultural Affairs guide for official documents suggests checking readability once a sentence reaches 50 to 60 characters. 『理科系の作文技術』 asks for short sentences and for assertions without needless hedging, and gives no fixed number.

Two gaps in the current implementation were confirmed by reading the code.

- Hooks collect reports from `error` rules only. A `warn` rule is listed at prompt time and is never detected in text.
- No command checks an arbitrary file or draft. Checking a chat draft during this design required calling `matching.find_hits` from Python.

## Goals

- Check any file or piped text against the rules with one command, showing both levels.
- Measure sentence length as a built-in check with a threshold, verified by `hits` and `misses`.
- Ship default rules for sentence length and for needless hedging.
- Put sentence and paragraph principles in the packaged rule document, so an agent has them before writing.
- Tell the agent, in the blocking message, to rewrite the sentence and to keep numbers, negation and conditions.

## Non-goals

- Persisting hook reports and showing per-rule trends in `akapen review`. That is the next project.
- A skill that revises existing documents.
- Rules scoped by destination, rules shared per repository, or matches that depend on other words in the sentence.
- Counting or density checks for patterns, and changes to the judge prompt.
- Detecting `warn` rules in hooks. Hooks keep reading `error` rules only.
- Sentences that a writer hard-wraps across lines, and text inside table cells.
- Editing rule files or rule documents that a user manages outside this repository.

## Anti-goals

- Advice that leads an agent to cut a sentence into fragments that end in a noun or in `ため。`.
- Reports for commands, English lines, code blocks, code spans or quoted lines.
- A lint result that differs from what a hook would report for the same text and level.
- A hook that becomes noticeably slower.

## Constraints

- `matching.find_hits` applies each pattern only between masked spans, so a regular expression cannot measure a sentence that contains a code span.
- The post-edit hook receives only the new text of an edit, which may start or end in the middle of a sentence.
- A hook failure must never block the agent. This existing behaviour stays.
- A user's existing rules file is not changed by an upgrade. Shipped rules reach only new files made by `akapen init`.
- An installed CLI rejects a rules file that names a `check` it does not know, and the hooks then end without output.

## Approaches

Three ways to measure sentence length were considered.

1. A `[[usage]]` rule with a regular expression such as sixty or more characters before a sentence mark. It needs no code, but it stops at every code span and URL, so it misses long sentences in technical text.
2. A new built-in check named `sentence-length`, measured on the text a reader sees, configured like the two list checks. **Chosen.**
3. A language model judging readability. It could judge more than length, but it is slow and varies between runs.

Two ways to let other tools use the rules were considered.

1. Teach each revising skill the rules, or export the rules to another tool's word list format. The rules would then live in two places and drift.
2. A `lint` command that runs the same matcher the hooks use. **Chosen.** Any skill, script or person can call it.

The user handed the choice of method to the designer and accepted these choices.

## The `lint` command

```text
akapen lint [--rules PATH] [--json] [--fail-on {error,warn}] [PATH ...]
```

`lint` reads each `PATH` as UTF-8 text. With no `PATH`, or with `-`, it reads standard input. It applies every rule that has a `pattern` or a `check`, at both levels, through the same matcher as the hooks. It does not filter by file suffix or file name, because the caller chose the files.

Text output has one line per report, ordered by file and line, then one summary line. Standard input is shown as `-`.

```text
docs/memo.md:12 [error] 「入口」: API の入口を追加する。 → エンドポイント、エントリーポイント、最初に読むファイル
docs/memo.md:30 [warn] 「72 字」: 候補日を選んで会場を予約したうえで参加者に連絡するが、返事が → 読み返さずに意味が取れるかを確認し、取れなければ 2 文に分ける
error 1 件、warn 1 件
```

The advice after the arrow is chosen as in the hooks: `reason_suggestion` when the rule's `reason_pattern` matches, otherwise `suggestion`. With no reports, only the summary line is printed, with both counts at zero.

`--json` prints one object instead.

```json
{
  "reports": [
    {
      "path": "docs/memo.md",
      "line": 12,
      "level": "error",
      "label": "入口、入り口",
      "matched": "入口",
      "excerpt": "API の入口を追加する。",
      "advice": "エンドポイント、エントリーポイント、最初に読むファイル"
    }
  ],
  "counts": {"error": 1, "warn": 0}
}
```

| Exit code | Meaning |
|---|---|
| 0 | No report at or above the `--fail-on` level. The default level is `error` |
| 1 | At least one report at or above that level |
| 2 | The rules cannot be loaded, or an input cannot be read or decoded. The reason goes to standard error |

Unlike a hook, `lint` reports its own failures. `--rules` selects a rules file as it does for `check`.

## The `sentence-length` check

A `[[usage]]` rule may set `check = "sentence-length"` with a `threshold` in characters. The rule reports each sentence whose length is equal to or above the threshold. `min_length` stays valid only with `list-length-ratio`. `reason_pattern` and `reason_suggestion` work as for the list checks and are tested against the reported sentence.

The check reads paragraph lines and list item lines from the same masked text the matcher already uses.

| Text | Treatment |
|---|---|
| Heading lines and table rows | Not read |
| Quoted lines, fenced code blocks, HTML tags | Not read, as today |
| A list marker and a task checkbox | Not part of the sentence |
| A sentence with no Japanese character | Not measured |

A sentence ends at a run of sentence marks (`。`, `？`, `！`, `?`, `!`) or at the end of the line. Marks inside `（）`, `()`, `「」` or `『』` on the same line do not end it, and marks inside a code span do not end it. A line break always ends a sentence. Agents do not hard-wrap Japanese text, and a hook often sees only part of a paragraph.

Length is counted on the text a reader sees, with the same measure as list item length. Code span text counts. A Markdown link counts as its label only. A bare URL and an HTML tag do not count. Leading and trailing white space and the closing sentence marks do not count.

A report is placed at the line of the sentence. The matched text names the length, for example `72 字`. The excerpt is the start of the sentence.

When several `sentence-length` rules match the same sentence, only the rule with the highest threshold reports it. A sentence of 120 characters is then reported once by a rule at 100, and not again by a rule at 60.

A fragment of a document can only shorten a sentence, so a partial edit can hide a report but cannot create a false one. The check is active wherever the list checks are active: hooks at level `error`, `akapen check`, and `lint`. For a `gh pr` or `gh issue` command with a literal body, it reads that body only, as the list checks do.

## Shipped rules

Add these three entries to the packaged `rules.toml` template.

```toml
[[usage]]
label = "100 字以上の文"
check = "sentence-length"
threshold = 100
suggestion = "1 文に 1 つのことを書く。主張、理由、条件が 1 文に入っているときは、文を分けて接続詞でつなぐ"
reason_pattern = "が、|けれど、|ものの、"
reason_suggestion = "「が、」の前後で 2 文に分ける。逆接なら後ろの文を「しかし、」で始める"

[[usage]]
label = "60 字以上の文"
level = "warn"
check = "sentence-length"
threshold = 60
suggestion = "読み返さずに意味が取れるかを確認し、取れなければ 2 文に分ける"

[[usage]]
label = "根拠のないぼかし"
level = "warn"
pattern = "と思われ(?:る|ます)|と考えられ(?:る|ます)|であろう|と言えるだろう|と言えよう"
suggestion = "事実なら言い切る。不確かなら、何が未確認かを書く"
```

Each entry also carries `hits` and `misses`. The examples must not contain names of work repositories, products or ticket numbers. A `hits` sentence for the rule at 60 must be 60 to 99 characters long, because `akapen check` runs the examples against the whole rule set and the rule at 100 takes longer sentences.

The thresholds follow the measurement above. A required limit at 100 characters matches 1.4% of current paragraph sentences, which is milder than the existing list rule that matched 15% of items when it was added. The advisory limit at 60 follows the official guidance and matches 13.8%.

## Rule document

Add a section to the packaged rule document template, after `## 書き方の原則`. Its text is fixed here.

```markdown
## 文章の組み立て

結論を先に書く。段落の先頭の文で、その段落で言いたいことを述べる。
1 つの段落では 1 つの話題を扱う。話題が変わるところで段落を分ける。
事実と意見を分けて書く。確認した事実は言い切り、推測には何が未確認かを添える。
1 文には 1 つのことを書く。主張、理由、条件が重なるときは、文を分けて接続詞でつなぐ。
修飾の句を述語の前に積み上げない。長い修飾は別の文にする。
精神論や期待で文を埋めず、観察した事実と、そこから言えることを書く。
```

Add one paragraph to `## 機械チェック`, after the list of hook events.

```markdown
ファイルや下書きを保存、送信する前に確認するときは、`akapen lint <ファイル>` を実行する。
標準入力も読める。hook が検出しない `warn` も表示する。
```

The generated usage table lists the new rules as it does for other rules. Update the README: the command table, the section on editing rules (the new check), and a short section on `lint`.

## Blocking message

The header of the blocking message becomes the following text. It applies to edit and publication reports alike.

```text
修正が必要な箇所があります。各行の → に続く説明に従って書き直してください。
語を差し替えるだけで済ませず、文として書き直してください。数値、否定、条件は変えないでください。
指す対象が文脈から決まらない語は、言い換えを選ばずに利用者へ確認してください。
```

## Personal rules

The user's own rules and rule document live in a dotfiles repository, outside this one. They are changed by hand after this work is released, in this order.

1. Reinstall the CLI, so that it knows `sentence-length`.
2. Add the three shipped rules to the personal rules file, and add the new document section by hand.
3. Add a personal word rule that drops the long vowel mark at the end of loanwords of three or more morae.
4. Run `akapen check`, render the rule document, and deploy the three managed files.

The long vowel rule is a list of words, not one broad expression, because many words keep the mark (`エラー`, `キー`, `コピー`, `レビュー`, `メニュー`). It stays out of the shipped template because it is a matter of taste. The small `ィ` spelling for words ending in a consonant and `y` was considered and declined by the user.

## Unchanged

- `[[word]]` rules, regular-expression matching, exclusions and filters.
- The two list checks and their validation.
- Which hook events run, which files and tools they read, and that hooks read `error` rules only.
- The weekly scan, the judge prompt, the review page and the installers.

## Acceptance cases

| Case | Expected result |
|---|---|
| A paragraph sentence of exactly 100 characters, rule at 100 | Reported, matched text `100 字` |
| A paragraph sentence of 99 characters, rule at 100 | Not reported |
| Two sentences of 60 characters on one line, rule at 100 | Not reported |
| A long sentence with code spans in the middle | Reported; code span text counts toward the length |
| A sentence that is long only because of a link target or a bare URL | Not reported |
| Sentence marks inside brackets, quotation marks or a code span | Do not end the sentence |
| A long line in a heading, a table row, a quoted line or a fenced code block | Not reported |
| A long line with no Japanese character | Not reported |
| A list item whose second sentence is long | Reported at the item's line |
| A long sentence written across two lines, each under the threshold | Not reported |
| A reported sentence that contains `が、`, rule with `reason_pattern` | The report shows `reason_suggestion` |
| Rules at 60 (`warn`) and 100 (`error`), sentence of 120 characters | Reported once, by the rule at 100 |
| The same two rules, sentence of 70 characters | `lint` reports it at `warn`; hooks give no output |
| `check = "sentence-length"` with `min_length`, or without `threshold` | Rejected when the rules load, with the rule location |
| A document edit that adds a sentence of 100 characters, `error` rule | The hook asks for a correction and shows the length |
| A `gh pr create --body` command with a literal body | Only the body is measured |
| A chat response with a sentence of 100 characters, `error` rule | Reminded once on the next prompt |
| `lint` on a file with an `error` report | The report line is printed; exit code 1 |
| `lint` on a file with only `warn` reports | The report lines are printed; exit code 0 |
| The same file with `--fail-on warn` | Exit code 1 |
| `lint` on a file with no reports | Only the summary line; exit code 0 |
| `lint` with no path, text on standard input | Reports use `-` as the path |
| `lint` with two files | Reports are grouped by file in argument order |
| `lint --json` | One object with `reports` and `counts`, as specified above |
| `lint` on a banned word inside a code span or a quoted line | Not reported |
| `lint` with a missing file, or with a rules file that does not load | Exit code 2; the reason on standard error |
| A blocked edit or publication | The message starts with the new three-line header |
| `akapen check` on the packaged template | Every example of the three new rules behaves as declared |
| `akapen render` | The generated table includes the three new rules |

## Left to the builder

- Internal types, and where the sentence reader lives.
- How `lint` learns the level of a report.
- The `hits` and `misses` sentences for the shipped rules.
- The exact wording of the README changes.
