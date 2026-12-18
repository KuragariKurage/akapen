"""Run git-sync only in the dedicated Gist clone. Keep rebase out of live rules."""

import argparse
import fcntl
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

CONFIG = Path.home() / ".config/akapen"
LIVE = CONFIG / "rules.toml"
REPO = CONFIG / "rules-gist"
COPY = REPO / "rules.toml"
BASE = REPO / ".git/akapen-base"
GIT_SYNC = Path.home() / ".local/share/git-sync/git-sync"


def git(*args: str) -> str:
    return subprocess.check_output(
        ["git", *args], cwd=REPO, text=True, stderr=subprocess.PIPE
    ).strip()


def verify_repo() -> None:
    if (
        REPO.is_symlink()
        or (REPO / ".git").is_symlink()
        or not (REPO / ".git").is_dir()
    ):
        sys.exit("rules-gist に専用の clone が必要です。")
    if Path(git("rev-parse", "--show-toplevel")) != REPO.resolve():
        sys.exit("rules-gist がリポジトリのルートではありません。")
    url = git("config", "--local", "--get", "akapen.gistURL")
    if not re.fullmatch(
        r"(https://gist\.github\.com/|git@gist\.github\.com:)[0-9a-f]+(\.git)?", url
    ):
        sys.exit("初回設定の Gist URL を確認してください。")
    if (
        git("remote", "get-url", "--all", "origin") != url
        or git("remote", "get-url", "--push", "--all", "origin") != url
    ):
        sys.exit("送受信先が初回設定の Gist と異なります。")
    if (
        set(git("ls-files").splitlines()) != {"rules.toml"}
        or git("ls-tree", "--name-only", "HEAD") != "rules.toml"
    ):
        sys.exit("rules.toml だけを追跡してください。")
    if any(
        p.is_symlink() or not p.is_file() for p in (LIVE, COPY, BASE)
    ) or LIVE.samefile(COPY):
        sys.exit(
            "初回設定を確認してください。ルールと同期用のコピーは別の通常ファイルにします。"
        )


def write(path: Path, data: bytes) -> None:
    tmp = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(data)
        tmp.replace(path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def check(path: Path) -> None:
    subprocess.run(
        ["akapen", "check", "--rules", path], cwd=REPO, check=True, capture_output=True
    )


def sync(lock: int) -> None:
    branch = git("branch", "--show-current")
    if not branch or git("rev-parse", "--abbrev-ref", "@{u}") != f"origin/{branch}":
        sys.exit("追跡先と rebase の状態を確認してください。")
    if git("config", "--get", f"branch.{branch}.pushRemote") != "origin":
        sys.exit("pushRemote は origin に設定してください。")
    if git("ls-files", "--others", "--exclude-standard"):
        sys.exit("追跡していないファイルを確認してください。")

    local, staged, base = (p.read_bytes() for p in (LIVE, COPY, BASE))
    if local != staged:
        if staged == base:
            check(LIVE)
            write(COPY, local)
        elif local != base:
            sys.exit("両方のファイルに変更があります。内容を確認して統合してください。")
    check(COPY)
    # Remember the local input even if git-sync stops halfway through a rebase.
    if local != base:
        write(BASE, local)
    subprocess.run(
        [GIT_SYNC, "-s"], cwd=REPO, pass_fds=(lock,), check=True, capture_output=True
    )
    verify_repo()
    received = COPY.read_bytes()
    check(COPY)
    if LIVE.read_bytes() != local or COPY.read_bytes() != received:
        sys.exit("同期中にルールが編集されました。変更を確認してください。")
    if received != local:
        write(LIVE, received)
        write(BASE, received)
    print("同期が完了しました。", flush=True)


def resume_rebase() -> None:
    if not any(
        (REPO / ".git" / name).is_dir() for name in ("rebase-merge", "rebase-apply")
    ):
        sys.exit("rebase 中ではありません。")
    check(COPY)
    git("add", "--", "rules.toml")
    os.environ["GIT_EDITOR"] = "true"
    git("rebase", "--continue")
    check(COPY)


def run(action: str, lock: int) -> None:
    verify_repo()
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        if action != "status":
            sys.exit("すでに同期処理が動いています。")
        print("同期処理が動いています。前回の取得結果と比較します。")
    else:
        if action == "status":
            git("fetch", "--quiet", "origin")

    if action == "status":
        print(git("--no-optional-locks", "status", "--short", "--branch"))
        if LIVE.read_bytes() != COPY.read_bytes():
            print("使用中のルールと同期用のコピーに差があります。")
    elif action == "continue":
        resume_rebase()
    else:
        sync(lock)
        while action == "watch":
            time.sleep(60)
            verify_repo()
            sync(lock)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["once", "watch", "status", "continue"])
    action = parser.parse_args().action
    xdg = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    config = Path(os.environ.get("AKAPEN_CONFIG_DIR") or xdg / "akapen")
    rules = Path(os.environ.get("AKAPEN_RULES") or config / "rules.toml")
    if rules.expanduser().absolute() != LIVE:
        sys.exit("既定の rules.toml と使用中のルールの場所が異なります。")
    # A calling worktree or Git hook can override cwd via Git's environment.
    for name in git("rev-parse", "--local-env-vars").splitlines():
        os.environ.pop(name, None)
    os.environ["GIT_TERMINAL_PROMPT"] = "0"
    lock = os.open(REPO, os.O_RDONLY | os.O_DIRECTORY)
    try:
        run(action, lock)
    finally:
        os.close(lock)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(
            f"{Path(error.cmd[0]).name} が失敗しました。同期状況を確認してください。"
        )
    except OSError as error:
        sys.exit(str(error))
