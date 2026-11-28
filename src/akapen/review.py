"""Serve and update a local weekly wording report."""

import fcntl
import json
import os
import secrets
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socket import SHUT_RD, socket
from tempfile import NamedTemporaryFile
from threading import Event, Lock
from time import monotonic
from typing import Any

PAGE = Path(__file__).with_name("ja_words_review_page.html")
CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "connect-src 'self'; img-src 'self' data:"
)
LOOPBACK = "127.0.0.1"
MAX_BODY_BYTES = 64 * 1024
POLL_INTERVAL = 0.1
SOCKET_TIMEOUT = 5
DEFAULT_IDLE_TIMEOUT = 1800


def reject_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


def read_object(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Expected a regular JSON file at {path}")
    data = json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant)
    if not isinstance(data, dict):
        raise TypeError(f"Expected a JSON object at {path}")
    return data


def atomic_write(path: Path, text: str) -> None:
    temporary = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(text)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_json(path: Path, data: dict[str, Any]) -> None:
    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


@contextmanager
def report_lock(directory: Path) -> Iterator[None]:
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def candidate_entries(report: dict[str, Any]) -> list[dict[str, Any]]:
    entries = report.get("candidates")
    if not isinstance(entries, list) or not all(
        isinstance(item, dict) for item in entries
    ):
        raise TypeError("Expected a list of candidate objects")
    return entries


def with_defaults(item: dict[str, Any]) -> dict[str, Any]:
    return {"decision": None, "status": "open", **item}


def decisions(path: Path) -> list[dict[str, Any]]:
    return [
        with_defaults(item)
        for item in candidate_entries(read_object(path))
        if item.get("decision") == "ban" and item.get("status", "open") != "applied"
    ]


def mark_applied(path: Path, lock_dir: Path, ids: list[str]) -> None:
    requested = set(ids)
    with report_lock(lock_dir):
        report = read_object(path)
        entries = candidate_entries(report)
        unknown = requested.difference(
            item["id"] for item in entries if isinstance(item.get("id"), str)
        )
        if unknown:
            raise ValueError("Unknown candidate ids: " + ", ".join(sorted(unknown)))
        updated = [
            {**item, "status": "applied"}
            if isinstance(item.get("id"), str) and item["id"] in requested
            else item
            for item in entries
        ]
        write_json(path, {**report, "candidates": updated})


def update_decision(
    path: Path, lock_dir: Path, candidate_id: str, decision: str | None
) -> tuple[HTTPStatus, dict[str, Any]]:
    with report_lock(lock_dir):
        report = read_object(path)
        entries = candidate_entries(report)
        for index, item in enumerate(entries):
            if item.get("id") != candidate_id:
                continue
            if item.get("status") == "applied":
                return HTTPStatus.CONFLICT, {}
            updated = {
                **item,
                "decision": decision,
                "decided_at": datetime.now(UTC).isoformat()
                if decision is not None
                else None,
            }
            write_json(
                path,
                {
                    **report,
                    "candidates": [*entries[:index], updated, *entries[index + 1 :]],
                },
            )
            return HTTPStatus.OK, with_defaults(updated)
    return HTTPStatus.NOT_FOUND, {}


class ReviewServer(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, path: Path, lock_dir: Path, page: bytes) -> None:
        self.connections: set[socket] = set()
        self.connections_lock = Lock()
        super().__init__((LOOPBACK, 0), ReviewHandler)
        self.path = path
        self.lock_dir = lock_dir
        self.page = page
        self.route = f"/{secrets.token_urlsafe(24)}/"
        self.authorities = (
            f"{LOOPBACK}:{self.server_port}",
            f"localhost:{self.server_port}",
        )
        self.origins = tuple(f"http://{host}" for host in self.authorities)
        self.finished = Event()
        self.last_request = monotonic()

    def verify_request(self, request: socket, client_address: tuple[str, int]) -> bool:
        request.settimeout(SOCKET_TIMEOUT)
        with self.connections_lock:
            self.connections.add(request)
        return True

    def shutdown_request(self, request: socket) -> None:
        with self.connections_lock:
            self.connections.discard(request)
        super().shutdown_request(request)

    def server_close(self) -> None:
        # Unblock incomplete reads while allowing handlers to finish their responses.
        with self.connections_lock:
            for request in self.connections:
                with suppress(OSError):
                    request.shutdown(SHUT_RD)
        super().server_close()

    def serve_until_finished(self, idle_timeout: float) -> None:
        self.last_request = monotonic()
        while not self.finished.is_set():
            remaining = idle_timeout - (monotonic() - self.last_request)
            if remaining <= 0:
                return
            self.timeout = min(POLL_INTERVAL, remaining)
            self.handle_request()


