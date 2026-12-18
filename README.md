<p align="center">
  <img src="docs/akapen-icon.svg" width="112" height="112" alt="akapen のロゴ">
</p>

<h1 align="center">akapen</h1>

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/akapen-tagline.svg#static">
    <img src="docs/akapen-tagline.svg" width="620" alt="紹介文の推敲例。「AI エージェントが書く日本語を、自分のルールでチェックする。」を「AI が書いた日本語に赤ペンを入れる」に直す">
  </picture>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.13%2B-d2382c" alt="Python 3.13 以上">
  <img src="https://img.shields.io/badge/Hook-Claude%20Code-414650" alt="Claude Code の hook に対応">
  <img src="https://img.shields.io/badge/Hook-Codex-414650" alt="Codex の hook に対応">
</p>

<p align="center">
  <a href="#インストール">インストール</a> ·
  <a href="#ルールの編集">ルールの編集</a> ·
  <a href="#週次スキャン">週次スキャン</a> ·
  <a href="#コマンド">コマンド</a>
</p>

## 主な機能

- プロンプトを送るたびに、避けたい語と書き方をエージェントに伝えます。
- hook でルール違反を検出してエージェントに修正を求めます。
- 会話ログから避けたい語や書き方を探します。ルールに追加するかはローカルのレビュー画面で選べます。
- 日本語の返答を週ごとに集計し、ルールごとの検出件数の推移を確認できます。

hook の対象は、ファイルの編集と投稿です。

- Markdown などのファイル編集
- GitHub の PR・Issue の作成・編集・コメント投稿（`gh`）
- Linear への投稿

Claude Code では Slack と Notion への投稿もチェックします。

初期ルールで検出する文と言い換えの例です。

```text
API の入り口を追加する。
  → API のエンドポイントを追加する。
```

## インストール

uv と Python 3.13 以上が必要です。

### コーディングエージェントに頼む

Claude Code または Codex に次のプロンプトを貼り付けてください。

```text
Follow the README at https://github.com/KuragariKurage/akapen to install akapen, configure its hooks for this agent, and verify the setup.
```

### 1. CLI をインストールする

```sh
uv tool install git+https://github.com/KuragariKurage/akapen
```

hook は `akapen` をコマンド名で実行します。`uv tool dir --bin` が返すディレクトリを、`PATH` に含めてください。対象は、Claude Code や Codex を起動するシェルの `PATH` です。既定値は `~/.local/bin` です。

### 2. ルールファイルを作る

```sh
akapen init
```

初期ルールを `~/.config/akapen/rules.toml` に作成します。
ファイルがすでにある場合はエラーになります。初期ルールで上書きするには `--force` を指定します。

### 3. hook を登録する

使っているエージェントごとに実行します。

```sh
akapen install --agent claude
akapen install --agent codex
```

Codex では、`~/.codex/config.toml` の `[features]` で `hooks` を有効にします。

```toml
[features]
hooks = true
```

### 動作確認

次のコマンドの出力に語の一覧が入っていれば、ルールを読めています。

```sh
echo '{}' | akapen hook prompt
```

エージェント側の登録は、新しいセッションを開いて確認します。
禁止した語を含む Markdown ファイルを書かせると、書き込みの後に言い換えを求められます。

## ルールの編集

ルールは `~/.config/akapen/rules.toml` にあります。
語は `[[word]]`、書き方は `[[usage]]` に 1 件ずつ書きます。

```toml
[[word]]
label = "版"
pattern = "版"
excludes = ["出版", "図版"]
suggestion = "バージョン。改訂を指すなら「修正後の〜」「v2 の〜」"
hits = ["新しい版を出す。"]
misses = ["技術書を出版する。"]
```

`hits` は検出してほしい例文、`misses` は検出してほしくない例文です。

`[[usage]]` では、`pattern` の代わりに `check` を指定すると、文や箇条書きの長さを測れます。
次の例は、100 文字以上の文を検出します。

```toml
[[usage]]
label = "100 字以上の文"
check = "sentence-length"
threshold = 100
suggestion = "1 文に 1 つのことを書く"
reason_pattern = "が、|けれど、|ものの、"
reason_suggestion = "「が、」の前後で 2 文に分ける"
```

