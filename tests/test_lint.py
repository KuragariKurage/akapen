import json
import subprocess
from pathlib import Path

import pytest
from support import AKAPEN

ZERO_SUMMARY = "error 0 件、warn 0 件\n"


@pytest.fixture
def rules(tmp_path: Path) -> Path:
    path = tmp_path / "rules.toml"
    path.write_text(
        """
[[word]]
label = "入口"
pattern = "入口"
suggestion = "エンドポイント"
hits = ["入口を追加する。"]

[[usage]]
label = "推測"
level = "warn"
pattern = "と思われる"
suggestion = "未確認の点を書く"
hits = ["間に合うと思われる。"]

[[usage]]
label = "長い項目"
check = "list-item-sentences"
threshold = 2
suggestion = "項目を分ける"
reason_pattern = "条件"
reason_suggestion = "条件を別の項目にする"
hits = ["- 予定を決める。条件を確認する。"]
""",
        encoding="utf-8",
    )
    return path


def document(tmp_path: Path, text: str, name: str = "draft.txt") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def run_lint(
    rules: Path, *args: str | Path, stdin: str = ""
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*AKAPEN, "lint", "--rules", str(rules), *map(str, args)],
        input=stdin,
        encoding="utf-8",
        capture_output=True,
        check=False,
        timeout=10,
    )


def test_lint_prints_the_report_line_and_exits_1_for_an_error_rule(
    tmp_path: Path, rules: Path
) -> None:
    # Arrange
    path = document(tmp_path, "入口を追加する。")

    # Act
    result = run_lint(rules, path)

    # Assert
    assert result.returncode == 1
    assert result.stderr == ""
    assert result.stdout == (
        f"{path}:1 [error] 「入口」: 入口を追加する。 → エンドポイント\n"
        "error 1 件、warn 0 件\n"
    )


def test_lint_prints_warn_reports_and_exits_0_by_default(
    tmp_path: Path, rules: Path
) -> None:
    # Arrange
    path = document(tmp_path, "間に合うと思われる。")

    # Act
    result = run_lint(rules, path)

    # Assert
    assert result.returncode == 0
    assert result.stderr == ""
    assert result.stdout == (
        f"{path}:1 [warn] 「と思われる」: 間に合うと思われる。 → 未確認の点を書く\n"
        "error 0 件、warn 1 件\n"
    )


def test_lint_exits_1_for_warn_reports_with_fail_on_warn(
    tmp_path: Path, rules: Path
) -> None:
    # Arrange
    path = document(tmp_path, "間に合うと思われる。")

    # Act
    result = run_lint(rules, "--fail-on", "warn", path)

    # Assert
    assert result.returncode == 1
    assert result.stderr == ""
    assert result.stdout == (
        f"{path}:1 [warn] 「と思われる」: 間に合うと思われる。 → 未確認の点を書く\n"
        "error 0 件、warn 1 件\n"
    )


def test_lint_prints_only_the_zero_summary_for_clean_text(
    tmp_path: Path, rules: Path
) -> None:
    # Arrange
    path = document(tmp_path, "予定を決める。")

    # Act
    result = run_lint(rules, path)

    # Assert
    assert result.returncode == 0
    assert result.stderr == ""
    assert result.stdout == ZERO_SUMMARY


@pytest.mark.parametrize("paths", [(), ("-",)])
def test_lint_reads_standard_input_and_shows_a_dash_as_the_path(
    rules: Path, paths: tuple[str, ...]
) -> None:
    # Arrange
    text = "入口を追加する。"

    # Act
    result = run_lint(rules, *paths, stdin=text)

    # Assert
    assert result.returncode == 1
    assert result.stderr == ""
    assert result.stdout == (
        "-:1 [error] 「入口」: 入口を追加する。 → エンドポイント\n"
        "error 1 件、warn 0 件\n"
    )


def test_lint_groups_reports_by_file_in_argument_order(
    tmp_path: Path, rules: Path
) -> None:
    # Arrange
    first = document(tmp_path, "入口を追加する。\n間に合うと思われる。", "z.txt")
    second = document(tmp_path, "入口を追加する。", "a.txt")

    # Act
    result = run_lint(rules, first, second)

    # Assert
    assert result.returncode == 1
    assert result.stderr == ""
    assert result.stdout == (
        f"{first}:1 [error] 「入口」: 入口を追加する。 → エンドポイント\n"
        f"{first}:2 [warn] 「と思われる」: 間に合うと思われる。 → 未確認の点を書く\n"
        f"{second}:1 [error] 「入口」: 入口を追加する。 → エンドポイント\n"
        "error 2 件、warn 1 件\n"
    )


