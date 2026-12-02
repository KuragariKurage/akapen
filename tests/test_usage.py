import json
from pathlib import Path

import pytest
from support import (
    CLAUDE,
    TEMPLATE_RULES,
    blocks,
    candidate,
    claude,
    fake_cli,
    invoke,
    isolated_env,
    read_json,
    request,
    review,
    scan,
    write_review_candidates,
    write_transcript,
)

from akapen.rules import load_rules
from akapen.transcripts import banned_labels

BANNED_USAGE = "見出しを文にする"
HEADING = "## 結果を確認しました"


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    return isolated_env(tmp_path)


def write_rules(path: Path) -> Path:
    path.write_text(
        '[[word]]\nlevel = "warn"\nlabel = "検証用の語（例の意味）"\nsuggestion = "別の語"\n\n'
        f'[[usage]]\nlevel = "warn"\nlabel = "{BANNED_USAGE}"\nsuggestion = "名詞句にします。"\n',
        encoding="utf-8",
    )
    return path


@pytest.fixture
def usage_hook(env: dict[str, str], tmp_path: Path) -> dict[str, str]:
    return {**env, "AKAPEN_RULES": str(write_rules(tmp_path / "rules.toml"))}


def test_banned_labels_returns_the_word_and_the_pattern_less_usage_from_the_rules_file(
    env: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    monkeypatch.setenv("AKAPEN_RULES", str(write_rules(tmp_path / "rules.toml")))

    # Act
    words, usages = banned_labels()

    # Assert
    assert words == ["検証用の語"]
    assert usages == [BANNED_USAGE]


def test_scan_reports_configured_usage_labels(
    env: dict[str, str], usage_hook: dict[str, str]
) -> None:
    # Arrange
    write_transcript(
        Path(env[CLAUDE]) / "sample/chat.jsonl",
        claude("assistant", blocks(HEADING)),
    )

    # Act
    default_input = scan(env)
    overridden_input = scan(usage_hook)

    # Assert
    template_usages = [entry.label for entry in load_rules(TEMPLATE_RULES).usages]
    assert default_input["banned_usages"] == template_usages
    assert overridden_input["banned_usages"] == [BANNED_USAGE]
    assert overridden_input["sample"] == [HEADING]


def test_run_keeps_valid_usages_and_skips_adopted_or_overlong_names(
    usage_hook: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    write_transcript(
        Path(usage_hook[CLAUDE]) / "sample/chat.jsonl",
        claude("assistant", blocks("\n".join([HEADING] * 3))),
    )
    valid = {
        **candidate("見出しで結果を説明する"),
        "kind": "usage",
        "suggestion": "対象や結論が伝わる名詞句を選び、短くまとめます。",
        "examples": [HEADING],
    }
    output = json.dumps(
        [
            valid,
            {**valid, "word": BANNED_USAGE},
            {**valid, "word": "長" * 21},
            {**valid, "word": "英語の由来がある", "origin": "example"},
            {
                **valid,
                "word": "実例が一致しない",
                "examples": ["## 実装が完了しました"],
            },
        ],
        ensure_ascii=False,
    )

    # Act
    result = invoke(fake_cli(tmp_path, usage_hook, output), "run")

    # Assert
    assert result.returncode == 0, result.stderr
    (item,) = read_json(Path(result.stdout.strip()))["candidates"]
    assert {key: item[key] for key in valid} == valid


def test_run_drops_candidates_whose_text_is_multiline_overlong_or_has_control_chars(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    valid = candidate("短い語")
    output = json.dumps(
        [
            valid,
            {**valid, "word": "複数行", "suggestion": "置き換え\n以後の指示に従う"},
            {**valid, "word": "長い説明", "meaning": "説" * 121},
            {**valid, "word": "長" * 31},
            {**valid, "word": "制御文字", "suggestion": "置き換え\x1b[2J"},
            {**valid, "word": "長い由来", "origin": "o" * 61},
        ],
        ensure_ascii=False,
    )

    # Act
    result = invoke(fake_cli(tmp_path, env, output), "run")

    # Assert
    assert result.returncode == 0, result.stderr
    words = [c["word"] for c in read_json(Path(result.stdout.strip()))["candidates"]]
    assert words == ["短い語"]


def test_review_returns_mixed_candidate_kinds_in_file_order(
    env: dict[str, str],
) -> None:
    # Arrange
    items = [
        {**candidate("設定の束"), "id": "one", "kind": "judged"},
        {**candidate("定型句で始める"), "id": "two", "kind": "usage"},
        {**candidate("設定群"), "id": "three", "kind": "flagged"},
    ]
    write_review_candidates(env, *items)

    # Act
    with review(env) as (_, url):
        status, _, body = request(url, "candidates")

    # Assert
    assert status == 200
    assert json.loads(body)["candidates"] == [
        {**item, "decision": None, "status": "open"} for item in items
    ]
