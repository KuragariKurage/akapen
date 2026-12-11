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

REPO = Path(__file__).resolve().parents[1]
TEMPLATE_RULES = REPO / "src/akapen/data/templates/rules.toml"
TEMPLATE_MARKDOWN = REPO / "src/akapen/data/templates/ja-banned-words.md"
AKAPEN = (sys.executable, "-m", "akapen")
NOW = "2026-11-27T17:00:00+09:00"
RECENT = "2026-11-24T08:00:00Z"
OLDER = "2026-11-17T08:00:00Z"
DAY = "2026-11-27"
RUN = "2026-11-27T170000"
STATE = "AKAPEN_STATE_DIR"
CLAUDE = "AKAPEN_CLAUDE_PROJECTS"
CODEX = "AKAPEN_CODEX_SESSIONS"
CLAUDE_BIN = "AKAPEN_CLAUDE_BIN"
OAUTH_TOKEN = "CLAUDE_CODE_OAUTH_TOKEN"
KEYCHAIN_TOKEN = "test-keychain-oauth-token"
JUDGE_MARKER = "<!-- ja-words-judge -->"
CANDIDATES_NOTICE = (
    "未選別の言葉の候補が {count} 件あります。"
    "最初の返答でユーザーに一言知らせ、了承を得てから "
    "akapen review で選別ページを開いてください。"
)
FAILURE_NOTICE = (
    "言葉の週次スキャンが失敗しました（{path}）。"
    "最初の返答でユーザーに一言知らせてください。"
    "ログインが切れているときは akapen-review スキルの"
    "references/scheduling.md にある「無人実行のログイン」の手順を案内してください。"
    "akapen run を手動で実行すると再試行できることも伝えてください。"
)


def isolated_env(tmp_path: Path) -> dict[str, str]:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    inherited = {
        key: value
        for key, value in os.environ.items()
        if key != OAUTH_TOKEN and not key.startswith(("AKAPEN_", "XDG_"))
    }
    return {
        **inherited,
        "HOME": str(home),
        STATE: str(tmp_path / "state"),
        CLAUDE: str(tmp_path / "projects"),
        CODEX: str(tmp_path / "sessions"),
        "AKAPEN_RULES": str(TEMPLATE_RULES),
        "AKAPEN_SESSION_DIR": str(tmp_path / "hook-sessions"),
        "AKAPEN_SECURITY_BIN": str(fake_security(tmp_path, status=44)),
        "USER": "weekly-test-user",
    }


def reports_of(env: dict[str, str]) -> Path:
    return Path(env[STATE]) / "reports"


def run_hook(
    mode: str,
    stdin: str,
    rules: Path,
    session_dir: Path | None = None,
    doc: str | None = None,
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> str:
    result = subprocess.run(
        [*AKAPEN, "hook", mode, *(("--doc", doc) if doc else ())],
        input=stdin,
        capture_output=True,
        check=False,
        text=True,
        encoding="utf-8",
        env={
            **os.environ,
            "AKAPEN_RULES": str(rules),
            "AKAPEN_SESSION_DIR": str(session_dir or rules.parent / "state"),
            **(env or {}),
        },
        cwd=cwd or rules.parent,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    return result.stdout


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


def invoke(
    env: dict[str, str], *args: str, now: str = NOW
) -> subprocess.CompletedProcess[str]:
    clock = ("--now", now) if args[0] in {"scan", "run"} else ()
    return subprocess.run(
        [*AKAPEN, *args, *clock],
        input='{"hook_event_name":"SessionStart"}' if args[0] == "notice" else "",
        env=env,
        cwd=env["HOME"],
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )


def scan(env: dict[str, str], *args: str) -> dict:
    result = invoke(env, "scan", *args)
    assert result.returncode == 0, result.stderr
    path = Path(result.stdout.strip())
    assert path.parent.parent == reports_of(env) and path.name == "input.json"
    assert path.parent.name.startswith(RUN)
    return read_json(path)


def write_fake_claude(
    cli: Path, tmp_path: Path, output: str, status: int = 0, stderr: str = "fake stderr"
) -> Path:
    cli.parent.mkdir(parents=True, exist_ok=True)
    cli.write_text(
        "#!/bin/sh\n"
        f"printf 'called\\n' >> {shlex.quote(str(tmp_path / 'judge-calls'))}\n"
        f'for arg in "$@"; do printf "%s\\0" "$arg"; done > {shlex.quote(str(tmp_path / "argv"))}\n'
        'test "$1" = -p || exit 2\n'
        'test "$PWD" -ef "$AKAPEN_STATE_DIR/reports" || exit 4\n'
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
    return cli


def fake_cli(
    tmp_path: Path,
    env: dict[str, str],
    output: str,
    status: int = 0,
    stderr: str = "fake stderr",
) -> dict[str, str]:
    cli = write_fake_claude(tmp_path / "fake-claude", tmp_path, output, status, stderr)
    return {**env, CLAUDE_BIN: str(cli)}


def fake_security(tmp_path: Path, status: int = 0) -> Path:
    security = tmp_path / "fake-security"
    security.write_text(
        "#!/bin/sh\n"
        f"touch {shlex.quote(str(tmp_path / 'security-called'))}\n"
        'test "$*" = "find-generic-password -s akapen -a weekly-test-user -w" || exit 2\n'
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
        "lane": "preference",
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
    reports = reports_of(env)
    path = reports / DAY / "candidates.json"
    write_json(path, {**fields, "candidates": items})
    write_json(reports / "latest.json", {"path": str(path)})
    return path


@contextmanager
def review(
    env: dict[str, str], *options: str
) -> Iterator[tuple[subprocess.Popen[str], str]]:
    with subprocess.Popen(
        [*AKAPEN, "review", "--no-open", *options],
        env=env,
        cwd=env["HOME"],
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