`check` で何を測るかを選び、`threshold` には検出する値の下限を正の数で指定します。

| `check` | 測る値 | 初期設定のしきい値 |
|---|---|---|
| `sentence-length` | 1 文の文字数 | 100（修正必須）、60（推奨） |
| `list-item-sentences` | Markdown リストの 1 項目に含まれる文の数 | 3 |
| `list-length-ratio` | 最長項目の文字数を最短項目の文字数で割った値 | 4。最長項目が 100 文字以上のときに限る |

`list-length-ratio` では、最長項目の文字数の下限を `min_length` に指定できます。
上の表の 100 文字は、この `min_length` で指定しています。

`reason_pattern` に一致した文や項目には、`reason_suggestion` を修正案に使います。
上の例では、100 文字以上で「が、」を含む文に、「が、」の前後で分ける案を示します。
この 2 つの設定はセットで記載します。

`sentence-length` は、日本語の文字が 5 分の 1 以上を占める文を測ります。英文やコマンドだけの行は測りません。
文は句点のほか、改行でも区切ります。見出し、引用、テーブルの行、コードブロックは対象外です。

`pattern` と `check` をどちらも省いた `[[usage]]` は、検出には使いません。入力のたびにエージェントへ渡す一覧に入ります。

語と書き方のどちらにも `level` を設定できます。省略すると `error` になります。

| `level` | 一致したときの hook の動作 |
|---|---|
| `error` | 修正必須。ファイルの編集後に修正を求め、投稿を止める |
| `warn` | 推奨。入力のたびにルール名と `suggestion` をエージェントに渡す。編集後や投稿前には修正を求めない |

初期設定で `warn` にしているルールは次の 5 つです。

- 太字ラベルの箇条書き（`- **期限**: 11月末` はそのまま投稿できる）
- 「〜は〜。」を名詞で言い切る
- 一文に埋もれた 3 つ以上の列挙
- 60 字以上の文
- 根拠のないぼかし（`と思われる` など）

既存の `rules.toml` には、初期設定のレベルの変更が反映されません。
推奨に変えたいルールのエントリに、次のように `level = "warn"` の行を追記してください。

```toml
[[usage]]
label = "太字ラベルの箇条書き"
level = "warn"
# ほかの設定はそのまま残す
```

ルール文書の説明を自分で管理している場合は、必須と推奨の違いもその説明に記載してください。

編集したら、例文を判定してからルール文書を更新します。

```sh
akapen check
akapen install --agent claude   # 使っているエージェントごとに
```

### 複数の端末でルールを同期する

