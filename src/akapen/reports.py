"""Read and update the weekly candidate reports on disk."""

import fcntl
import json
import os
import re
from collections.abc import Generator, Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

ACCEPTED_LEVELS = {"ban": "error", "warn": "warn"}
STATE_FILE = "state.json"


def reject_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


def read_object(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Expected a regular JSON file at {path}")
    data = json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant)
    if not isinstance(data, dict):
        raise TypeError(f"Expected a JSON object at {path}")
    return data


def read_scan_state(reports: Path) -> dict[str, Any]:
    path = reports / STATE_FILE
    return read_object(path) if path.exists() else {}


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
def report_lock(directory: Path) -> Generator[None]:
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


def run_order(name: str) -> tuple[str, int]:
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", name):
        return name, 1
    match = re.fullmatch(r"(.+)-([0-9]+)", name)
    return (match[1], int(match[2])) if match else (name, 1)


def run_candidates(reports: Path) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    paths = sorted(
        reports.glob("*/candidates.json"), key=lambda path: run_order(path.parent.name)
    )
    for path in paths:
        try:
            entries = candidate_entries(read_object(path))
        except (OSError, RecursionError, TypeError, ValueError):
            continue
        yield path.parent.name, entries


def kept_candidates(reports: Path) -> Iterator[dict[str, Any]]:
    for _, entries in run_candidates(reports):
        try:
            kept = [item for item in entries if item.get("decision") == "keep"]
            for item in kept:
                word = item.get("word")
                if not isinstance(word, str) or not isinstance(item.get("id"), str):
                    raise TypeError("Expected a word and id for each kept candidate")
                # JSON can decode escaped surrogates that cannot go in the UTF-8 input.
                word.encode("utf-8")
        except (TypeError, ValueError):
            continue
        yield from kept


def kept_lists(kept: Iterable[dict[str, Any]]) -> dict[str, list[str]]:
    words: set[str] = set()
    usages: set[str] = set()
    for item in kept:
        word = item.get("word")
        if isinstance(word, str):
            (usages if item.get("kind") == "usage" else words).add(word)
    return {"kept": sorted(words), "kept_usages": sorted(usages)}


def with_defaults(item: dict[str, Any]) -> dict[str, Any]:
    return {"decision": None, "status": "open", **item}


def decisions(path: Path) -> list[dict[str, Any]]:
    return [
        {**with_defaults(item), "level": ACCEPTED_LEVELS[decision]}
        for item in candidate_entries(read_object(path))
        if isinstance(decision := item.get("decision"), str)
        and decision in ACCEPTED_LEVELS
        and item.get("status", "open") != "applied"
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


def latest_candidate_path(reports: Path) -> Path:
    path = read_object(reports / "latest.json").get("path")
    if not isinstance(path, str) or not path.strip():
        raise ValueError("No candidate path in latest.json")
    return Path(path)
