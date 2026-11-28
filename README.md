# akapen

AI エージェントが書く日本語から、伝わりにくい語と書き方を検出するツールです。
Claude Code と Codex の hook として動きます。

- 入力のたびに、禁止している語と書き方の一覧をエージェントに伝えます。
- ドキュメントの編集や、`gh`、Slack、Notion、Linear への投稿に禁止した語が含まれていると、その操作をブロックして言い換えを示します。
- 週に 1 回、会話ログから新しい候補を集めます。禁止にするかは、ローカルのページでボタンを押して選びます。

## インストール

uv と Python 3.12 以上が必要です。

### 1. コマンドを入れる

```sh
uv tool install git+https://github.com/KuragariKurage/akapen
```

`akapen` が `~/.local/bin` に入ります。
hook は `akapen` をコマンド名で呼ぶので、Claude Code と Codex を起動するシェルの PATH に `~/.local/bin` が入っている必要があります。

### 2. ルールファイルを作る

```sh
akapen init
```

禁止する語と書き方の初期セットが `~/.config/akapen/rules.toml` に作られます。
すでにファイルがあるときは何も変更しません。

### 3. エージェントに登録する

使っているエージェントごとに実行します。

```sh
akapen install --agent claude
akapen install --agent codex
```

Codex で hook を使うには、`~/.codex/config.toml` に次の設定が必要です。
akapen はこのファイルを編集しないので、ないときは自分で足してください。

```toml
[features]
hooks = true
```

### 4. 選別のスキルを入れる

```sh
npx skills add KuragariKurage/akapen
```

週次スキャンの候補を選んでルールに足す手順を、`akapen-review` スキルとしてエージェントに入れます。

### 5. 週次スキャンを設定する（任意）

launchd（macOS）と systemd timer（Linux）の設定例は [scheduling.md](skills/akapen-review/references/scheduling.md) にあります。
設定しなくても、`akapen run` を手で実行すれば候補を集められます。

### 動作の確認

次のコマンドの出力に語の一覧が入っていれば、ルールを読めています。

```sh
echo '{}' | akapen hook prompt
```

エージェント側の登録は、新しいセッションを開いて確認します。
禁止した語を含む Markdown ファイルを書かせると、書き込みの後に言い換えを求められます。

## ルールを編集する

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
`pattern` を書かないエントリーは検出に使わず、入力のたびに渡す一覧にだけ入ります。

編集したら、例文を判定してからルール文書を更新します。

```sh
akapen check
akapen install --agent claude   # 使っているエージェントごとに
```

週次スキャンの候補から足すときは、`akapen-review` スキルがこの手順を行います。

## install が変更するファイル

| エージェント | ルール文書 | hook の設定 |
|---|---|---|
| Claude Code | `~/.claude/rules/ja-banned-words.md` | `~/.claude/settings.json` |
| Codex | `~/.codex/AGENTS.md` の `<!-- akapen:begin -->` から `<!-- akapen:end -->` まで | `~/.codex/hooks.json` |

akapen が登録した hook だけを入れ替え、ほかの hook や設定はそのまま残します。
ルールが変わっていなければ、何度実行しても同じ結果になります。
内容が変わったファイルは、更新前の内容を `.bak` に残します。

`--dry-run` を付けると、書き込まずに差分だけを表示します。
書き込み先は `--settings` と `--doc` で変えられます。

### 設定ファイルを自分で管理している場合

dotfiles などで設定ファイルを管理しているときは、`akapen install` を使わず、次の 2 つを自分で設定します。

- hook のコマンドに `akapen hook <prompt|pre-tool|post-edit|stop> --doc <ルール文書のパス>` を登録する。SessionStart に `akapen notice` を登録すると、未選別の候補を知らせる
- [テンプレート](src/akapen/data/templates/ja-banned-words.md) をコピーしてルール文書を置き、`akapen render --output <ルール文書のパス>` で語の一覧を生成する

## コマンド

| コマンド | 内容 |
|---|---|
| `akapen init [--force]` | ルールのテンプレートをルールファイルの場所にコピーする |
| `akapen check [--rules PATH]` | ルールを検証し、各エントリーの `hits` が検出され、`misses` が検出されないことを確認する |
| `akapen install --agent <claude\|codex> [--dry-run] [--settings PATH] [--doc PATH]` | ルール文書を書き、hook を登録する |
| `akapen hook <prompt\|pre-tool\|post-edit\|stop> [--doc PATH]` | hook として標準入力の JSON を読み、結果の JSON を標準出力に書く。エラーのときは何も出力せず終了コード 0 で終わる |
| `akapen render --output PATH [--rules PATH] [--check]` | ルールからルール文書の語の一覧を作り直す。`--check` は更新が必要なときに失敗する |
| `akapen run [--since TIME]` | 会話ログを読み、Claude CLI で候補を判定して `candidates.json` を書く |
| `akapen scan [--since TIME]` | `run` のうち、判定用の入力ファイルを作るところまでを行う |
| `akapen review [--path PATH] [--no-open] [--idle-timeout SECONDS]` | 候補を選ぶページを 127.0.0.1 で開く |
| `akapen decisions [--path PATH]` | 禁止にして、まだルールに反映していない候補を JSON で出力する |
| `akapen mark-applied [--path PATH] ID...` | 候補を反映済みにする |
| `akapen notice` | 未選別の候補や前回の失敗を、SessionStart hook の JSON で知らせる |

`run` と `scan` の期間は、前回の `run` が成功した時刻から現在までです（初回は直近 7 日）。
結果は実行ごとに `~/.local/state/akapen/reports/<実行日時>/` に書くので、同じ日に何度実行しても前の結果は消えません。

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
