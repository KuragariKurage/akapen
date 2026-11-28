import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

CLAUDE_DIR = Path(__file__).resolve().parents[1]
HOOK_PATH = CLAUDE_DIR / "hooks" / "ja-banned-words.py"
LOADER_PATH = CLAUDE_DIR / "hooks" / "ja_rules.py"
RENDER_PATH = CLAUDE_DIR / "scripts" / "ja_rules_render.py"
RULES_PATH = CLAUDE_DIR.parent / "dot_config" / "akapen" / "rules.toml"
MARKDOWN_PATH = CLAUDE_DIR / "rules" / "ja-banned-words.md"
USAGE_REMINDER = "次の書き方をしない: "
HOOK_MODES = ("prompt", "post-edit", "pre-tool", "stop")
MARKDOWN_TEMPLATE = (
    "# Title\n\nIntro line.\n\n"
    "<!-- generated:words -->\n| old |\n<!-- /generated:words -->\n\n"
    "Middle prose.\n\n"
    "<!-- generated:usages -->\n<!-- /generated:usages -->\n\n"
    "Closing prose.\n"
)
WORD_ENTRY = (
    '[[word]]\nlabel = "版"\npattern = "版"\nsuggestion = "バージョン"\n'
    'hits = ["新版"]\n'
)
PATTERNLESS_USAGE = '[[usage]]\nlabel = "定型句で始める"\nsuggestion = "要点から書く"\n'


@pytest.fixture(scope="module")
def loader() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ja_rules_loader_test", LOADER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def write_rules(directory: Path, content: str) -> Path:
    path = directory / "rules.toml"
    path.write_text(content, encoding="utf-8")
    return path


def run_hook(mode: str, payload: object, rules: Path) -> str:
    result = subprocess.run(
        [sys.executable, str(HOOK_PATH), mode],
        input=json.dumps(payload),
        capture_output=True,
        check=False,
        text=True,
        encoding="utf-8",
        env={
            **os.environ,
            "AKAPEN_RULES": str(rules),
            "JA_BANNED_WORDS_STATE_DIR": str(rules.parent / "state"),
        },
        timeout=5,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    return result.stdout


def run_render(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(RENDER_PATH), *args],
        capture_output=True,
        check=False,
        text=True,
        encoding="utf-8",
        timeout=10,
    )


def render_into(directory: Path, rules: Path, markdown: str) -> str:
    path = directory / "rules.md"
    path.write_text(markdown, encoding="utf-8")
    result = run_render("--rules", str(rules), "--markdown", str(path))
    assert result.returncode == 0, result.stderr
    return path.read_text(encoding="utf-8")


def test_the_real_rules_file_loads_without_validation_errors(
    loader: ModuleType,
) -> None:
    # Arrange
    path = RULES_PATH

    # Act
    rule_set = loader.load_rules(path)

    # Assert
    assert len(rule_set.words) > 0 and len(rule_set.usages) > 0
    assert all(entry.suggestion for entry in rule_set.all)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (
            WORD_ENTRY + '[[usage]]\nlabel = "版"\nsuggestion = "別"\n',
            "duplicate label '版'",
        ),
        (
            (
                '[[word]]\nlabel = "壊れた"\npattern = "(壊れ"\nsuggestion = "x"\n'
                'hits = ["壊れ"]\n'
            ),
            "pattern does not compile",
        ),
        (
            (
                '[[word]]\nlabel = "語"\npattern = "語"\nfilter = "noun"\n'
                'suggestion = "x"\nhits = ["語"]\n'
            ),
            "unknown filter 'noun'",
        ),
        (
            '[[usage]]\nlabel = "書き方"\nsuggestion = "x"\nhits = ["例"]\n',
            "'hits' requires 'pattern'",
        ),
        (
            '[[word]]\nlabel = "語"\npattern = "語"\nsuggestion = "x"\nhits = []\n',
            "'pattern' requires at least one 'hits' example",
        ),
        (
            '[[word]]\nlabel = "語"\nsuggestion = "x"\nnote = "extra"\n',
            "unknown key(s) note",
        ),
    ],
    ids=[
        "duplicate_label_across_word_and_usage",
        "regex_that_does_not_compile",
        "unknown_filter_name",
        "hits_without_pattern",
        "pattern_with_empty_hits",
        "unknown_key_in_an_entry",
    ],
)
def test_loader_rejects_invalid_rules_with_a_validation_error(
    loader: ModuleType, tmp_path: Path, content: str, message: str
) -> None:
    # Arrange
    path = write_rules(tmp_path, content)

    # Act
    with pytest.raises(loader.RulesError) as raised:
        loader.load_rules(path)

    # Assert
    assert message in str(raised.value)


