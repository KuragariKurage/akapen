# List structure rules

## Intent

Agents write bulleted lists whose items are paragraphs. A reader scanning the list cannot tell from the start of an item what it is about, and the reasons that connect the sentences disappear into the list layout. The user's own guidance already says "one or two sentences per item", but nothing checks it, and the agent ignores it.

akapen should detect list structure that makes a reader's eyes slide, and tell the agent which other layout to use. The fix must follow the relation between the pieces of information: parallel things stay in a list, reasons go to a paragraph, per-case behaviour goes to a table, and a different kind of content gets its own heading.

## Evidence

Published guidance agrees on the principle.

- The Agency for Cultural Affairs guide for official documents (公用文作成の考え方, 2022, III-3) uses a list when a sentence enumerates three or more parallel pieces of information, and its example items are noun phrases. It suggests checking readability once a sentence reaches 50 to 60 characters.
- Google's technical writing course and developer style guide require list items to be parallel in grammar, logical category and punctuation, and say not to attach an explanation to a single item only.
- Paragraph writing (倉島保美) puts a summary sentence first in each paragraph so that the summaries alone carry the argument.
- The textlint presets for Japanese technical writing and for AI writing have no rule about list item length or list structure, so there is nothing to reuse.

Thirty days of this user's Japanese assistant replies (7,119 messages, 15,661 list items, 5,040 lists) show the problem is the norm.

| Measure | Value |
|---|---|
| Items with three or more sentences | 15.1% |
| Median item length | 70 characters |
| Unordered lists with at least one item of three or more sentences | 34.7% |
| Unordered lists whose longest item is at least 4 times the shortest and at least 100 characters | 7.7% |
| The same, in lists with no item of three or more sentences | 2.8% |
| Items of three or more sentences that contain a reason marker such as 「ので、」 | 31.2% |
| Items of one or two sentences that contain one | 9.9% |

## Goals

- Require a correction when a list item has three or more sentences.
- Require a correction when the items of one list are very uneven in length.
- Recommend a list when one sentence strings together three or more parallel clauses.
- Tell the agent which layout to move the content to, and choose that advice from the content of the offending item.
- Put the relation-to-layout guidance in the packaged rule document, so that an agent has it before writing.

## Non-goals

- Lists written as HTML (`<ul>`, `<ol>`). Only Markdown lists are read.
- Paragraph length, sentence length, and whether a list has an introducing sentence.
- Judging whether an item opens with its topic. This stays as written guidance.
- Calling a language model from a hook.
- Editing rule files or rule documents that a user manages outside this repository.

## Anti-goals

- Advice that leads an agent to split one long item into many short items. That keeps the list unreadable and removes the reasons between sentences.
- Reports for text inside code blocks, code spans or quoted lines.
- A hook that becomes noticeably slower.

## Constraints

- `matching.find_hits` works line by line, and applies each pattern only inside the stretches between masked spans (code spans, URLs, HTML). A regular expression cannot count sentences across a code span. A test with the current engine found the five-sentence item that ends with a code span and missed the five-sentence item with code spans in the middle.
- The post-edit hook receives only the new text of an edit, which may be part of a list.
- A hook failure must never block the agent. This existing behaviour stays.
- Rules without a pattern are guidance only. Rules at level `warn` are given at prompt time and never interrupt an edit or a publication.

## Approaches

Three ways to detect the problem were considered.

1. A `[[usage]]` rule with a regular expression that counts sentence marks in a list line. It needs no code change, but it misses items that contain code spans, which most technical list items do.
2. Measured checks: a `[[usage]]` rule names a built-in measure and a threshold, and the matcher reads Markdown lists as blocks. Examples in `hits` and `misses` verify it like any other rule. **Chosen.**
3. A language model judging the text before publication. It could judge parallelism and item openings, but it is slow and its results vary between runs.

Two ways to shape the rule itself were considered.

1. Cap the item at two sentences and 120 characters, and advise splitting. This was the first proposal. It treats length as the problem.
2. Detect by sentence count and unevenness, and advise a layout chosen by the relation between the pieces of information. **Chosen**, because the published guidance treats a list as a layout for parallel items only, and because splitting a paragraph into more items loses the reasons.

The user chose to require a correction for both checks, knowing that 15% of current items and 11% of current lists match.

## Rule configuration

A `[[usage]]` entry accepts these new optional keys.

| Key | Meaning |
|---|---|
| `check` | Name of a built-in measure: `list-item-sentences` or `list-length-ratio` |
| `threshold` | Number. The rule reports when the measured value is equal to or above it |
| `min_length` | Integer, `list-length-ratio` only. The longest item must have at least this many characters. Defaults to 0 |
| `reason_pattern` | Regular expression tested against the offending item |
| `reason_suggestion` | Advice used instead of `suggestion` when `reason_pattern` matches |

Validation, reported through the existing configuration error path with the rule location:

