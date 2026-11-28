import json
import shutil
import tomllib
from pathlib import Path

from support import TEMPLATE_RULES, run_hook

DOC = "/docs/akapen-rules.md"
PROMPT_PAYLOAD = json.dumps({"prompt": "こんにちは"})


def template_rules(directory: Path) -> Path:
    return Path(shutil.copyfile(TEMPLATE_RULES, directory / "rules.toml"))


def prompt_context(rules: Path, doc: str | None) -> str:
    output = json.loads(run_hook("prompt", PROMPT_PAYLOAD, rules, doc=doc))
    return output["hookSpecificOutput"]["additionalContext"]


def word_list(context: str) -> str:
    return context.splitlines()[0].split(": ", 1)[1]


def test_prompt_reminder_mentions_the_doc_only_when_doc_is_given(
    tmp_path: Path,
) -> None:
    # Arrange
    rules = template_rules(tmp_path)

    # Act
    with_doc = prompt_context(rules, DOC)
    without_doc = prompt_context(rules, None)

    # Assert
    assert DOC in with_doc.splitlines()[0]
    assert DOC not in without_doc
    assert word_list(with_doc) == word_list(without_doc)
    assert with_doc.splitlines()[1:] == without_doc.splitlines()[1:]


def test_post_edit_block_reason_mentions_the_doc_and_the_suggestion(
    tmp_path: Path,
) -> None:
    # Arrange
    rules = template_rules(tmp_path)
    words = tomllib.loads(TEMPLATE_RULES.read_text(encoding="utf-8"))["word"]
    entry = next(item for item in words if item.get("hits"))
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": "docs/guide.md", "content": entry["hits"][0]},
    }

    # Act
    output = json.loads(run_hook("post-edit", json.dumps(payload), rules, doc=DOC))

    # Assert
    assert output["decision"] == "block"
    assert DOC in output["reason"]
    assert f" → {entry['suggestion']}" in output["reason"]
