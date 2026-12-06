"""The read-only plan command on a real PostgreSQL (A09 part 3.2).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Each test starts from an empty
database to which the REAL migrations are applied (the `migrated` fixture). Data:
- The REAL Flashscore pages in tests/fixtures/flashscore (read only), loaded with the real
  `load_fixtures` (A08b) through `ReplayFetcher` and the real adapter, so nothing reaches the
  network. A test that needs them skips with a reason when a page is absent.
Every test name has `scheduler_plan` in it, so `-k "plan or scheduler"` runs them all.

What the tests prove: the printed rows are the rows of the database (compared with a plain SQL
query and the range rule written out in Python, not with the function under test); a real
not_started kickoff 5 minutes ahead prints "open now"; the database is the same afterwards (row
counts, `xmin`, `updated_at`); an empty database prints the no-matches line; an unreachable
database gives exit code 1 and no secret. The module hashes the samples and migrations before
and after.
"""

import asyncio
import hashlib
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, LiteralString

import psycopg
import pytest

from fanfeed.config.scheduler import load_scheduler_settings
from fanfeed.config.settings import Settings
from fanfeed.db.planning_matches import DEFAULT_PLANNING_SLACK
from fanfeed.db.pool import Database
from fanfeed.domain.enums import Source
from fanfeed.pipeline.load_fixtures import LoadMode, StaticFixturesAccess, load_fixtures
from fanfeed.scheduler.plan_command import COLUMN_WIDTHS, SEPARATOR, main
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

Conn = psycopg.Connection[Any]

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = ROOT / "supabase" / "migrations"
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
KEYS = (PREMIER_LEAGUE_KEY, LA_LIGA_KEY)
LOAD_AT = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
SETTINGS = load_scheduler_settings({})
HARD_CAP = timedelta(seconds=SETTINGS.match_max_duration_seconds)
GRACE = timedelta(seconds=SETTINGS.window_grace_seconds)
LOOKAHEAD = timedelta(seconds=SETTINGS.planning_lookahead_seconds)
LIVE_STATUSES = ("live", "half_time")
TABLE_TITLE = "kickoff (UTC)"
SECRET = "MADE-UP-SECRET-MARKER-7d41"


def hash_folder(folder: Path) -> dict[str, str]:
    if not folder.is_dir():
        return {}
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.iterdir())
        if path.is_file()
    }


@pytest.fixture(scope="module", autouse=True)
def files_unchanged() -> Iterator[None]:
    """Hash the real samples and the migration files before and after this module."""
    before = {"samples": hash_folder(SAMPLES), "migrations": hash_folder(MIGRATIONS_DIR)}
    yield
    after = {"samples": hash_folder(SAMPLES), "migrations": hash_folder(MIGRATIONS_DIR)}
    assert after == before


@pytest.fixture(scope="module", autouse=True)
def clean_up_after_module(test_database_url: str) -> Iterator[None]:
    """Every test starts from an empty database; this empties the rows of the LAST test too."""
    yield
    with psycopg.connect(test_database_url, autocommit=True) as connection:
        if scalar(connection, "SELECT to_regclass('public.source_mappings') IS NOT NULL"):
            connection.execute("DELETE FROM public.source_mappings")
        if scalar(connection, "SELECT to_regclass('public.matches') IS NOT NULL"):
            connection.execute("DELETE FROM public.matches")


def scalar(conn: Conn, query: LiteralString) -> Any:
    row = conn.execute(query).fetchone()
    assert row is not None
    return row[0]


def skip_without_real_pages() -> None:
    for file_name in PAGES.values():
        if not (SAMPLES / file_name).is_file():
            pytest.skip(f"real sample {file_name} is not in tests/fixtures/flashscore")


async def load_real_samples(url: str) -> None:
    """The real A08b load of both leagues from the real pages. `load_fixtures` closes the pool."""
    routes = {
        build_fixtures_url(key): ReplaySelection(file_name=name) for key, name in PAGES.items()
    }
    replay = ReplayFetcher(SAMPLES.parent, Source.FLASHSCORE, routes=routes)
    access = StaticFixturesAccess(FlashscoreFixturesAdapter(replay), replay.aclose)
    database = Database(Settings(database_url=url))
    await database.open()
    result = await load_fixtures(KEYS, database, access, mode=LoadMode.WRITE, now=lambda: LOAD_AT)
    assert result.succeeded is True


def load_samples(url: str) -> None:
    asyncio.run(
        asyncio.wait_for(load_real_samples(url), timeout=120),
        loop_factory=asyncio.SelectorEventLoop,
    )


def snapshot(conn: Conn) -> dict[str, Any]:
    """Row counts, row versions (xmin) and updated_at of every match and mapping."""
    return {
        "matches": conn.execute(
            "SELECT id, xmin::text, updated_at, status, kickoff FROM public.matches ORDER BY id"
        ).fetchall(),
        "mappings": conn.execute(
            "SELECT source, kind, source_id, match_id, xmin::text FROM public.source_mappings "
            "ORDER BY source, kind, source_id"
        ).fetchall(),
    }


def expected_rows(conn: Conn, now: datetime) -> list[tuple[str, str, str, str, str]]:
    """What the table must show, from plain SQL and the range rule written out in Python:
    (kickoff text, home id, away id, status, Flashscore id), in kickoff then id order."""
    ids = {
        match_id: source_id
        for match_id, source_id in conn.execute(
            "SELECT match_id, source_id FROM public.source_mappings "
            "WHERE source = 'flashscore' AND kind = 'match'"
        ).fetchall()
    }
    start = now - HARD_CAP - GRACE - DEFAULT_PLANNING_SLACK
    end = now + LOOKAHEAD
    rows = conn.execute(
        "SELECT id, kickoff, home_team_id, away_team_id, status FROM public.matches"
    ).fetchall()
    chosen = [row for row in rows if start <= row[1] <= end or row[4] in LIVE_STATUSES]
    chosen.sort(key=lambda row: (row[1], row[0].encode("utf-8")))
    return [
        (
            row[1].astimezone(UTC).strftime("%Y-%m-%d %H:%M"),
            row[2],
            row[3],
            row[4],
            ids[row[0]],
        )
        for row in chosen
    ]


