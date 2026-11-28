---
name: ja-words-review
description: 週次スキャンで見つかった「伝わりにくい語」の候補をローカルの選別ページで選んでもらい、ユーザーが禁止にした語を ja-banned-words の表と hook に足して PR にする。セッション開始時に「未選別の言葉の候補が N 件あります」と伝えられたとき、ユーザーが「選んだ」「選別した」と言ったとき、候補のスキャンを手で実行したいときに使う。
---

# 言葉の選別

金曜 17 時に launchd が `~/.claude/scripts/ja_words_weekly.py run` を実行し、1 週間分の Claude Code と Codex の会話から候補を抽出する。
launchd の設定は `~/Library/LaunchAgents/com.atsuya.ja-words-weekly.plist` にあり、dotfiles では管理しない。この Mac に置いて `launchctl bootstrap gui/$(id -u) <plist>` で登録する。
候補は `~/.claude/reports/ja-words/<日付>/candidates.json` に書かれ、`latest.json` がそのファイルを指す。
ユーザーはローカルの選別ページでボタンを押して選ぶだけにする。表や hook への追加、PR、apply はこのスキルで Claude が行う。
選別ページも選択結果も、この Mac の外には出ない。

## 1. 選別ページを開く

セッション開始時に未選別の候補があると伝えられたら、最初の返答で件数を一言知らせ、ページを開いてよいかを聞く。

了承を得たら、`python3 ~/.claude/scripts/ja_words_weekly.py review` をバックグラウンドで実行する（サンドボックスの外で実行する。サンドボックス内ではポートを開けず、ブラウザも起動できない）。
このコマンドは `127.0.0.1` だけで待ち受けるサーバーを起動し、ブラウザで選別ページを開く。
URL は標準出力に出るので、ブラウザが開かなかったときはユーザーに渡す。
ユーザーが「完了」を押すか、30 分操作がないとサーバーは止まり、`禁止 N / 見送り M / 未選択 K` を出力する。

ボタンを押すたびに、選択は candidates ファイルの `decision`（`"ban"`、`"keep"`、`null`）に直接書き込まれる。

## 2. 選択を読み取る

ユーザーが「選んだ」と言ったら、`python3 ~/.claude/scripts/ja_words_weekly.py decisions` で、禁止にしてまだ反映していない語を読む。
0 件なら、その旨を伝えて終える。
見送った語は何もしない。

## 3. PR を作る

dotfiles のリポジトリで、`codex-delegation.md` の手順どおりに main を pull し、`wt switch --create feature/ja-banned-words-<語のローマ字>` で worktree を作る。
変更は 1 語あたり数行なので、Codex に出さず Claude が直接編集してよい。

語ごとに、`dot_config/akapen/rules.toml` の `[[word]]` の最後にエントリーを 1 つ足す。
ルールを定義する場所はこの TOML だけで、hook とルールの表はここから読み込むか生成する。

- `label` は語で、意味を限定するときは全角括弧で添える（`部品（システムの構成要素の意味）`）
- `suggestion` は候補の `suggestion` をもとに、意味に合わせた書き方を並べる
- `pattern` は検出に使う正規表現。バックスラッシュを含むときは `'''...'''` で書く。普通の熟語は `excludes` に入れる
- `hits` に検出する例文を 1 つ以上、`misses` に検出しない例文を入れる。テストはこの 2 つから自動で作られる

`kind` が `"usage"` の候補（書き方）は、`[[usage]]` の最後にエントリーを足す。

- `label` は候補の `word`（書き方の名前）、`suggestion` は候補の `suggestion` をもとにした書き直し方
- 正規表現で見分けられる書き方（見出しの形、行頭の決まった型、決まった言い回し）だけ、`pattern` と `hits`、`misses` を書く
- 文脈を読まないと見分けられない書き方は、`pattern` と `hits` を書かない。入力のたびに渡す一覧には、この書き方の名前も入る

足したら `python3 dot_claude/scripts/ja_rules_render.py` を実行して、`dot_claude/rules/ja-banned-words.md` の表を作り直す。表は手で編集しない。

正規表現を決める前に、過去の返答でその語がどう使われているかを数十件見る。
普通の熟語（「版」に対する「出版」など）を対象外の語に入れ、検出例が禁止したい用法だけになるまで絞る。
テストの例文やコミット、PR に、仕事のリポジトリ名、製品名、チケット番号を入れない。候補の `examples` は仕事の会話から抜いたものなので、そのまま使わず一般的な文に書き換える。

`uv run --with pytest pytest dot_claude/scripts/test_ja_banned_words.py dot_claude/scripts/test_ja_banned_words_matching.py dot_claude/scripts/test_ja_rules.py dot_claude/scripts/test_modify_codex_hooks.py -q`、`python3 dot_claude/scripts/ja_rules_render.py --check`、ruff を通してから、コミットして PR を作る。
PR の本文は `writing-pr-description` スキルに従う。マージは `gh pr merge <番号> --squash --delete-branch` をユーザーに渡す。

## 4. マージの後

1. main を pull する。main にコミットしていない変更があるときは、その対象ファイルだけを stash してから進め、終わったら戻す。
2. ユーザーが「apply」と言ってから、変わったファイルだけを `chezmoi apply` する。対象は通常、`~/.config/akapen/rules.toml`、ルールの表、`~/.codex/AGENTS.md` の 3 ファイル。
3. `python3 ~/.claude/scripts/ja_words_weekly.py mark-applied <id>...` で、反映した語の `status` を `"applied"` にする。

## 手で実行する

金曜を待たずに候補を出すときは `python3 ~/.claude/scripts/ja_words_weekly.py run` を実行する。
期間は前回の実行から今まで（初回は直近 7 日）。`--since` で開始時刻を指定できる。
失敗したときは `~/.claude/reports/ja-words/<日付>/error.log` と `~/.claude/metrics/ja-words-weekly.err.log` を見る。
失敗すると、次のセッション開始時の hook がそのことを伝える。

## 無人実行のログイン

launchd から起動する `claude -p` は、対話でのサインインが切れると失敗する。
そのため、`claude setup-token` で作った長期トークンを macOS のキーチェーンに保存し、スクリプトが起動時に読み出して `CLAUDE_CODE_OAUTH_TOKEN` として CLI にだけ渡す。
トークンは dotfiles やファイルに書かない。

設定はユーザーが自分のターミナルで行う。どちらもトークンを画面に表示するか入力させるので、Claude が代わりに実行しない。

1. `claude setup-token` を実行し、表示されたトークンをコピーする
2. `security add-generic-password -U -s ja-words-weekly -a "$USER" -T /usr/bin/security -w` を実行し、パスワードを聞かれたらトークンを貼り付ける

保存できたかは、トークンを表示せずに `security find-generic-password -s ja-words-weekly -a "$USER" >/dev/null && echo ok` で確認できる。
トークンを作り直したときも、同じ 2 つのコマンドで上書きする。
