# akapen

AI エージェントが書く日本語から、伝わりにくい語と書き方を検出するツールです。
Claude Code と Codex の hook として動き、禁止した語を入力のたびに伝え、ドキュメントや投稿に含まれていればブロックします。
週に 1 回、会話ログから新しい候補を集め、ローカルのページで禁止にするかを選べます。

## インストール

```sh
uv tool install git+https://github.com/KuragariKurage/akapen
akapen init
akapen install --agent claude
akapen install --agent codex
npx skills add KuragariKurage/akapen
```

Python 3.12 以上で動きます。実行時の依存はありません。

`akapen init` は、ルールの初期ファイルを `~/.config/akapen/rules.toml` に作ります。
すでにファイルがあるときは何もせずに終わります。テンプレートで上書きするときは `--force` を付けます。

`akapen install --agent claude` は、ルール文書を `~/.claude/rules/ja-banned-words.md` に書き、`~/.claude/settings.json` に hook を登録します。
`akapen install --agent codex` は、ルール文書を `~/.codex/AGENTS.md` の `<!-- akapen:begin -->` と `<!-- akapen:end -->` の間に書き、`~/.codex/hooks.json` に hook を登録します。
どちらも、akapen 以外の hook と設定はそのまま残します。
hook のコマンドには絶対パスを書かず、`akapen` とだけ書きます。Claude Code と Codex を起動するシェルの PATH に `akapen` が入っている必要があります（`uv tool install` なら `~/.local/bin`）。
内容が変わったファイルは、更新前の内容を `.bak` に残します。
`--dry-run` で変更の差分だけを表示し、`--settings` と `--doc` で書き込み先を変えられます。
Codex で hook を使うには、`~/.codex/config.toml` に `[features]` の `hooks = true` が必要です。akapen はこのファイルを編集しないので、ないときは警告を見て自分で足してください。

`npx skills add KuragariKurage/akapen` は、候補を選んでルールに足す手順の `akapen-review` スキルを入れます。

ルールを編集したら、`akapen check` で例文を検証し、`akapen install` をもう一度実行してルール文書を更新します。

### dotfiles などで設定ファイルを自分で管理している場合

`akapen install` を使わずに、hook のコマンドとして `akapen hook <prompt|pre-tool|post-edit|stop> --doc <ルール文書のパス>` を自分で登録します。
ルール文書は、テンプレート（`src/akapen/data/templates/ja-banned-words.md`）のコピーを置き、`akapen render --output <ルール文書のパス>` で表を生成します。

## コマンド

| コマンド | 内容 |
|---|---|
| `akapen init [--force]` | ルールのテンプレートをルールファイルの場所にコピーする |
| `akapen check [--rules PATH]` | ルールを読み込んで検証し、各エントリーの `hits` が検出され、`misses` が検出されないことを確認する |
| `akapen install --agent <claude\|codex> [--dry-run] [--settings PATH] [--doc PATH]` | ルール文書を書き、hook を登録する |
| `akapen hook <prompt\|pre-tool\|post-edit\|stop> [--doc PATH]` | hook として標準入力の JSON を読み、結果の JSON を標準出力に書く。`--doc` を付けると、言い換えがその文書にあることも伝える。エラーのときは何も出力せず終了コード 0 で終わる |
| `akapen render --output PATH [--rules PATH] [--check]` | ルールの TOML から Markdown の 2 つの表を作り直す。`--check` は更新が必要なときに失敗する |
| `akapen scan [--since TIME]` | 会話ログを読み、判定用の入力ファイルを作る |
| `akapen run [--since TIME]` | `scan` の後に Claude CLI で候補を判定し、`candidates.json` を書く |
| `akapen notice` | 未選別の候補や前回の失敗を SessionStart hook の JSON で知らせる |
| `akapen review [--path PATH] [--no-open] [--idle-timeout SECONDS]` | 候補を選ぶページを 127.0.0.1 で開く |
| `akapen decisions [--path PATH]` | 禁止にしてまだルールへ反映していない候補を JSON で出力する |
| `akapen mark-applied [--path PATH] ID...` | 候補を反映済みにする |

`src/akapen/data/templates/` に、ルールの TOML とルール文書の Markdown の初期ファイルがあります。

`scan` と `run` は、実行ごとに `<状態ディレクトリ>/reports/<実行日時>/` を作ります（`2026-11-27T170000` のような名前）。
同じ日に何度実行しても前の結果を上書きしません。同じ時刻のディレクトリがすでにあるときは、`-2`、`-3` を付けます。
`reports/latest.json` が最新の `candidates.json` を指し、`notice`、`review`、`decisions` はそれを読みます。

## 環境変数

| 変数 | 既定値 | 用途 |
|---|---|---|
| `AKAPEN_CONFIG_DIR` | `$XDG_CONFIG_HOME/akapen`、なければ `~/.config/akapen` | 設定ディレクトリ |
| `AKAPEN_RULES` | `<設定ディレクトリ>/rules.toml` | ルールの TOML |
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
