"""Exercise the installed skill's guard without network access or a user Gist."""

import fcntl
import os
import subprocess
import sys
from pathlib import Path

import pytest
from support import REPO

SCRIPT = REPO / "skills/akapen-sync/scripts/sync.py"
URL = "https://gist.github.com/" + "a" * 32 + ".git"
RULES = '[[usage]]\nlabel = "書き方"\nsuggestion = "文を短くする"\n'


def git(directory: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=directory, text=True).strip()


@pytest.fixture
def clone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in list(os.environ):
        if name.startswith(("GIT_", "AKAPEN_", "XDG_")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    monkeypatch.setenv("PATH", f"{Path(sys.executable).parent}:{os.environ['PATH']}")
    directory = tmp_path / ".config/akapen/rules-gist"
    directory.mkdir(parents=True)
    git(directory, "init", "-q", "-b", "main")
    for path in ("rules.toml", "../rules.toml", ".git/akapen-base"):
        (directory / path).write_text(RULES)
    git(directory, "add", "rules.toml")
    git(
        directory,
        "-c",
        "user.name=test",
        "-c",
        "user.email=test@example.org",
        "commit",
        "-qm",
        "base",
    )
    git(directory, "remote", "add", "origin", URL)
    git(directory, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(directory, "branch", "--set-upstream-to=origin/main")
    git(directory, "config", "branch.main.pushRemote", "origin")
    git(directory, "config", "akapen.gistURL", URL)
    return directory


def run_sync(
    clone: Path, action: str = "once", *, effect: str = ":", success: bool = False
) -> str:
    # Stand in for the external git-sync executable only.
    tool = clone.parents[2] / ".local/share/git-sync/git-sync"
    tool.parent.mkdir(parents=True, exist_ok=True)
    tool.write_text(
        '#!/bin/sh\nset -eu\ntest "$1" = -s\npwd > "$HOME/called"\n' + effect + "\n"
    )
    tool.chmod(0o700)
    result = subprocess.run(
        [sys.executable, "-I", SCRIPT, action],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == (0 if success else 1), result
    return result.stderr


def test_uses_only_the_gist_even_from_a_worktree(
    clone: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    worktree = Path.home() / "worktree"
    git(clone, "worktree", "add", "-q", "-b", "topic", str(worktree))
    monkeypatch.chdir(worktree)
    monkeypatch.setenv("GIT_DIR", git(worktree, "rev-parse", "--absolute-git-dir"))
    monkeypatch.setenv("GIT_WORK_TREE", str(worktree))
    (worktree / "rules.toml").write_text("unfinished")
    live = clone.parent / "rules.toml"
    live.write_text(RULES + "# local\n")

    run_sync(clone, effect="echo '# remote' >> rules.toml", success=True)

    assert Path((Path.home() / "called").read_text().strip()).samefile(clone)
    assert (worktree / "rules.toml").read_text() == "unfinished"
    assert live.read_text() == RULES + "# local\n# remote\n"


@pytest.mark.parametrize("action", ["watch", "once", "continue"])
def test_exclusive_lock(clone: Path, action: str) -> None:
    lock = os.open(clone, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert "すでに" in run_sync(clone, action)
        assert not (Path.home() / "called").exists()
    finally:
        os.close(lock)


@pytest.mark.parametrize("change", ["push-url", "extra-file", "symlink", "invalid"])
def test_rejects_unsafe_sync_before_calling_git_sync(clone: Path, change: str) -> None:
    live = clone.parent / "rules.toml"
    if change == "push-url":
        git(clone, "remote", "set-url", "--push", "origin", URL.replace("aaaa", "bbbb"))
    elif change == "extra-file":
        (clone / "config.toml").touch()
        git(clone, "add", "config.toml")
    elif change == "symlink":
        live.unlink()
        live.symlink_to(clone / "rules.toml")
    else:
        live.write_text("[bad")

    run_sync(clone)

    assert not (Path.home() / "called").exists()


@pytest.mark.parametrize(
    "effect", ["echo '<<<<<<< HEAD' > rules.toml; exit 1", "echo '[bad' > rules.toml"]
)
def test_keeps_live_rules_on_conflict_or_invalid_download(
    clone: Path, effect: str
) -> None:
    run_sync(clone, effect=effect)

    assert (clone.parent / "rules.toml").read_text() == RULES
    assert (clone / "rules.toml").read_text() != RULES


def test_does_not_overwrite_concurrent_edits_even_on_retry(clone: Path) -> None:
    run_sync(
        clone, effect="echo '# remote' >> rules.toml\necho '# local' >> ../rules.toml"
    )
    assert "両方" in run_sync(clone)

    assert (clone.parent / "rules.toml").read_text() == RULES + "# local\n"
    assert (clone / "rules.toml").read_text() == RULES + "# remote\n"
