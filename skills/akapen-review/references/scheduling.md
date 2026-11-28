# 定期実行と無人実行のログイン

`akapen run` を週に 1 回実行すると、前回の実行から後の会話を読んで候補を作る。
launchd と systemd はシェルの PATH を引き継がないので、`akapen` は `command -v akapen` で出る絶対パスで書く。
判定に使う `claude` が `~/.local/bin/claude` 以外にあるときは、`AKAPEN_CLAUDE_BIN` にそのパスを設定する。

## macOS（launchd）

`~/Library/LaunchAgents/com.example.akapen.plist` に次の内容を書く。
`/Users/you` は自分のホームディレクトリに置き換える。

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.example.akapen</string>
  <key>ProgramArguments</key>
  <array>
    <string>/Users/you/.local/bin/akapen</string>
    <string>run</string>
  </array>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Weekday</key>
    <integer>5</integer>
    <key>Hour</key>
    <integer>17</integer>
    <key>Minute</key>
    <integer>0</integer>
  </dict>
  <key>StandardErrorPath</key>
  <string>/Users/you/Library/Logs/akapen.err.log</string>
</dict>
</plist>
```

`launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.example.akapen.plist` で登録する。
すぐに試すときは `launchctl kickstart gui/$(id -u)/com.example.akapen` を実行する。

## Linux（systemd のユーザータイマー）

`~/.config/systemd/user/akapen.service`:

```ini
[Unit]
Description=akapen weekly scan

[Service]
Type=oneshot
ExecStart=%h/.local/bin/akapen run
```

`~/.config/systemd/user/akapen.timer`:

```ini
[Unit]
Description=Run akapen weekly

[Timer]
OnCalendar=Fri 17:00
Persistent=true

[Install]
WantedBy=timers.target
```

`systemctl --user daemon-reload` の後に `systemctl --user enable --now akapen.timer` で有効にする。
ログは `journalctl --user -u akapen.service` で見る。
ログアウトしている間も実行するときは、`loginctl enable-linger "$USER"` も実行する。

## 無人実行のログイン

定期実行で起動する `claude -p` は、対話でのサインインが切れると失敗する。
そのため、`claude setup-token` で作った長期トークンを akapen が起動時に読み出し、`CLAUDE_CODE_OAUTH_TOKEN` として Claude CLI にだけ渡す。
トークンはリポジトリに書かず、画面にも表示しない。

設定はユーザーが自分のターミナルで行う。
どのコマンドもトークンを表示するか入力させるので、Claude が代わりに実行しない。

macOS ではキーチェーンに保存する。

1. `claude setup-token` を実行し、表示されたトークンをコピーする
2. `security add-generic-password -U -s akapen -a "$USER" -w` を実行し、パスワードを聞かれたらトークンを貼り付ける

保存できたかは、トークンを表示せずに `security find-generic-password -s akapen -a "$USER" >/dev/null && echo ok` で確認できる。
トークンを作り直したときも、同じ 2 つのコマンドで上書きする。
サービス名を `akapen` 以外にするときは、`AKAPEN_KEYCHAIN_SERVICE` に同じ名前を設定する。

Linux ではキーチェーンを読まないので、`CLAUDE_CODE_OAUTH_TOKEN` を環境変数で渡す。
systemd では、権限を 600 にしたファイルに `CLAUDE_CODE_OAUTH_TOKEN=...` を書き、サービスの `[Service]` に `EnvironmentFile=` でそのファイルを指定する。