def test_lint_json_prints_one_object_with_reports_and_counts(
    tmp_path: Path, rules: Path
) -> None:
    # Arrange
    path = document(tmp_path, "入口を追加する。\n間に合うと思われる。")

    # Act
    result = run_lint(rules, "--json", path)

    # Assert
    assert result.returncode == 1
    assert result.stderr == ""
    assert "入口" in result.stdout
    assert json.loads(result.stdout) == {
        "reports": [
            {
                "path": str(path),
                "line": 1,
                "level": "error",
                "label": "入口",
                "matched": "入口",
                "excerpt": "入口を追加する。",
                "advice": "エンドポイント",
            },
            {
                "path": str(path),
                "line": 2,
                "level": "warn",
                "label": "推測",
                "matched": "と思われる",
                "excerpt": "間に合うと思われる。",
                "advice": "未確認の点を書く",
            },
        ],
        "counts": {"error": 1, "warn": 1},
    }


def test_lint_ignores_a_banned_word_in_a_code_span_or_a_quoted_line(
    tmp_path: Path, rules: Path
) -> None:
    # Arrange
    path = document(tmp_path, "名前は `入口` です。\n> 入口を追加する。")

    # Act
    result = run_lint(rules, path)

    # Assert
    assert result.returncode == 0
    assert result.stderr == ""
    assert result.stdout == ZERO_SUMMARY


def test_lint_exits_2_with_a_reason_for_a_missing_file(
    tmp_path: Path, rules: Path
) -> None:
    # Arrange
    existing = document(tmp_path, "入口を追加する。")
    missing = tmp_path / "missing.txt"

    # Act
    result = run_lint(rules, existing, missing)

    # Assert
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("akapen lint: ")
    assert f"No such file or directory: '{missing}'" in result.stderr
    assert len(result.stderr.splitlines()) == 1


def test_lint_exits_2_with_a_reason_when_the_rules_do_not_load(
    tmp_path: Path,
) -> None:
    # Arrange
    invalid_rules = document(tmp_path, "[[word]", "rules.toml")

    # Act
    result = run_lint(invalid_rules, stdin="入口を追加する。")

    # Assert
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith(f"akapen lint: invalid TOML in {invalid_rules}: ")
    assert len(result.stderr.splitlines()) == 1


def test_lint_shows_the_reason_suggestion_when_the_reason_pattern_matches(
    tmp_path: Path, rules: Path
) -> None:
    # Arrange
    path = document(
        tmp_path, "- 予定を決める。条件を確認する。\n\n- 案を聞く。日程を決める。"
    )

    # Act
    result = run_lint(rules, path)

    # Assert
    assert result.returncode == 1
    assert result.stderr == ""
    assert result.stdout == (
        f"{path}:1 [error] 「2 文」: 予定を決める。条件を確認する。 → 条件を別の項目にする\n"
        f"{path}:3 [error] 「2 文」: 案を聞く。日程を決める。 → 項目を分ける\n"
        "error 2 件、warn 0 件\n"
    )


@pytest.mark.parametrize("directory", [True, False], ids=["directory", "invalid-utf8"])
def test_lint_exits_2_for_a_directory_or_a_file_that_is_not_utf8(
    tmp_path: Path, rules: Path, directory: bool
) -> None:
    # Arrange
    path = tmp_path / "input"
    if directory:
        path.mkdir()
    else:
        path.write_bytes(b"\xff")

    # Act
    result = run_lint(rules, path)

    # Assert
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("akapen lint: ")
    assert str(path) in result.stderr
    assert ("Is a directory" if directory else "invalid start byte") in result.stderr
    assert len(result.stderr.splitlines()) == 1


@pytest.mark.parametrize("use_stdin", [False, True], ids=["file", "stdin"])
def test_lint_prints_the_zero_summary_for_empty_input(
    tmp_path: Path, rules: Path, use_stdin: bool
) -> None:
    # Arrange
    paths = () if use_stdin else (document(tmp_path, ""),)

    # Act
    result = run_lint(rules, *paths)

    # Assert
    assert result.returncode == 0
    assert result.stderr == ""
    assert result.stdout == ZERO_SUMMARY


def test_lint_reports_a_70_character_sentence_at_warn_under_both_length_rules(
    tmp_path: Path,
) -> None:
    # Arrange
    warn_example = "確" * 70
    path = document(tmp_path, f"{warn_example}。")
    rules = document(
        tmp_path,
        '[[usage]]\nlabel = "Long sentence"\ncheck = "sentence-length"\n'
        'threshold = 100\nsuggestion = "Split the sentence"\n'
        f'hits = ["{"認" * 100}。"]\n'
        '[[usage]]\nlabel = "Advisory length"\ncheck = "sentence-length"\nlevel = "warn"\n'
        'threshold = 60\nsuggestion = "Review the sentence"\n'
        f'hits = ["{warn_example}。"]\n',
        "rules.toml",
    )

    # Act
    result = run_lint(rules, path)

    # Assert
    assert result.returncode == 0
    assert result.stderr == ""
    assert result.stdout == (
        f"{path}:1 [warn] 「70 字」: {warn_example[:40]} → Review the sentence\n"
        "error 0 件、warn 1 件\n"
    )
