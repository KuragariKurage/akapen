# 定期実行と無人実行のログイン

macOS と Linux では、`akapen schedule install` で定期実行を登録する。
macOS は launchd、Linux は systemd のユーザタイマを使う。
ジョブは 15 分ごとに `akapen run --if-due` を起動する。
予定時刻を過ぎていれば、次にジョブが起動したときにスキャンする。

```sh
akapen schedule install
akapen schedule status
```

`status` で次の予定、前回の実行と試行、ジョブの登録状況を確認できる。
ジョブを削除するときは `akapen schedule uninstall` を実行する。
登録や削除の前に、`--dry-run` で対象ファイルとコマンドを確認できる。

## スキャンの時刻

既定では、マシンのローカル時刻で毎週金曜 17:00 にスキャンする。
変更するときは `~/.config/akapen/config.toml` に設定を書く。
`AKAPEN_CONFIG_DIR` を設定している場合は、そのディレクトリの `config.toml` を使う。
設定は次にジョブが起動したときに反映される。

```toml
[schedule]
enabled = true
cron = "0 17 * * 5"
```

`enabled = false` にすると、定期スキャンを停止できる。
停止中も、`akapen run` を実行すれば手動でスキャンできる。

## cron の書式

空白で区切って `分 時 日 月 曜日` の順に指定する。
分は 0〜59、時は 0〜23、日は 1〜31、月は 1〜12、曜日は 0〜7 を使う。
曜日は 0 と 7 が日曜、1 が月曜、6 が土曜を指す。

- `*` はその項目のすべての値に一致する。
- `1,3` のようにカンマで区切ると、指定した値のいずれかに一致する。
- `9-10` は両端を含む範囲に一致する。
- `*/15` や `9-17/2` は、範囲の先頭から指定した間隔ごとの値に一致する。
- `5/15` のように数値から始めると、その値から項目の上限までの範囲になる。

日と曜日の両方に `*` 以外を指定した場合は、どちらかに一致した日に実行する。
日と曜日のいずれかが `*` の場合は、もう一方の指定に従う。
月名、曜日名、`L`、`W`、`#`、`?`、`@weekly` などは使えない。

`*/15 9-10 * * 1,3` は、月曜と水曜の 9 時台と 10 時台を指定する。
その時間帯の 0 分、15 分、30 分、45 分に実行する。

## systemd を使えない Linux

`systemctl` がない環境では、`akapen schedule install` はジョブを登録しない。
代わりに、crontab に追加する行を表示する。
`crontab -e` で自分の crontab を開き、出力された行を追加する。

```cron
*/15 * * * * /home/you/.local/bin/akapen run --if-due
```

## 手動で作成したジョブの削除

以前に手動で登録したジョブがあれば、新しいジョブを登録する前に削除する。

macOS では `launchctl bootout gui/$(id -u)/<label>` を実行する。
`<label>` には plist の `Label` を指定する。実行後に plist ファイルを削除する。

Linux では `systemctl --user disable --now <timer>` を実行する。
`<timer>` には登録したタイマ名を指定する。実行後にタイマとサービスのファイルを削除する。

## 無人実行のログイン

定期実行で起動する `claude -p` は、対話でのサインインが切れると失敗する。
`claude setup-token` で長期トークンを作る。
akapen はスキャン時にトークンを読み込む。
トークンは `CLAUDE_CODE_OAUTH_TOKEN` として Claude CLI に渡す。
トークンはリポジトリに書かず、画面にも表示しない。

設定はユーザが自分のターミナルで行う。
どのコマンドもトークンを表示するか入力させるので、Claude が代わりに実行しない。

macOS ではキーチェーンに保存する。

1. `claude setup-token` を実行し、表示されたトークンをコピーする。
2. 次のコマンドを実行する。パスワードの入力欄にトークンを貼り付ける。

   ```sh
   security add-generic-password -U -s akapen -a "$USER" -w
   ```

次のコマンドで、トークンを表示せずに保存を確認する。

```sh
security find-generic-password -s akapen -a "$USER" >/dev/null && echo ok
```

トークンを作り直したときも、同じ 2 つのコマンドで上書きする。
サービス名を `akapen` 以外にするときは、`AKAPEN_KEYCHAIN_SERVICE` に同じ名前を設定する。

Linux の systemd ジョブは `schedule.env` を読み込む。
既定では `~/.config/akapen/schedule.env` を使う。
`AKAPEN_CONFIG_DIR` を設定している場合は、そのディレクトリの `schedule.env` を使う。
ファイルに `CLAUDE_CODE_OAUTH_TOKEN=...` を書き、権限を `600` に設定する。

crontab で実行する場合は、同じファイルを読み込んでから akapen を起動する。

```cron
*/15 * * * * set -a; . "$HOME/.config/akapen/schedule.env"; /home/you/.local/bin/akapen run --if-due
```