- `check` is valid only in `[[usage]]`, and its value must be a known name.
- `check` and `pattern` cannot both be present. `excludes` and `filter` are not valid with `check`.
- `threshold` is required with `check` and must be a positive number. It is not valid without `check`.
- `min_length` is valid only with `list-length-ratio`.
- `reason_pattern` and `reason_suggestion` come as a pair and require `check`. `reason_pattern` must compile.
- A rule with `check` needs at least one `hits` example, as a rule with `pattern` does.

`level`, `label`, `suggestion`, `hits` and `misses` keep their meaning. Examples may span several lines.

## Reading lists

The matcher reads Markdown lists from the same masked text it already uses, so code blocks, code spans, quoted lines, URLs and HTML are handled as today.

- An item starts at a line whose first non-space characters are `-`, `*`, `+`, or a number followed by `.` or `)`, then a space. A task checkbox (`[ ]`, `[x]`) after the marker is not part of the item text.
- Following lines indented deeper than the marker belong to the item, unless they start a nested item.
- A nested item belongs to its own list. Its text does not count toward the parent item.
- A list is a run of items with the same indentation and the same kind (ordered or unordered). Blank lines between items do not end the list. Any other line at the same or a shallower indentation ends it.

Two measures are taken from the text a reader sees.

- Sentences in an item: the number of sentence ends, plus one when text follows the last mark. A run of consecutive sentence marks (`。`, `？`, `！`, `?`, `!`) counts as one sentence end. Marks inside `（）`, `()`, `「」` or `『』` do not count, whatever the length of the bracketed text and also when it continues on the item's next line. The counter handles this itself and does not rely on the existing short-quote masking. An opening bracket or quotation mark with no closing partner in the item is ignored, and the marks after it count. Marks inside code spans do not count.
- Length of an item: its characters without the marker. Code span text counts. A Markdown link `[text](target)` counts as `text` only, whatever the target looks like. A bare URL and an HTML tag do not count. A bare file path counts as text.

The sentence counter needs the masked text and the length needs the source text, so the list reader keeps both for each item.

## Checks

`list-item-sentences` reports each item whose sentence count is equal to or above `threshold`. It reports at the item's first line. The matched text names the count, for example `5 文`.

`list-length-ratio` looks at each list with two or more items. It divides the length of the longest item by the length of the shortest. It reports when the ratio is equal to or above `threshold` and the longest item is at least `min_length` characters. It reports once per list, at the first line of the longest item. The matched text names the ratio to one decimal place, for example `5.6 倍`.

Both checks apply to ordered and unordered lists. A procedure with one step far longer than the others is reported on purpose: the long step usually carries an explanation that belongs in a note below the steps. In the measured replies the ratio check matches ordered lists (6.1%) about as often as unordered ones (7.7%).

When a rule has `reason_pattern` and it matches the reported item, the advice shown for that report is `reason_suggestion`. Otherwise it is `suggestion`.

A contiguous fragment of a document can only contain a subset of the items of each list. The ratio of a subset is never larger than the ratio of the whole list, so a partial edit can hide a report but cannot create a false one. Publication hooks see the whole text.

This holds only when the checked text is contiguous. The patch reader for `apply_patch` currently joins every added line of a file and drops the context lines between them, which can place items of two different lists next to each other. Change it to yield each run of consecutive added lines as its own text. Word and pattern rules are line based, so their results do not change apart from line numbers, which become relative to the run.

A rule with `check` is active wherever a rule with `pattern` is active today: when the hooks collect reports and when `akapen check` runs the examples. Guidance-only rules, with neither key, stay inactive.

## Hook behaviour

Structure rules behave as other `[[usage]]` rules at their level.

| Event | `error` structure rule | `warn` structure rule |
|---|---|---|
| User prompt | The label is listed with the other required writing rules | The label and suggestion are listed with the other advisory rules |
| Supported document edit | A report asks for a correction | No output |
| Supported publication | The attempt is denied and the reports are listed | No output |
| Chat response completion | The label is recorded and reminded once on the next prompt | No record |

Each report line shows the matched text, the line number, the start of the item, and the advice chosen for that item.

For a `gh pr` or `gh issue` command whose `--body` or `-b` value is a literal string, the structure checks read that body only, so the command name and the closing quote do not become part of a list item. When the body comes from a command substitution, a here-document or a file, or the command cannot be parsed, the checks read the whole command text as before.

The blocking message header currently speaks only of banned words. Reword it so that it also reads correctly when every report is a structure report.

## Shipped rules

Add these three entries to the packaged `rules.toml` template.

