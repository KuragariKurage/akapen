# Mac のログイン時に自動同期を始める

ログイン時の起動を希望する端末だけで、ユーザー用の [LaunchAgent](https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/CreatingLaunchdJobs.html) を登録します。
毎週のスキャンとは別のジョブです。開発用の worktree を増やしても登録は 1 回です。

## 初回の登録

Gist とスキルの初回設定を済ませ、手動で 1 回同期できることを確認します。
ターミナルで自動同期を実行している場合は、同期が終わって待機中に Ctrl+C で止めてください。

次のコマンドでジョブの設定を作ります。スキルの場所が違う場合は、先頭行のパスを変更してください。
開発用の仮想環境を抜けてから実行してください。
実行ファイルのパスを記録するので、ターミナルを開かずに起動できます。認証情報は書き込みません。

```sh
python3 -I - ~/.agents/skills/akapen-sync/scripts/sync.py <<'PY'
import os
import plistlib
import shutil
import sys
from pathlib import Path

script = Path(sys.argv[1]).resolve(strict=True)
label = "com.github.kuragarikurage.akapen.sync"
library = Path.home() / "Library"
plist = library / "LaunchAgents" / (label + ".plist")
plist.parent.mkdir(parents=True, exist_ok=True)
(library / "Logs").mkdir(exist_ok=True)
paths = []
for name in ("akapen", "git", "gh"):
    executable = shutil.which(name)
    if not executable or not os.path.isabs(executable):
        sys.exit(name + " の絶対パスを確認してください。")
    paths.append(os.path.dirname(executable))
job = {
    "Label": label,
    "ProgramArguments": [sys.executable, "-I", str(script), "watch"],
    "EnvironmentVariables": {"PATH": ":".join(paths + ["/usr/bin", "/bin"])},
    "RunAtLoad": True,
    "StandardErrorPath": str(library / "Logs/akapen-sync.log"),
}
with plist.open("xb") as output:
    plistlib.dump(job, output)
PY
```

既存の設定は上書きしません。設定を確認してから登録します。登録した時点で自動同期が始まります。

```sh
plist="$HOME/Library/LaunchAgents/com.github.kuragarikurage.akapen.sync.plist"
plutil -lint "$plist" && launchctl bootstrap "gui/$(id -u)" "$plist"
```

## 状態の確認と再開

```sh
launchctl print "gui/$(id -u)/com.github.kuragarikurage.akapen.sync"
```

`state = running` でジョブの稼働を確認し、[スキルの状況確認](../SKILL.md#同期状況を確認する) で同期結果を調べます。
通信に失敗したときや競合が起きたときは停止します。
`~/Library/Logs/akapen-sync.log` でエラーを確認し、原因を解消してから再開します。

```sh
launchctl kickstart "gui/$(id -u)/com.github.kuragarikurage.akapen.sync"
```

## 登録を解除する

待機中に次のコマンドでジョブを止めます。

```sh
launchctl bootout "gui/$(id -u)/com.github.kuragarikurage.akapen.sync"
```

次回のログイン時にも起動しないように、設定ファイルを LaunchAgents の外に移します。

```sh
mv -i ~/Library/LaunchAgents/com.github.kuragarikurage.akapen.sync.plist ~/Library/
```

Python やスキルの場所を変更したときは、登録を解除してから作り直してください。
