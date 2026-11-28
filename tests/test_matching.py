import importlib.util
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from types import ModuleType

import pytest

CLAUDE_DIR = Path(__file__).resolve().parents[1]
HOOK_PATH = CLAUDE_DIR / "hooks" / "ja-banned-words.py"
LOADER_PATH = CLAUDE_DIR / "hooks" / "ja_rules.py"
RULES_PATH = CLAUDE_DIR.parent / "dot_config" / "akapen" / "rules.toml"
USAGE_LABEL = "見出しを文にする"
USAGE_PATTERN = "^#{1,6} .+ました$"
USAGE_RULES_TOML = (
    f"[[usage]]\nlabel = \"{USAGE_LABEL}\"\npattern = '{USAGE_PATTERN}'\n"
    'suggestion = "名詞句にします。"\nhits = ["## 結果を確認しました"]\n'
)


def load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def hook() -> ModuleType:
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("AKAPEN_RULES", str(RULES_PATH))
        return load_module("ja_banned_words", HOOK_PATH)


@pytest.fixture(scope="module")
def loader() -> ModuleType:
    return load_module("ja_rules_under_test", LOADER_PATH)


def rule_examples(key: str) -> list[tuple[str, str]]:
    data = tomllib.loads(RULES_PATH.read_text(encoding="utf-8"))
    return [
        (entry["label"], sentence)
        for kind in ("word", "usage")
        for entry in data.get(kind, [])
        if "pattern" in entry
        for sentence in entry.get(key, [])
    ]


@pytest.mark.parametrize(("label", "sentence"), rule_examples("hits"))
def test_every_hits_example_is_reported_with_its_label(
    hook: ModuleType, label: str, sentence: str
) -> None:
    # Arrange
    text = sentence

    # Act
    hits = hook.find_hits(text)

    # Assert
    assert [hit.label for hit in hits] == [label]


@pytest.mark.parametrize(("label", "sentence"), rule_examples("misses"))
def test_every_misses_example_is_not_reported_with_its_label(
    hook: ModuleType, label: str, sentence: str
) -> None:
    # Arrange
    text = sentence

    # Act
    hits = hook.find_hits(text)

    # Assert
    assert label not in [hit.label for hit in hits]


@pytest.mark.parametrize(
    "text",
    [
        "Use `版`.",
        "Use ``a ` 版``.",
        "Use ``a\n版``.",
        "```markdown\n版\n```",
        "~~~~md\n~~~\n版\n~~~~",
        "   > 版",
        "Docs: https://example.com/版",
        "参照先はhttps://example.com/版",
        "Docs: https://example.com/path(版)",
        "Docs: https://example.com/?tags[]=版",
        "[Docs](https://example.com/版)",
        "<https://example.com/版>",
    ],
)
def test_ignores_markdown_code_quotes_and_urls(hook: ModuleType, text: str) -> None:
    # Arrange
    markdown = text

    # Act
    hits = hook.find_hits(markdown)

    # Assert
    assert hits == []


def test_reports_no_hits_in_empty_text(hook: ModuleType) -> None:
    # Arrange
    text = ""

    # Act
    hits = hook.find_hits(text)

    # Assert
    assert hits == []


def test_reports_all_hits_in_source_order_with_line_numbers(hook: ModuleType) -> None:
    # Arrange
    text = "版と関所\n> 床\n" + "a" * 55 + "テストが落ちる"

    # Act
    hits = hook.find_hits(text)

    # Assert
    assert [(hit.line, hit.matched) for hit in hits] == [
        (1, "版"),
        (1, "関所"),
        (3, "落ち"),
    ]
    assert hits[0].excerpt == "版と関所"
    assert len(hits[2].excerpt) <= 40 and "落ち" in hits[2].excerpt


def test_an_exclusion_only_suppresses_the_match_it_overlaps(hook: ModuleType) -> None:
    # Arrange
    text = "新版の出版"

    # Act
    hits = hook.find_hits(text)

    # Assert
    assert [hit.matched for hit in hits] == ["版"]


def test_ignores_hidden_html_content_and_reports_visible_text(hook: ModuleType) -> None:
    # Arrange
    html = (
        '<SCRIPT>const x = "`版";</SCRIPT><style>.版{}</style>\n'
        '<pre><code>版</code>版</pre><code title="a>b">版</code>\n'
        '<p title="ここ > 版">clean</p>'
    )

    # Act
    hidden = hook.find_hits(html)
    visible = hook.find_hits(html + "<p>新版</p>")

    # Assert
    assert hidden == []
    assert [(hit.line, hit.matched) for hit in visible] == [(3, "版")]


def test_ignores_nested_html_and_still_scans_the_following_text(
    hook: ModuleType,
) -> None:
    # Arrange
    html = (
        '<pre><!-- </pre> --><script>const x = "</pre>";</script>'
        "<code><code>版</code>床</code>網</pre><p>関所</p>"
    )

    # Act
    hits = hook.find_hits(html)

    # Assert
    assert [hit.matched for hit in hits] == ["関所"]


