# akapen

AI エージェントが書く日本語から、伝わりにくい語と書き方を検出するツールです。
Claude Code と Codex の hook として動き、禁止した語を入力のたびに伝え、ドキュメントや投稿に含まれていればブロックします。
週に 1 回、会話ログから新しい候補を集め、ローカルのページで禁止にするかを選べます。

## インストール

```sh
uv tool install git+https://github.com/KuragariKurage/akapen
```

Python 3.12 以上で動きます。実行時の依存はありません。

## コマンド

| コマンド | 内容 |
|---|---|
| `akapen hook <prompt\|pre-tool\|post-edit\|stop>` | hook として標準入力の JSON を読み、結果の JSON を標準出力に書く。エラーのときは何も出力せず終了コード 0 で終わる |
| `akapen render --output PATH [--rules PATH] [--check]` | ルールの TOML から Markdown の 2 つの表を作り直す。`--check` は更新が必要なときに失敗する |
| `akapen scan [--since TIME]` | 会話ログを読み、判定用の入力ファイルを作る |
| `akapen run [--since TIME]` | `scan` の後に Claude CLI で候補を判定し、`candidates.json` を書く |
| `akapen notice` | 未選別の候補や前回の失敗を SessionStart hook の JSON で知らせる |
| `akapen review [--path PATH] [--no-open] [--idle-timeout SECONDS]` | 候補を選ぶページを 127.0.0.1 で開く |
| `akapen decisions [--path PATH]` | 禁止にしてまだルールへ反映していない候補を JSON で出力する |
| `akapen mark-applied [--path PATH] ID...` | 候補を反映済みにする |

`src/akapen/data/templates/` に、ルールの TOML とルール文書の Markdown の初期ファイルがあります。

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