def test_empty_rules_file_loads_to_zero_rules_and_prompt_still_succeeds(
    loader: ModuleType, tmp_path: Path
) -> None:
    # Arrange
    path = write_rules(tmp_path, "")

    # Act
    rule_set = loader.load_rules(path)
    stdout = run_hook("prompt", {}, path)

    # Assert
    assert rule_set.all == ()
    context = json.loads(stdout)["hookSpecificOutput"]["additionalContext"]
    assert context.splitlines() == [context]


@pytest.mark.parametrize("mode", HOOK_MODES)
@pytest.mark.parametrize("content", [None, "[[word]\nbroken"], ids=["missing", "bad"])
def test_hook_prints_nothing_when_the_rules_file_is_missing_or_invalid(
    tmp_path: Path, mode: str, content: str | None
) -> None:
    # Arrange
    path = tmp_path / "rules.toml"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    payload = {
        "session_id": "session-1",
        "last_assistant_message": "新版",
        "tool_name": "Write",
        "tool_input": {"file_path": "a.md", "content": "新版"},
    }

    # Act
    stdout = run_hook(mode, payload, path)

    # Assert
    assert stdout == ""


def test_usage_without_pattern_is_listed_and_rendered_but_never_reported(
    tmp_path: Path,
) -> None:
    # Arrange
    rules = write_rules(tmp_path, WORD_ENTRY + PATTERNLESS_USAGE)
    edit = {
        "tool_name": "Write",
        "tool_input": {"file_path": "a.md", "content": "定型句で始める"},
    }

    # Act
    prompt = json.loads(run_hook("prompt", {}, rules))
    edited = run_hook("post-edit", edit, rules)
    markdown = render_into(tmp_path, rules, MARKDOWN_TEMPLATE)

    # Assert
    context = prompt["hookSpecificOutput"]["additionalContext"].splitlines()
    assert context[1] == USAGE_REMINDER + "定型句で始める"
    assert edited == ""
    assert "| 定型句で始める | 要点から書く |" in markdown


def test_suggestion_with_a_pipe_is_escaped_in_markdown_and_plain_in_the_reason(
    tmp_path: Path,
) -> None:
    # Arrange
    rules = write_rules(
        tmp_path,
        '[[word]]\nlabel = "版"\npattern = "版"\nsuggestion = "A | B"\n'
        'hits = ["新版"]\n',
    )
    payload = {"tool_name": "Bash", "tool_input": {"command": "gh pr create -b 新版"}}

    # Act
    markdown = render_into(tmp_path, rules, MARKDOWN_TEMPLATE)
    output = json.loads(run_hook("pre-tool", payload, rules))

    # Assert
    assert "| 版 | A \\| B |" in markdown
    reason = output["hookSpecificOutput"]["permissionDecisionReason"]
    assert reason.splitlines()[1].endswith(" → A | B")


def test_render_check_passes_on_the_committed_markdown() -> None:
    # Arrange
    args = ("--check", "--rules", str(RULES_PATH), "--markdown", str(MARKDOWN_PATH))

    # Act
    result = run_render(*args)

    # Assert
    assert result.returncode == 0, result.stderr


def test_render_check_fails_without_writing_after_a_suggestion_changes(
    tmp_path: Path,
) -> None:
    # Arrange
    markdown = Path(shutil.copyfile(MARKDOWN_PATH, tmp_path / "rules.md"))
    original = markdown.read_text(encoding="utf-8")
    rules = RULES_PATH.read_text(encoding="utf-8")
    changed = rules.replace(
        'suggestion = "ゲート、必須チェック"', 'suggestion = "ゲート"'
    )
    assert changed != rules
    changed_rules = write_rules(tmp_path, changed)

    # Act
    result = run_render(
        "--check", "--rules", str(changed_rules), "--markdown", str(markdown)
    )

    # Assert
    assert result.returncode == 1
    assert markdown.read_text(encoding="utf-8") == original


def test_render_leaves_prose_outside_the_markers_unchanged(tmp_path: Path) -> None:
    # Arrange
    rules = write_rules(tmp_path, WORD_ENTRY + PATTERNLESS_USAGE)

    # Act
    rendered = render_into(tmp_path, rules, MARKDOWN_TEMPLATE)

    # Assert
    before, _, rest = rendered.partition("<!-- generated:words -->\n")
    _, _, middle_and_after = rest.partition("<!-- /generated:words -->")
    middle, _, usage_rest = middle_and_after.partition("<!-- generated:usages -->\n")
    _, _, after = usage_rest.partition("<!-- /generated:usages -->")
    assert before == "# Title\n\nIntro line.\n\n"
    assert middle == "\n\nMiddle prose.\n\n"
    assert after == "\n\nClosing prose.\n"
    assert "| old |" not in rendered
