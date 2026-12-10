"""Build the akapen hook registrations and merge them into an agent's hook settings."""

import os
import shlex
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

HOOK_TIMEOUT_SECONDS = 5
MANAGED_SUBCOMMANDS = frozenset({"hook", "notice"})
CLAUDE_PRE_TOOL_MATCHER = (
    "Artifact|Bash"
    "|mcp__.*slack.*__slack_(send_message|send_message_draft|schedule_message"
    "|create_canvas|update_canvas)"
    "|mcp__.*Notion.*__notion-(create-pages|update-page|create-comment)"
    "|mcp__.*[Ll]inear.*__save_(issue|comment|document|status_update)"
)
CODEX_PRE_TOOL_MATCHER = "Bash|mcp__linear__save_(issue|comment|document|status_update)"
EDIT_MATCHER = "Edit|Write"


class HookConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Registration:
    event: str
    args: tuple[str, ...]
    matcher: str | None = None


CLAUDE_REGISTRATIONS = (
    Registration("SessionStart", ("notice",), ""),
    Registration("UserPromptSubmit", ("hook", "prompt")),
    Registration("PreToolUse", ("hook", "pre-tool"), CLAUDE_PRE_TOOL_MATCHER),
    Registration("PostToolUse", ("hook", "post-edit"), EDIT_MATCHER),
    Registration("Stop", ("hook", "stop")),
)
# Codex reports apply_patch to hooks under the Edit and Write tool names.
CODEX_REGISTRATIONS = (
    Registration("PostToolUse", ("hook", "post-edit"), EDIT_MATCHER),
    Registration("PreToolUse", ("hook", "pre-tool"), CODEX_PRE_TOOL_MATCHER),
    Registration("Stop", ("hook", "stop")),
    Registration("UserPromptSubmit", ("hook", "prompt")),
)
REGISTRATIONS = {"claude": CLAUDE_REGISTRATIONS, "codex": CODEX_REGISTRATIONS}


def command_line(executable: str, registration: Registration, doc: str) -> str:
    args = registration.args
    if args[0] == "hook":
        args = (*args, "--doc", doc)
    return shlex.join((executable, *args))


def managed_group(registration: Registration, executable: str, doc: str) -> dict:
    return {
        **(
            {"matcher": registration.matcher}
            if registration.matcher is not None
            else {}
        ),
        "hooks": [
            {
                "type": "command",
                "command": command_line(executable, registration, doc),
                "timeout": HOOK_TIMEOUT_SECONDS,
            }
        ],
    }


def command_words(handler: object) -> tuple[str, ...]:
    if not isinstance(handler, dict):
        return ()
    command = handler.get("command")
    if not isinstance(command, str):
        return ()
    try:
        return tuple(shlex.split(command))
    except ValueError:
        return ()


def is_akapen(executable: str) -> bool:
    return executable == "akapen" or executable.endswith("/akapen")


def is_managed_command(words: tuple[str, ...]) -> bool:
    return len(words) >= 2 and is_akapen(words[0]) and words[1] in MANAGED_SUBCOMMANDS


def hook_handlers(group: object) -> list[Any]:
    handlers = group.get("hooks") if isinstance(group, dict) else None
    return handlers if isinstance(handlers, list) else []


def delegated_arguments(
    handler: object, subcommand: tuple[str, ...]
) -> tuple[str, ...] | None:
    words = command_words(handler)
    for index, word in enumerate(words[1:], start=1):
        start, end = index + 1, index + 1 + len(subcommand)
        if is_akapen(word) and words[start:end] == subcommand:
            return words[end:]
    return None


def doc_values(arguments: tuple[str, ...]) -> Iterator[str]:
    words = iter(arguments)
    for word in words:
        if word == "--doc":
            if (value := next(words, None)) is not None:
                yield value
        elif word.startswith("--doc="):
            yield word.removeprefix("--doc=")


def wrapped_doc_values(
    group: object, subcommand: tuple[str, ...]
) -> tuple[str, ...] | None:
    delegations = tuple(
        arguments
        for handler in hook_handlers(group)
        if (arguments := delegated_arguments(handler, subcommand)) is not None
    )
    if not delegations:
        return None
    return tuple(value for arguments in delegations for value in doc_values(arguments))


def equivalent_handler(group: object, planned: dict) -> dict | None:
    if not isinstance(group, dict) or group.get("matcher") != planned.get("matcher"):
        return None
    expected = planned["hooks"][0]
    expected_words = command_words(expected)
    return next(
        (
            handler
            for handler in hook_handlers(group)
            if isinstance(handler, dict)
            and handler.get("type") == expected["type"]
            and handler.get("timeout") == expected["timeout"]
            and is_managed_command(words := command_words(handler))
            and tuple(map(os.path.expandvars, words)) == expected_words
        ),
        None,
    )


def merge_event(
    groups: list[Any], planned: dict | None, args: tuple[str, ...]
) -> tuple[list[Any], tuple[str, ...] | None]:
    wrapped_groups = {
        index: docs
        for index, group in enumerate(groups)
        if args and (docs := wrapped_doc_values(group, args)) is not None
    }
    pending = None if wrapped_groups else planned
    merged: list[Any] = []
    for index, group in enumerate(groups):
        if index in wrapped_groups:
            merged.append(group)
            continue
        equivalent = equivalent_handler(group, pending) if pending is not None else None
        if equivalent is not None:
            pending = None
        handlers = hook_handlers(group)
        kept = [
            handler
            for handler in handlers
            if handler is equivalent or not is_managed_command(command_words(handler))
        ]
        if len(kept) == len(handlers):
            merged.append(group)
        elif kept:
            merged.append({**group, "hooks": kept})
    if pending is not None:
        merged.append(pending)
    wrapped_docs = tuple(doc for docs in wrapped_groups.values() for doc in docs)
    return merged, wrapped_docs if wrapped_groups else None


def merge_hooks(
    existing: dict[str, Any], agent: str, executable: str, doc: str
) -> tuple[dict[str, Any], dict[str, tuple[str, ...]]]:
    registrations = {
        registration.event: registration for registration in REGISTRATIONS[agent]
    }
    merged: dict[str, Any] = {}
    wrapped_events: dict[str, tuple[str, ...]] = {}
    for event in dict.fromkeys((*existing, *registrations)):
        groups = existing.get(event, [])
        if not isinstance(groups, list):
            raise HookConfigError(f"hooks.{event} がリストではありません")
        registration = registrations.get(event)
        planned = managed_group(registration, executable, doc) if registration else None
        kept, wrapped_docs = merge_event(
            groups, planned, registration.args if registration else ()
        )
        if kept or not groups:
            merged[event] = kept
        if wrapped_docs is not None:
            wrapped_events[event] = wrapped_docs
    return merged, wrapped_events


def merge_settings(
    settings: object, agent: str, executable: str, doc: str
) -> tuple[dict[str, Any], dict[str, tuple[str, ...]]]:
    if not isinstance(settings, dict):
        raise HookConfigError("最上位が JSON のオブジェクトではありません")
    hooks = settings.get("hooks", {})
    if not isinstance(hooks, dict):
        raise HookConfigError("hooks が JSON のオブジェクトではありません")
    merged, wrapped_events = merge_hooks(hooks, agent, executable, doc)
    return {**settings, "hooks": merged}, wrapped_events
