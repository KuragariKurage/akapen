import json
import os
import select
import shlex
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

import pytest

SCRIPTS = Path(__file__).resolve().parent
REPO = SCRIPTS.parents[1]
SCRIPT = SCRIPTS / "ja_words_weekly.py"
NOW = "2026-11-27T17:00:00+09:00"
RECENT = "2026-11-24T08:00:00Z"
OLDER = "2026-11-17T08:00:00Z"
DAY = "2026-11-27"
REPORT = "JA_WORDS_REPORT_DIR"
CLAUDE = "JA_WORDS_CLAUDE_ROOT"
CODEX = "JA_WORDS_CODEX_ROOT"
OAUTH_TOKEN = "CLAUDE_CODE_OAUTH_TOKEN"
KEYCHAIN_TOKEN = "test-keychain-oauth-token"
JUDGE_MARKER = "<!-- ja-words-judge -->"
NOTICE_COMMAND = (
    'python "$HOME/.claude/hooks/_harness_wrap.py" '
    "--rule-id session.ja_words_notice.v1 --opportunity session.start --timeout-ms 4000 "
    '-- python "$HOME/.claude/scripts/ja_words_weekly.py" notice'
)
CANDIDATES_NOTICE = (
    "未選別の言葉の候補が {count} 件あります。"
    "最初の返答でユーザーに一言知らせ、了承を得てから "
    "python3 ~/.claude/scripts/ja_words_weekly.py review で選別ページを開いてください。"
)
FAILURE_NOTICE = (
    "金曜の言葉のスキャンが失敗しました（{path}）。"
    "最初の返答でユーザーに一言知らせてください。"
    "ログインが切れているときは ja-words-review スキルの"
    "「無人実行のログイン」の手順を案内してください。"
)


def isolated_env(tmp_path: Path) -> dict[str, str]:
    return {
        **{key: value for key, value in os.environ.items() if key != OAUTH_TOKEN},
        REPORT: str(tmp_path / "reports"),
        CLAUDE: str(tmp_path / "projects"),
        CODEX: str(tmp_path / "sessions"),
        "JA_WORDS_HOOK": str(SCRIPTS.parent / "hooks/ja-banned-words.py"),
        "JA_BANNED_WORDS_RULE": str(SCRIPTS.parent / "rules/ja-banned-words.md"),
        "JA_WORDS_SECURITY_BIN": str(fake_security(tmp_path, status=44)),
        "USER": "weekly-test-user",
    }


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_transcript(path: Path, *records: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
        encoding="utf-8",
    )


def claude(
    role: str, content: str | list[dict], ts: str = RECENT, **fields: object
) -> dict:
    return {
        "timestamp": ts,
        "type": role,
        "message": {"role": role, "content": content},
        **fields,
    }


def blocks(text: str) -> list[dict[str, str]]:
    return [{"type": "text", "text": text}]


def codex(role: str, text: str, phase: str | None = None) -> dict:
    # November rollouts identify typed input by user.text and final replies by phase.
    content_type = "input_text" if role == "user" else "output_text"
    payload = {
        "type": "message",
        "role": role,
        "content": [{"type": content_type, "text": text}],
    }
    if phase is not None:
        payload["phase"] = phase
    if role == "user":
        payload["internal_chat_message_metadata_passthrough"] = {
            "content_item_kinds": ["user.text"]
        }
    return {"timestamp": RECENT, "type": "response_item", "payload": payload}


def invoke(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    clock = ("--now", NOW) if args[0] in {"scan", "run"} else ()
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, *clock],
        input='{"hook_event_name":"SessionStart"}' if args[0] == "notice" else "",
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )


def scan(env: dict[str, str], *args: str) -> dict:
    result = invoke(env, "scan", *args)
    assert result.returncode == 0, result.stderr
    path = Path(result.stdout.strip())
    assert path == Path(env[REPORT]) / DAY / "input.json"
    return read_json(path)