[git-sync](https://github.com/simonthum/git-sync) と GitHub の Secret Gist を使う例です。
語と書き方を含む `rules.toml` だけを共有し、`config.toml` は端末ごとに管理します。
ここでは macOS または Linux で、既定の設定ディレクトリを使います。

#### 初回の設定

各端末に Git と [GitHub CLI](https://cli.github.com/) をインストールします。
`gh auth login` で同じ GitHub アカウントにログインしてください。
HTTPS を選んだ場合は、Git の認証にも GitHub CLI を使う設定にします。

##### 1. ルールを保存している端末で Gist を作る

[Secret Gist](https://docs.github.com/ja/get-started/writing-on-github/editing-and-sharing-content-with-gists/creating-gists) は URL を知る人なら読めます。
例文やコメントに機密情報がないか確認してから、ルールを保存している端末で 1 回だけ実行します。

```sh
akapen check && gh gist create ~/.config/akapen/rules.toml
```

##### 2. 各端末で同じ Gist を参照する

git-sync はリポジトリ単位で動くので、Gist 専用のディレクトリを作ります。
バックアップなどの新規ファイルは `.git/info/exclude` で除外します。
コミットメッセージに端末名が入らないように `syncCommitMsg` を指定します。
最初の端末も含めて、`GIST_URL` を作成時に表示された URL に置き換えて実行します。

```sh
git clone https://github.com/simonthum/git-sync.git ~/.local/share/git-sync
mkdir -p ~/.config/akapen
cd ~/.config/akapen
gh gist clone 'GIST_URL' rules-gist
printf '\n/*\n!/rules.toml\n' >> rules-gist/.git/info/exclude
branch=$(git -C rules-gist branch --show-current)
git -C rules-gist config "branch.$branch.syncCommitMsg" "Sync akapen rules"
git -C rules-gist ls-files
```

最後のコマンドで `rules.toml` だけが表示されることを確認します。
手元に独自のルールがあれば、`rules-gist/rules.toml` に取り込んでください。
続けて、元のファイルを退避し、Gist のファイルへのシンボリックリンクを作ります。

```sh
if [ -f rules.toml ]; then
  mv -n rules.toml rules.toml.before-sync
fi
ln -s rules-gist/rules.toml rules.toml && akapen check
```

#### 日常の同期

各端末で次のコマンドを実行しておくと、手元のルールを検証して変更を送受信します。
同期が終わるたびに 60 秒待ちます。自動同期にスキルは不要です。

```sh
cd ~/.config/akapen/rules-gist &&
while akapen check && ~/.local/share/git-sync/git-sync -s; do
  sleep 60
done
```

ターミナルを閉じるか、検証や同期に失敗すると停止します。再開するときは同じコマンドを実行します。
編集時は `~/.config/akapen/rules-gist/rules.toml` を開いてください。
同期後にルール文書も更新するには、使うエージェントごとに `akapen install` を実行します。

#### 同期状況の確認と復旧

エージェントに同期状況の確認や競合の解消を頼むには、[akapen-sync](skills/akapen-sync/SKILL.md) をインストールします。

```sh
npx skills add KuragariKurage/akapen -g --skill akapen-sync
```

「akapen のルールは同期できている？」と聞くと、手元と Gist の差を確認します。
「今すぐ同期して」「同期が止まったので直して」と頼むこともできます。

両方の端末でファイルの末尾にルールを追記すると、競合することがあります。
競合マーカーが残っている間、akapen はルールを読み込めません。
自分で解消するときは、同期が止まった端末の `rules-gist` で `git status` を確認します。
rebase 中なら、`rules.toml` を編集して必要なルールを残し、競合マーカーを削除します。

```sh
akapen check && git add rules.toml && git rebase --continue
```

rebase が終わったら、自動同期を再開してください。

### プロジェクトごとのルールレベル

プロジェクトでルールのレベルを変えるには、`.akapen/rules.toml` を作ります。
この例では「60 字以上の文」を修正必須にします。

```toml
[levels]
"60 字以上の文" = "error"
```

`levels` には既存のルール名と `error` または `warn` を指定します。

hook と `lint` は、作業ディレクトリから親ディレクトリを順に探します。
最初に見つかった `.akapen/rules.toml` の設定を使います。
`check` は同じファイルの設定を検証します。
統計とルール文書には、各ルールに書いたレベルを使います。

## 下書きのチェック

`akapen lint` は、指定したファイルをルールに照らして検査します。ファイルを省くと標準入力を読みます。`error` と `warn` の両方について、行番号と修正案を出力します。

```sh
akapen lint docs/memo.md
```

`error` を検出すると終了コードは 1 です。`--fail-on warn` を指定すると `warn` でも終了コードは 1 になります。`--json` を指定すると結果を JSON で出力します。

指摘に沿った書き直しをエージェントに頼むには、`akapen-polish` スキルをインストールします。

```sh
npx skills add KuragariKurage/akapen -g
```

`-g` を付けると、どのプロジェクトでも使えるようにインストールします。エージェントに「akapen で直して」と伝えてください。エージェントは、文書から直し方が決まる箇所を書き直します。語が指す対象が文書に書いていない箇所は、文を変えずに質問します。

## 週次スキャン

`akapen run` は Claude CLI を使って会話ログから候補を集めます。`akapen review` でローカルのレビュー画面を開きます。

```sh
akapen run
akapen review
```

候補ごとに「修正を必須にする」「修正を勧める」「見送る」から選びます。選び終わったら「完了」を押します。

「検出の推移」を選ぶと、必須ルールと推奨ルールの合計を折れ線グラフで比較できます。各ルールの行には、小さな折れ線、最大値、直近の完了週の値が並びます。

![akapen のレビュー画面。候補ごとに必須、推奨、見送りを選べる](docs/review-screen.png)

*サンプルデータを使ったレビュー画面*

採用した候補をルールに追加するには `akapen-review` スキルをインストールします。

```sh
npx skills add KuragariKurage/akapen -g
```

操作を終えたらエージェントに「選んだ」と伝えてください。エージェントが選んだレベルでルールを追加します。

`akapen schedule install` で定期実行を登録します。既定では毎週金曜の 17:00 にスキャンします。実行時刻や有効・無効は `config.toml` で変更できます。[定期実行とログインの手順](skills/akapen-review/references/scheduling.md)

## 検出の推移

`akapen stats` は今週を含む直近 8 週の日本語の返答を集計します。ルールごとの検出件数を 1 万字あたりで表示します。週次の `akapen run` でも集計し、結果をレポートディレクトリの `stats.json` に保存します。

文字数が最も多い完了週を基準に、文字数がその 10 分の 1 未満の完了週は省略します。

サンプルデータでの出力例です。

```text
週       11-23   11-30  12-07*
返答       100     120      50
文字数   50000   60000   25000
1 万字あたりの検出件数
warn      30.0    40.0    20.0  60 字以上の文
error     10.0    10.0     8.0  1 項目に 3 文以上ある箇条書き
error      6.0     5.0     4.0  確かめる、確かめ
検出なし 4 件: 白リスト、黒リスト、床、手番
返答の少ない週 2 件を省略: 11-09、11-16
* は集計中の週
```

`--weeks 4` を指定すると、今週を含む 4 週を集計します。`--json` を指定すると、週ごとの集計とルールごとの検出結果を JSON で出力します。`totals` は必須ルールと推奨ルールそれぞれの 1 万字あたりの検出件数です。

```json
{
  "weeks": [
    {"week": "2026-11-23", "partial": false, "messages": 4, "characters": 2000},
    {"week": "2026-11-30", "partial": true, "messages": 2, "characters": 1000}
  ],
  "omitted_weeks": ["2026-11-16"],
  "totals": [
    {"level": "error", "rates": [15.0, 10.0]},
    {"level": "warn", "rates": [5.0, 0.0]}
  ],
  "rules": [
    {"label": "旧称", "kind": "word", "level": "error", "counts": [3, 1], "rates": [15.0, 10.0]},
    {"label": "長い説明", "kind": "usage", "level": "warn", "counts": [1, 0], "rates": [5.0, 0.0]}
  ]
}
```

## `install` が変更するファイル

| エージェント | ルール文書 | hook の設定 |
|---|---|---|
| Claude Code | `~/.claude/rules/ja-banned-words.md` | `~/.claude/settings.json` |
| Codex | `~/.codex/AGENTS.md` | `~/.codex/hooks.json` |

Claude Code と Codex のルール文書は、管理ブロックに書きます。
管理ブロックの開始は `<!-- akapen:begin -->` で示します。
終了は `<!-- akapen:end -->` で示します。
更新するときは、ブロックの外の内容をそのまま残します。

Claude Code では、既存の文書に空白以外の内容があり、管理ブロックがなければ停止します。
どちらのエージェントでも、管理ブロックの外に `akapen render` の生成マーカーがあれば停止します。
この場合はファイルを変更せず、`--dry-run` でも終了コード 1 を返します。
`--force` を付けると、Claude Code では文書全体を上書きします。
Codex では、`--force` を付けると管理ブロックの追加または更新を続けます。

akapen を直接呼ぶ hook は、登録内容が変わったときに入れ替えます。
ラッパがそのイベントに対応する akapen のサブコマンドを呼ぶ場合は、既存の hook を使います。
既存の hook が別のルール文書を参照する場合は、両方のパスを通知します。
hook の追加を省略したイベント名は、`--dry-run` でも出力します。
ルールが変わっていなければ、何度実行しても同じ結果になります。
内容が変わったファイルは、更新前の内容を `.bak` に残します。

`--dry-run` を付けると、ファイルに書き込まずに差分を出力します。
書き込み先は `--settings` と `--doc` で変えられます。

### 設定ファイルを自分で管理している場合

dotfiles などで設定ファイルを管理しているときは、`akapen install` を使いません。hook とルール文書の 2 つを自分で設定します。

hook には、次のコマンドを登録します。

```sh
akapen hook <prompt|pre-tool|post-edit|stop> --doc <ルール文書のパス>
```

SessionStart に `akapen notice` を登録すると、未選別の候補を知らせます。

ルール文書は、[テンプレート](src/akapen/data/templates/ja-banned-words.md) をコピーして置きます。語の一覧は、次のコマンドで生成します。

```sh
akapen render --output <ルール文書のパス>
```

## コマンド

| コマンド | 内容 |
|---|---|
| `akapen init [--force]` | テンプレートからルールファイルを作る |
| `akapen check [--rules PATH]` | ルールを検証し、各エントリの `hits` が検出され、`misses` が検出されないことを確認する |
| `akapen lint [--rules PATH] [--json] [--fail-on {error,warn}] [PATH ...]` | ファイルや標準入力を読み、修正が必要な箇所と推奨する修正を報告する |
| `akapen install --agent <claude\|codex> [--dry-run] [--force] [--settings PATH] [--doc PATH]` | ルール文書を書き、hook を登録する |
| `akapen hook <prompt\|pre-tool\|post-edit\|stop> [--doc PATH]` | hook として標準入力の JSON を読み、結果の JSON を標準出力に書く。エラーのときは何も出力せず終了コード 0 で終わる |
| `akapen render --output PATH [--rules PATH] [--check]` | ルールからルール文書の語の一覧を作り直す。`--check` は更新が必要なときに失敗する |
| `akapen run [--since TIME]` | 会話ログを読み、Claude CLI で候補を判定して `candidates.json` を書く |
| `akapen eval-judge --prompt FILE [--label NAME] [--run DIR ...] [--repeats N]` | 実際の Claude CLI を呼び出し、保存済みの実行データで判定プロンプトを評価する |
| `akapen scan [--since TIME]` | 会話ログを集計して `input.json` に保存する |
| `akapen stats [--weeks N] [--json]` | 日本語の返答を週ごとに集計し、ルールごとの検出件数の推移を出力する |
| `akapen review [--path PATH] [--no-open] [--idle-timeout SECONDS]` | 候補を選ぶページを 127.0.0.1 で開く |
| `akapen decisions [--path PATH]` | 必須または推奨を選んだ未反映の候補とレベルを JSON で出力する |
| `akapen mark-applied [--path PATH] ID...` | 候補を反映済みにする |
| `akapen notice` | 未選別の候補や前回の失敗を、SessionStart hook の JSON で知らせる |

`run` と `scan` の期間は、前回の `run` が成功した時刻から現在までです（初回は直近 7 日）。
結果は実行ごとに `~/.local/state/akapen/reports/<実行日時>/` に書きます。同じ日に何度実行しても前の結果は消えません。

## 環境変数

| 変数 | 既定値 | 用途 |
|---|---|---|
| `AKAPEN_CONFIG_DIR` | `$XDG_CONFIG_HOME/akapen`、なければ `~/.config/akapen` | 設定ディレクトリ |
| `AKAPEN_RULES` | `<設定ディレクトリ>/rules.toml` | ルールファイル |
| `AKAPEN_STATE_DIR` | `$XDG_STATE_HOME/akapen`、なければ `~/.local/state/akapen` | 状態ディレクトリ。レポートは `<状態ディレクトリ>/reports` に保存する |
| `AKAPEN_SESSION_DIR` | `<一時ディレクトリ>/akapen-sessions` | hook がセッションごとに検出した語の記録 |
| `AKAPEN_CLAUDE_PROJECTS` | `~/.claude/projects` | Claude Code の会話ログ |
| `AKAPEN_CODEX_SESSIONS` | `~/.codex/sessions` | Codex の会話ログ |
| `AKAPEN_CLAUDE_BIN` | PATH 上の `claude`、なければ `~/.local/bin/claude` | 判定に使う Claude CLI |
| `AKAPEN_KEYCHAIN_SERVICE` | `akapen` | macOS キーチェーンから OAuth トークンを読むときのサービス名 |
| `AKAPEN_SECURITY_BIN` | `/usr/bin/security` | キーチェーンを読む `security` コマンド |

## 開発

```sh
uv sync
uv run pytest
uv run ruff check && uv run ruff format --check
uv run ty check src/
```