def test_escaped_backticks_do_not_hide_visible_text(hook: ModuleType) -> None:
    # Arrange
    markdown = r"\`版\`"

    # Act
    hits = hook.find_hits(markdown)

    # Assert
    assert [hit.matched for hit in hits] == ["版"]


def test_inline_code_at_the_start_of_a_line_keeps_following_text_visible(
    hook: ModuleType,
) -> None:
    # Arrange
    markdown = "```網``` と 版\n関所"

    # Act
    hits = hook.find_hits(markdown)

    # Assert
    assert [(hit.line, hit.matched) for hit in hits] == [(1, "版"), (2, "関所")]


STANDALONE_RULES_TOML = """
[[word]]
label = "区切り"
pattern = "単位"
filter = "standalone-noun"
suggestion = "まとまり"
hits = ["判定の単位を変える"]
"""


@pytest.mark.parametrize(
    ("text", "reported"),
    [
        ("判定の単位を変える", True),
        ("単位で比べる", True),
        ("ファイル  単位を指定する。", True),
        ("、単位を指定する。", True),
        ("ステップ単位で", False),
        ("ファイル 単位で", False),
        ("𠮷単位で", False),
        ("A単位で", False),
        ("ー単位で", False),
        ("ﾌｧｲﾙ単位で", False),
        ("単位は ms です", False),
        ("時間の単位", False),
        ("単位は（秒）", False),
        ("単位はピクセルです", False),
    ],
)
def test_standalone_noun_filter_keeps_unit_compound_and_measurement_results(
    hook: ModuleType, loader: ModuleType, tmp_path: Path, text: str, reported: bool
) -> None:
    # Arrange
    path = tmp_path / "rules.toml"
    path.write_text(STANDALONE_RULES_TOML, encoding="utf-8")
    rule_set = loader.load_rules(path)

    # Act
    hits = hook.find_hits(text, rules=rule_set.words, usage_rules=())

    # Assert
    assert [hit.label for hit in hits] == (["区切り"] if reported else [])


def test_hook_loaded_by_file_location_from_another_directory_reads_rules_from_the_toml(
    tmp_path: Path,
) -> None:
    # Arrange
    rules = tmp_path / "rules.toml"
    rules.write_text(
        '[[word]]\nlabel = "検証語"\npattern = "検証語"\nsuggestion = "別の語"\n'
        'hits = ["検証語を使う"]\n',
        encoding="utf-8",
    )
    driver = (
        "import importlib.util, json, sys\n"
        "spec = importlib.util.spec_from_file_location('_hook', sys.argv[1])\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "print(json.dumps([rule.label for rule in module.RULES]))"
    )

    # Act
    result = subprocess.run(
        [sys.executable, "-I", "-c", driver, str(HOOK_PATH)],
        capture_output=True,
        check=False,
        text=True,
        encoding="utf-8",
        cwd=tmp_path,
        env={**os.environ, "AKAPEN_RULES": str(rules)},
        timeout=5,
    )

    # Assert
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == ["検証語"]


def test_usage_rules_match_visible_headings_without_matching_normal_lines(
    hook: ModuleType, loader: ModuleType, tmp_path: Path
) -> None:
    # Arrange
    path = tmp_path / "rules.toml"
    path.write_text(USAGE_RULES_TOML, encoding="utf-8")
    usage_rules = loader.load_rules(path).usages
    heading = "## 結果を確認しました"
    normal = "結果を確認しました"
    text = f"{heading}\n{normal}\n> {heading}\n```md\n{heading}\n```"

    # Act
    hits = hook.find_hits(text, rules=(), usage_rules=usage_rules)

    # Assert
    assert [(hit.line, hit.label) for hit in hits] == [(1, USAGE_LABEL)]


def run_usage_hook(mode: str, payload: dict[str, str], rules: Path) -> str:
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
    assert result.returncode == 0 and not result.stderr, result.stderr
    return result.stdout


def test_stop_reminds_once_using_the_usage_label_instead_of_the_matched_heading(
    tmp_path: Path,
) -> None:
    # Arrange
    path = tmp_path / "rules.toml"
    path.write_text(USAGE_RULES_TOML, encoding="utf-8")
    session = {"session_id": "usage-session"}

    # Act
    stopped = run_usage_hook(
        "stop",
        {
            **session,
            "last_assistant_message": "## 結果を確認しました\n## 手順を見直しました",
        },
        path,
    )
    prompted = json.loads(run_usage_hook("prompt", session, path))
    prompted_again = json.loads(run_usage_hook("prompt", session, path))

    # Assert
    context = prompted["hookSpecificOutput"]["additionalContext"].splitlines()
    assert not stopped
    assert len(context) == 3 and context[2].endswith(
        f"`{USAGE_LABEL}` → 名詞句にします。"
    )
    assert "結果を確認しました" not in context[2]
    assert (
        prompted_again["hookSpecificOutput"]["additionalContext"].splitlines()
        == context[:2]
    )