```toml
[[usage]]
label = "1 項目に 3 文以上ある箇条書き"
check = "list-item-sentences"
threshold = 3
suggestion = "場面ごとに結果が違う内容はテーブルにし、種類が違う内容は見出しを分ける。同じ種類の事柄だけを 1 項目 1〜2 文で残す"
reason_pattern = "ので、|ため、|ただし|なお、|たとえば|例えば"
reason_suggestion = "理由や条件が付く説明は段落に移し、先頭の文で結論を言う"

[[usage]]
label = "項目の長さが不ぞろいな箇条書き"
check = "list-length-ratio"
threshold = 4
min_length = 100
suggestion = "長い項目に別の種類の情報が混ざっている。その項目を段落か小見出しに移し、同じ種類の短い項目だけを並べる"
reason_pattern = "ので、|ため、|ただし|なお、|たとえば|例えば"
reason_suggestion = "長い項目は理由や条件の説明になっている。段落に移し、先頭の文で結論を言う"

[[usage]]
label = "一文に埋もれた 3 つ以上の列挙"
level = "warn"
pattern = "こと、[^。\n]*こと、[^。\n]*こと"
suggestion = "並べる事柄が 3 つ以上あって一文が長いときは箇条書きにする。短い語の並びは読点のままでよい"
```

Each entry also carries `hits` and `misses`. The examples must not contain names of work repositories, products or ticket numbers.

## Rule document

Add a section to the packaged rule document template, before the generated usage section. Its text is fixed here.

```markdown
## 情報の関係と書き方

箇条書きは、同じ種類の事柄が並ぶときだけに使う。
項目の書き出しで、何の項目かが分かるようにする。

| 情報の関係 | 書き方 |
|---|---|
| 同じ種類の事柄が 3 つ以上並び、どれも 1〜2 文で言える | 箇条書き |
| 順序がある | 番号付きリスト |
| 理由、条件、例外が付く | 段落。先頭の文で結論を言う |
| 場面や条件ごとに結果が違う | テーブル |
| 種類が違う | 見出しを分ける |
```

The generated usage table lists the new rules with their level, label and `suggestion`, as it does for other rules. Existing generated-section markers stay, so a user who renders into their own document gets the new rows and adds the section above by hand.

Update the README section on writing rules to describe `check`, the two measures, and the three shipped rules.

## Unchanged

- `[[word]]` rules, regular-expression matching, exclusions and filters.
- The weekly scan, the judge prompt and the review page. A configured rule label is already treated as known.
- Installers and hook registrations.

## Acceptance cases

| Case | Expected result |
|---|---|
| A list item with three sentences | Reported by `list-item-sentences` |
| A list item with two sentences | Not reported |
| A five-sentence item with code spans between the sentences | Reported, with count 5 |
| An item whose only sentence marks are inside a code span, brackets or quotation marks | Counted as one sentence |
| An item continued on indented lines | Sentences on the continuation lines are counted |
| A parent item with one sentence and a nested list of long items | The parent is not reported for the nested text |
| A reported item that contains 「ので、」 | The report shows `reason_suggestion` |
| A reported item with no reason marker | The report shows `suggestion` |
| A list whose longest item is 4 times the shortest and 100 characters long | Reported once, at the longest item |
| A ratio of 4 or more with a longest item of 99 characters | Not reported |
| A list with one item | Not reported by `list-length-ratio` |
| Items separated by blank lines | Read as one list |
| An ordered list followed directly by an unordered list | Read as two lists |
| A long link target in an item | Does not add to the item length |
| A list inside a fenced code block or a quoted line | Not read |
| A `check` rule at level `warn` | Listed at prompt time. No output on edit or publication |
| A publication with a structure report and a banned word | Denied, and both are listed |
| A `gh pr create --body` command whose literal body ends with a two-sentence item | Not reported; the closing quote is not counted |
| A chat response with a three-sentence item | Reminded once on the next prompt |
| `check` with `pattern`, an unknown `check`, a missing `threshold`, or half of the `reason_` pair | Rejected when the rules load, with the rule location |
| `akapen check` on the packaged template | Every example of the three new rules behaves as declared |
| `akapen render` | The generated table includes the three new rules |
| An item whose sentence marks sit inside a 「」 quotation longer than eight characters | Counted as one sentence |
| A link with a long relative target such as `[guide](./docs/long/path.md)` | Counts as the five characters of `guide` |
| An `apply_patch` that adds a short item to one list and a long item to another list in the same file | Not reported by `list-length-ratio` |
| A stand-in for the pull request text that motivated this work (see below) | Items 1 and 6 are reported for five sentences each. The list is reported once for unevenness. The procedure is not reported |

The motivating text is from a private repository and is not copied here. The builder writes a stand-in on a generic subject with this structure.

- An unordered list of six items. Items 1 and 6 have five sentences each and are about 330 and 200 characters. Item 1 contains 「ので、」 and code spans between its sentences. Items 2 to 5 have one or two sentences and are 60 to 160 characters. The longest item is more than five times the shortest.
- An ordered list of five steps. Each step has one or two sentences and is 40 to 96 characters.

## Left to the builder

- Internal types and where the list reader lives.
- The exact wording of the reworded message header and of the README.
- The `hits` and `misses` sentences for the shipped rules.
