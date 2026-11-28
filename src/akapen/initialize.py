"""Copy the packaged rules template to the user's rules file."""

import sys
from pathlib import Path

from akapen.templates import rules_template


def init_rules(path: Path, force: bool) -> int:
    if path.exists() and not force:
        print(
            f"akapen init: {path} はすでにあります。"
            "テンプレートで上書きするときは --force を付けて実行してください。",
            file=sys.stderr,
        )
        return 1
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(rules_template(), encoding="utf-8")
    except OSError as error:
        print(f"akapen init: {path} に書き込めません: {error}", file=sys.stderr)
        return 1
    print(path)
    return 0