def table_lines(out: list[str]) -> list[str]:
    start = next(i for i, line in enumerate(out) if line.startswith(TABLE_TITLE))
    lines: list[str] = []
    for line in out[start + 1 :]:
        if line == "":
            break
        lines.append(line)
    return lines


def row_count(out: list[str]) -> int:
    """The number of table rows (0 when the plan printed the no-matches line)."""
    if not any(line.startswith(TABLE_TITLE) for line in out):
        return 0
    return len(table_lines(out))


def column(line: str, index: int) -> str:
    start = sum(width + len(SEPARATOR) for width in COLUMN_WIDTHS[:index])
    return line[start : start + COLUMN_WIDTHS[index]]


def printed_row(line: str) -> tuple[str, str, str, str, str]:
    teams = column(line, 1)
    return (
        column(line, 0).strip(),
        teams[:10].strip(),
        teams[13:].strip(),
        column(line, 2).strip(),
        column(line, 6).strip(),
    )


def run_command(
    url: str, *argv: str, extra: dict[str, str] | None = None
) -> tuple[int, list[str], list[str]]:
    out: list[str] = []
    err: list[str] = []
    environ = {"DATABASE_URL": url, **(extra or {})}
    code = main(["plan", *argv], environ, out=out.append, err=err.append)
    return code, out, err


def test_scheduler_plan_prints_the_rows_of_the_database_and_changes_nothing(
    migrated: Conn, test_database_url: str
) -> None:
    skip_without_real_pages()
    load_samples(test_database_url)
    before = snapshot(migrated)
    assert len(before["matches"]) == 230  # 110 + 120 real fixtures
    # a real not_started match from the middle of the loaded list
    middle = migrated.execute(
        "SELECT id, kickoff, home_team_id, away_team_id FROM public.matches "
        "WHERE status = 'not_started' ORDER BY kickoff, id "
        "OFFSET (SELECT count(*) / 2 FROM public.matches WHERE status = 'not_started') LIMIT 1"
    ).fetchone()
    assert middle is not None
    kickoff: datetime = middle[1].astimezone(UTC)
    now = kickoff - timedelta(minutes=5)

    code, out, err = run_command(test_database_url, "--now", now.isoformat())

    assert code == 0, err
    assert err == []
    expected = expected_rows(migrated, now)
    assert 0 < len(expected) < 230  # a partial range, taken from the data
    lines = table_lines(out)
    assert [printed_row(line) for line in lines] == expected
    target = [
        line
        for line in lines
        if printed_row(line)[:3] == (kickoff.strftime("%Y-%m-%d %H:%M"), middle[2], middle[3])
    ]
    assert len(target) == 1
    assert column(target[0], 5).strip() == "open now"  # 5 minutes before kickoff: inside the lead
    assert column(target[0], 3).strip() == (kickoff - timedelta(minutes=10)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    assert all(column(line, 6).strip() != "-" for line in lines)  # every real match has its id
    assert f"  matches in the plan: {len(expected)}" in out
    assert out[-1] == "RESULT: OK (read only)"
    # nothing changed: counts, xmin, updated_at of every match and mapping
    assert snapshot(migrated) == before

    # twelve minutes before the same kickoff the same window is still closed
    _, early_out, early_err = run_command(
        test_database_url, "--now", (kickoff - timedelta(minutes=12)).isoformat()
    )
    assert early_err == []
    early = [
        line
        for line in table_lines(early_out)
        if printed_row(line)[:3] == (kickoff.strftime("%Y-%m-%d %H:%M"), middle[2], middle[3])
    ]
    assert len(early) == 1
    assert column(early[0], 5).strip() == "closed"
    assert snapshot(migrated) == before


def test_scheduler_plan_with_hours_reads_a_longer_range(
    migrated: Conn, test_database_url: str
) -> None:
    skip_without_real_pages()
    load_samples(test_database_url)
    before = snapshot(migrated)
    now = datetime(2026, 12, 12, 14, 50, tzinfo=UTC)
    _, short_out, _ = run_command(test_database_url, "--now", now.isoformat(), "--hours", "1")
    _, long_out, _ = run_command(test_database_url, "--now", now.isoformat(), "--hours", "336")
    assert row_count(long_out) > row_count(short_out)
    assert snapshot(migrated) == before


def test_scheduler_plan_on_an_empty_database_prints_the_no_matches_line(
    migrated: Conn, test_database_url: str
) -> None:
    code, out, err = run_command(test_database_url, "--now", "2026-12-12T14:50:00+00:00")
    assert code == 0
    assert err == []
    assert "No matches in the planning range." in out
    assert "  windows open now: 0" in out


def test_scheduler_plan_with_an_unreachable_database_is_exit_code_1_and_hides_the_secret() -> None:
    url = f"postgresql://made_up_user:{SECRET}@127.0.0.1:1/made_up_test"
    short_wait = {"FANFEED_DB_CONNECT_TIMEOUT_SECONDS": "2"}
    code, out, err = run_command(url, "--now", "2026-12-12T14:50:00+00:00", extra=short_wait)
    assert code == 1
    assert out == []
    text = "\n".join(err)
    assert "stopped by an error" in text
    assert SECRET not in text
    assert url not in text
    assert "Traceback" not in text
