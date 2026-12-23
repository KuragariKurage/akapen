import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from support import (
    CLAUDE,
    blocks,
    claude,
    invoke,
    isolated_env,
    reports_of,
    request,
    review,
    write_json,
    write_review_candidates,
    write_transcript,
)

from akapen.stats import STATS_FILE


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    env = {**isolated_env(tmp_path), "AKAPEN_RULES": str(tmp_path / "rules.toml")}
    write_rule(env, "旧称")
    write_review_candidates(env)
    return env


def write_rule(env: dict[str, str], label: str) -> None:
    Path(env["AKAPEN_RULES"]).write_text(
        f"[[word]]\nlabel = '{label}'\n"
        'pattern = "旧称"\nsuggestion = "名称"\nhits = ["旧称"]\n',
        encoding="utf-8",
    )


def write_stored_week(env: dict[str, str], now: datetime, label: str) -> Path:
    monday = now.date() - timedelta(days=now.weekday() + 14)
    path = reports_of(env) / STATS_FILE
    write_json(
        path,
        {
            "weeks": {
                monday.isoformat(): {
                    "messages": 3,
                    "characters": 800,
                    "counts": {label: 2},
                    "computed_at": now.isoformat(),
                }
            }
        },
    )
    return path


def test_the_stats_route_serves_the_report_built_from_the_stored_file(
    env: dict[str, str], tmp_path: Path
) -> None:
    # Arrange
    now = datetime.now().astimezone()
    path = write_stored_week(env, now, "旧称")
    candidates = tmp_path / "manual" / "candidates.json"
    write_json(candidates, {"candidates": []})
    cli = invoke(env, "stats", "--now", now.isoformat(), "--json")
    assert cli.returncode == 0, cli.stderr
    original = path.read_bytes()

    # Act
    with review(env, "--path", str(candidates)) as (_, url):
        status, headers, body = request(url, "stats")

    # Assert
    assert status == 200
    assert headers["Content-Type"] == "application/json"
    report = json.loads(body)
    assert report == json.loads(cli.stdout)
    assert report["weeks"][0]["messages"] == 3
    assert report["rules"][0]["rates"] == [25.0]
    assert path.read_bytes() == original


def test_the_stats_route_serves_combined_numbers_with_no_unsplit_weeks(
    env: dict[str, str],
) -> None:
    # Arrange
    now = datetime.now(UTC)
    monday = now.date() - timedelta(days=now.weekday())
    split = (monday - timedelta(weeks=1)).isoformat()
    legacy = (monday - timedelta(weeks=2)).isoformat()
    agents = {
        "claude": {"messages": 2, "characters": 480, "counts": {"旧称": 2}},
        "codex": {"messages": 3, "characters": 320, "counts": {"旧称": 1}},
    }
    write_json(
        reports_of(env) / STATS_FILE,
        {
            "weeks": {
                legacy: {
                    "messages": 1,
                    "characters": 400,
                    "counts": {"旧称": 1},
                    "computed_at": now.isoformat(),
                },
                split: {
                    "messages": 5,
                    "characters": 800,
                    "counts": {"旧称": 3},
                    "agents": agents,
                    "computed_at": now.isoformat(),
                },
            }
        },
    )

    # Act
    with review({**env, "TZ": "UTC"}) as (_, url):
        status, _, body = request(url, "stats")

    # Assert
    assert status == 200
    report = json.loads(body)
    assert report["weeks"] == [
        {"week": legacy, "partial": False, "messages": 1, "characters": 400},
        {"week": split, "partial": False, "messages": 5, "characters": 800},
    ]
    assert report["rules"][0]["counts"] == [1, 3]
    assert report["rules"][0]["rates"] == [25.0, 37.5]
    assert report["unsplit_weeks"] == []


def test_the_stats_route_carries_the_totals(env: dict[str, str]) -> None:
    # Arrange
    now = datetime.now().astimezone()
    write_stored_week(env, now, "旧称")

    # Act
    with review(env) as (_, url):
        status, _, body = request(url, "stats")

    # Assert
    assert status == 200
    assert json.loads(body)["totals"] == [
        {"level": "error", "rates": [25.0]},
        {"level": "warn", "rates": [0.0]},
    ]


