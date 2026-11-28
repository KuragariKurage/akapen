"""Build the akapen hook registrations and merge them into an agent's hook settings."""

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


def managed_groups(agent: str, executable: str, doc: str) -> dict[str, dict]:
    return {
        registration.event: {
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
        for registration in REGISTRATIONS[agent]
    }


def is_managed_handler(handler: object) -> bool:
    if not isinstance(handler, dict):
        return False
    command = handler.get("command")
    if not isinstance(command, str):
        return False
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    return (
        len(words) >= 2
        and (words[0] == "akapen" or words[0].endswith("/akapen"))
        and words[1] in MANAGED_SUBCOMMANDS
    )


def unmanaged_groups(groups: list[Any]) -> Iterator[Any]:
    for group in groups:
        handlers = group.get("hooks") if isinstance(group, dict) else None
        if not isinstance(handlers, list):
            yield group
            continue
        kept = [handler for handler in handlers if not is_managed_handler(handler)]
        if len(kept) == len(handlers):
            yield group
        elif kept:
            yield {**group, "hooks": kept}


def merge_hooks(existing: dict[str, Any], managed: dict[str, dict]) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for event, groups in existing.items():
        if not isinstance(groups, list):
            raise HookConfigError(f"hooks.{event} がリストではありません")
        kept = list(unmanaged_groups(groups))
        group = managed.get(event)
        if group is not None:
            merged[event] = [*kept, group]
        elif kept or not groups:
            merged[event] = kept
    additions = {event: [group] for event, group in managed.items()}
    return {**merged, **{e: g for e, g in additions.items() if e not in merged}}


def merge_settings(settings: object, managed: dict[str, dict]) -> dict[str, Any]:
    if not isinstance(settings, dict):
        raise HookConfigError("最上位が JSON のオブジェクトではありません")
    hooks = settings.get("hooks", {})
    if not isinstance(hooks, dict):
        raise HookConfigError("hooks が JSON のオブジェクトではありません")
    return {**settings, "hooks": merge_hooks(hooks, managed)}