def fake_cli(
    tmp_path: Path,
    env: dict[str, str],
    output: str,
    status: int = 0,
    stderr: str = "fake stderr",
) -> dict[str, str]:
    cli = tmp_path / "fake-claude"
    cli.write_text(
        "#!/bin/sh\n"
        f'for arg in "$@"; do printf "%s\\0" "$arg"; done > {shlex.quote(str(tmp_path / "argv"))}\n'
        'test "$1" = -p || exit 2\n'
        'test "$PWD" -ef "$JA_WORDS_REPORT_DIR" || exit 4\n'
        "input=$(cat)\n"
        'case "$input" in *\'"banned"\'*) ;; *) exit 3 ;; esac\n'
        'if [ "${CLAUDE_CODE_OAUTH_TOKEN+x}" ]; then '
        f'printf "%s" "$CLAUDE_CODE_OAUTH_TOKEN" > {shlex.quote(str(tmp_path / "received-token"))}; fi\n'
        f"printf '%s' {shlex.quote(output)}\n"
        f"printf '%s' {shlex.quote(stderr)} >&2\n"
        f"exit {status}\n",
        encoding="utf-8",
    )
    cli.chmod(0o700)
    return {**env, "CLAUDE_BIN": str(cli)}


def fake_security(tmp_path: Path, status: int = 0) -> Path:
    security = tmp_path / "fake-security"
    security.write_text(
        "#!/bin/sh\n"
        f"touch {shlex.quote(str(tmp_path / 'security-called'))}\n"
        'test "$*" = "find-generic-password -s ja-words-weekly -a weekly-test-user -w" || exit 2\n'
        f"printf ' %s \\n' {shlex.quote(KEYCHAIN_TOKEN)}\n"
        f"exit {status}\n",
        encoding="utf-8",
    )
    security.chmod(0o700)
    return security


def notice_context(result: subprocess.CompletedProcess[str]) -> str:
    assert result.returncode == 0, result.stderr
    assert not result.stderr
    payload = json.loads(result.stdout)
    context = payload["hookSpecificOutput"]["additionalContext"]
    hook = {"hookEventName": "SessionStart", "additionalContext": context}
    assert payload == {"hookSpecificOutput": hook}
    return context


def candidate(word: str) -> dict:
    return {
        "word": word,
        "origin": None,
        "meaning": "設定に含まれる項目です。",
        "suggestion": "項目、設定値",
        "kind": "judged",
        "count": 3,
        "examples": ["設定" * 50, "更新", "対象外"],
    }


def write_pending_candidates(reports: Path, *words: str) -> Path:
    path = reports / DAY / "candidates.json"
    candidates = [candidate(word) for word in words]
    write_json(path, {"candidates": candidates})
    write_json(reports / "latest.json", {"path": str(path)})
    return path


def write_review_candidates(
    env: dict[str, str], *items: dict, **fields: object
) -> Path:
    reports = Path(env[REPORT])
    path = reports / DAY / "candidates.json"
    write_json(path, {**fields, "candidates": items})
    write_json(reports / "latest.json", {"path": str(path)})
    return path


@contextmanager
def review(
    env: dict[str, str], *options: str
) -> Iterator[tuple[subprocess.Popen[str], str]]:
    with subprocess.Popen(
        [sys.executable, str(SCRIPT), "review", "--no-open", *options],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as process:
        try:
            assert process.stdout is not None and process.stderr is not None
            ready, _, _ = select.select([process.stdout], [], [], 5)
            assert ready, "The review server did not print a URL"
            url = process.stdout.readline().strip()
            if not url:
                _, error = process.communicate(timeout=5)
                pytest.fail(f"The review server failed to start: {error}")
            assert url.startswith("http://127.0.0.1:") and url.endswith("/")
            yield process, url
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=5)


def request(
    url: str,
    route: str = "",
    *,
    method: str = "GET",
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    opener = build_opener(ProxyHandler({}))
    message = Request(url + route, data=body, headers=headers or {}, method=method)
    try:
        response = opener.open(message, timeout=5)
    except HTTPError as error:
        response = error
    with response:
        return response.code, dict(response.headers.items()), response.read()


def request_with_host(url: str, host: str) -> int:
    target = urlsplit(url)
    connection = HTTPConnection(target.hostname, target.port, timeout=5)
    try:
        connection.request("GET", target.path, headers={"Host": host})
        return connection.getresponse().status
    finally:
        connection.close()


def post(
    url: str, route: str, body: bytes, **headers: str
) -> tuple[int, dict[str, str], bytes]:
    return request(
        url,
        route,
        method="POST",
        body=body,
        headers={"Content-Type": "application/json", **headers},
    )