class ReviewHandler(BaseHTTPRequestHandler):
    server: ReviewServer

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def parse_request(self) -> bool:
        self.server.last_request = monotonic()
        if not super().parse_request():
            return False
        host = self.headers.get_all("Host", [])
        if len(host) != 1 or host[0] not in self.server.authorities:
            self.send_error(HTTPStatus.FORBIDDEN)
            return False
        if (
            self.command not in ("GET", "POST")
            or self.path != self.requestline.split()[1]
        ):
            self.send_error(HTTPStatus.NOT_FOUND)
            return False
        return True

    def respond(self, body: bytes, content_type: str) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if content_type.startswith("text/html"):
            self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        self.wfile.write(body)

    def respond_json(self, data: object) -> None:
        self.respond(json.dumps(data).encode("utf-8"), "application/json")

    def do_GET(self) -> None:
        if self.path == self.server.route:
            self.respond(self.server.page, "text/html; charset=utf-8")
        elif self.path == self.server.route + "candidates":
            try:
                entries = candidate_entries(read_object(self.server.path))
            except (OSError, RecursionError, TypeError, ValueError):
                self.send_error(HTTPStatus.INTERNAL_SERVER_ERROR)
                return
            self.respond_json(
                {
                    "week": self.server.path.parent.name,
                    "candidates": [with_defaults(item) for item in entries],
                }
            )
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def read_body(self) -> bytes | None:
        types = self.headers.get_all("Content-Type", [])
        if len(types) != 1 or self.headers.get_content_type() != "application/json":
            self.send_error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            return None
        origins = self.headers.get_all("Origin", [])
        if origins and (len(origins) != 1 or origins[0] not in self.server.origins):
            self.send_error(HTTPStatus.FORBIDDEN)
            return None
        lengths = self.headers.get_all("Content-Length", ["0"])
        length = lengths[0].strip()
        if (
            len(lengths) != 1
            or not length.isascii()
            or not length.isdecimal()
            or "Transfer-Encoding" in self.headers
        ):
            self.send_error(HTTPStatus.BAD_REQUEST)
            return None
        length = length.lstrip("0") or "0"
        if len(length) > len(str(MAX_BODY_BYTES)) or int(length) > MAX_BODY_BYTES:
            self.send_error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            return None
        size = int(length)
        body = self.rfile.read(size)
        if len(body) != size:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return None
        return body

    def do_POST(self) -> None:
        route = self.server.route
        if self.path not in (route + "decide", route + "done"):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        body = self.read_body()
        if body is None:
            return
        if self.path == route + "done":
            try:
                self.respond_json({})
            finally:
                self.server.finished.set()
            return
        self.decide(body)

    def decide(self, body: bytes) -> None:
        try:
            data = json.loads(body, parse_constant=reject_constant)
        except (RecursionError, ValueError):
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        if (
            not isinstance(data, dict)
            or data.keys() != {"id", "decision"}
            or not isinstance(data["id"], str)
            or data["decision"] not in ("ban", "keep", None)
        ):
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        try:
            status, item = update_decision(
                self.server.path, self.server.lock_dir, data["id"], data["decision"]
            )
        except (OSError, RecursionError, TypeError, ValueError):
            self.send_error(HTTPStatus.INTERNAL_SERVER_ERROR)
            return
        if status == HTTPStatus.OK:
            self.respond_json(item)
        else:
            self.send_error(status)


def review(path: Path, lock_dir: Path, idle_timeout: float, no_open: bool) -> int:
    candidate_entries(read_object(path))
    with ReviewServer(path, lock_dir, PAGE.read_bytes()) as server:
        url = f"http://{server.authorities[0]}{server.route}"
        print(url, flush=True)
        if not no_open:
            with suppress(OSError, subprocess.TimeoutExpired):
                subprocess.run(
                    ["open", url],
                    check=False,
                    timeout=SOCKET_TIMEOUT,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
        server.serve_until_finished(idle_timeout)
    entries = candidate_entries(read_object(path))
    bans = sum(item.get("decision") == "ban" for item in entries)
    keeps = sum(item.get("decision") == "keep" for item in entries)
    undecided = sum(item.get("decision") is None for item in entries)
    print(f"禁止 {bans} / 見送り {keeps} / 未選択 {undecided}")
    return 0