def test_the_stats_route_carries_the_left_out_weeks(env: dict[str, str]) -> None:
    # Arrange
    now = datetime.now(UTC)
    monday = now.date() - timedelta(days=now.weekday())
    sparse = (monday - timedelta(weeks=3)).isoformat()
    complete = (monday - timedelta(weeks=2)).isoformat()
    bucket = {
        "messages": 1,
        "characters": 99,
        "counts": {"旧称": 1},
        "computed_at": now.isoformat(),
    }
    write_json(
        reports_of(env) / STATS_FILE,
        {"weeks": {sparse: bucket, complete: {**bucket, "characters": 1000}}},
    )

    # Act
    with review({**env, "TZ": "UTC"}) as (_, url):
        status, _, body = request(url, "stats")

    # Assert
    assert status == 200
    report = json.loads(body)
    assert report["omitted_weeks"] == [sparse]
    assert [week["week"] for week in report["weeks"]] == [complete]


def test_the_stats_route_does_not_read_transcripts(env: dict[str, str]) -> None:
    # Arrange
    transcript = Path(env[CLAUDE]) / "project/chat.jsonl"
    ts = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    write_transcript(transcript, claude("assistant", blocks("旧称です。"), ts))
    path = reports_of(env) / STATS_FILE

    # Act
    with review(env) as (_, url):
        status, _, body = request(url, "stats")

    # Assert
    assert status == 200
    assert json.loads(body) == {
        "weeks": [],
        "omitted_weeks": [],
        "unsplit_weeks": [],
        "totals": [],
        "rules": [],
    }
    assert not path.exists()


def test_the_stats_route_serves_empty_lists_without_a_stored_file(
    env: dict[str, str],
) -> None:
    # Arrange
    path = reports_of(env) / STATS_FILE
    assert not path.exists()

    # Act
    with review(env) as (_, url):
        status, _, body = request(url, "stats")

    # Assert
    assert status == 200
    assert json.loads(body) == {
        "weeks": [],
        "omitted_weeks": [],
        "unsplit_weeks": [],
        "totals": [],
        "rules": [],
    }
    assert not path.exists()


def test_the_page_has_the_trend_view_and_requests_stats(env: dict[str, str]) -> None:
    # Arrange
    with review(env) as (_, url):
        # Act
        status, _, body = request(url)

    # Assert
    assert status == 200
    page = body.decode("utf-8")
    assert 'data-view="stats" aria-pressed="false">検出の推移</button>' in page
    assert 'fetch("stats")' in page


def test_the_page_names_the_left_out_weeks_as_text(env: dict[str, str]) -> None:
    # Arrange
    with review(env) as (_, url):
        # Act
        status, _, body = request(url)

    # Assert
    assert status == 200
    page = body.decode("utf-8")
    note = re.search(r'\.textContent\s*=\s*"返答の少ない週 "[^\n]+ " 件を省略: "', page)
    assert note is not None
    assert note.end() < page.index("* は集計中の週")


def test_the_page_defines_the_chart_colours_series_names_and_trend_column(
    env: dict[str, str],
) -> None:
    # Arrange
    with review(env) as (_, url):
        # Act
        status, _, body = request(url)

    # Assert
    assert status == 200
    page = body.decode("utf-8")
    assert set(re.findall(r"--series-1:\s*(#[0-9a-f]+)", page)) == {
        "#257de0",
        "#338ced",
    }
    assert set(re.findall(r"--series-2:\s*(#[0-9a-f]+)", page)) == {
        "#f47230",
        "#e76624",
    }
    assert "全体の推移（1 万字あたりの件数）" in page
    assert "必須ルールの合計" in page
    assert "推奨ルールの合計" in page
    assert all(
        f'"{heading}"' in page for heading in ("ルール", "推移", "最大", "直近の完了週")
    )
    assert "createElementNS" in page
    assert "innerHTML" not in page


def test_a_label_with_markup_characters_is_served_verbatim_and_set_as_text(
    env: dict[str, str],
) -> None:
    # Arrange
    label = '名前 <候補> | "引用"'
    write_rule(env, label)
    write_stored_week(env, datetime.now().astimezone(), label)

    # Act
    with review(env) as (_, url):
        stats_status, _, body = request(url, "stats")
        page_status, _, page = request(url)

    # Assert
    assert stats_status == page_status == 200
    assert json.loads(body)["rules"][0]["label"] == label
    assert b"innerHTML" not in page
    assert b".textContent" in page
