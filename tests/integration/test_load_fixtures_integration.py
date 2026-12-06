"""`load_fixtures` on a real PostgreSQL (A08b part 2).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Each test starts from an empty
database to which the REAL migrations are applied (the `migrated` fixture). Data, each marked:
- The REAL Flashscore pages in tests/fixtures/flashscore (read only), served by `ReplayFetcher`
  through the real `FlashscoreFixturesAdapter`, so nothing reaches the network. A test that needs
  them skips with a reason when a page is absent.
- The REAL seed (league ids, teams, aliases), loaded by the real migrations. The matcher and the
  lookups come from the database, as they do in a real run.
- Anything MADE UP is named so: the forced source failure of the isolation test.

`load_fixtures` closes the pool it is given, so every run here builds its own `Database`. Every
test name has `load` in it, so `-k "load"` runs them all.
"""

import asyncio
import hashlib
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, LiteralString

import psycopg
import pytest

from fanfeed.config.settings import Settings
from fanfeed.db.pool import Database
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import DatabaseError, SourceBlockedError
from fanfeed.pipeline.load_fixtures import (
    LeagueStatus,
    LoadMode,
    LoadResult,
    StaticFixturesAccess,
    load_fixtures,
)
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

Conn = psycopg.Connection[Any]
Scenario = Callable[[str], Awaitable[None]]

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = ROOT / "supabase" / "migrations"
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
KEYS = (PREMIER_LEAGUE_KEY, LA_LIGA_KEY)
# The numbers that the A08b part 1 integration test expects for the same two real pages.
EXPECTED_FIXTURES = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}
FIRST_RUN_AT = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
SECOND_RUN_AT = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)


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


def scalar(conn: Conn, query: LiteralString, params: tuple[Any, ...] = ()) -> Any:
    row = conn.execute(query, params).fetchone()
    assert row is not None
    return row[0]


def skip_without_real_pages() -> None:
    for file_name in PAGES.values():
        if not (SAMPLES / file_name).is_file():
            pytest.skip(f"real sample {file_name} is not in tests/fixtures/flashscore")


@pytest.fixture
def run_async(migrated: Conn, test_database_url: str) -> Callable[[Scenario], None]:
    """Run an async scenario on a selector event loop (the driver needs it on Windows)."""

    def run(scenario: Scenario) -> None:
        async def main() -> None:
            async with asyncio.timeout(120):
                await scenario(test_database_url)

        asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)

    return run


class FailingLeagueAdapter:
    """MADE UP failure injection: raises a typed source error for some leagues and otherwise
    passes the call to the real adapter (which reads the real sample)."""

    def __init__(self, inner: FlashscoreFixturesAdapter, fail_for: frozenset[str]) -> None:
        self._inner = inner
        self._fail_for = fail_for
        self.calls: list[str | None] = []

    @property
    def source(self) -> Source:
        return Source.FLASHSCORE

    async def fetch_fixtures(self, league_key: str | None = None) -> ParseResult[FixtureRecord]:
        self.calls.append(league_key)
        if league_key in self._fail_for:
            raise SourceBlockedError(Source.FLASHSCORE, "made-up block for the test", status=403)
        return await self._inner.fetch_fixtures(league_key)


def replay_access(
    fail_for: frozenset[str] = frozenset(),
) -> tuple[StaticFixturesAccess, ReplayFetcher, FailingLeagueAdapter]:
    """The real adapter on a `ReplayFetcher` over the real pages: no network is possible."""
    routes = {
        build_fixtures_url(key): ReplaySelection(file_name=name) for key, name in PAGES.items()
    }
    replay = ReplayFetcher(SAMPLES.parent, Source.FLASHSCORE, routes=routes)
    adapter = FailingLeagueAdapter(FlashscoreFixturesAdapter(replay), fail_for)
    return StaticFixturesAccess(adapter, replay.aclose), replay, adapter


async def load(
    url: str,
    mode: LoadMode,
    at: datetime,
    *,
    fail_for: frozenset[str] = frozenset(),
) -> tuple[LoadResult, Database, ReplayFetcher]:
    """One `load_fixtures` run on its own pool (the function closes it)."""
    database = Database(Settings(database_url=url))
    await database.open()
    access, replay, _adapter = replay_access(fail_for)
    result = await load_fixtures(KEYS, database, access, mode=mode, now=lambda: at)
    return result, database, replay


def match_rows(conn: Conn) -> list[tuple[Any, ...]]:
    """Every match with its row version (xmin) and updated_at."""
    return conn.execute(
        "SELECT id, league_id, kickoff, status, home_score, away_score, updated_at, xmin::text "
        "FROM public.matches ORDER BY id"
    ).fetchall()


def mapping_rows(conn: Conn) -> list[tuple[Any, ...]]:
    """Every mapping with its row version (xmin): a rewritten row would differ."""
    return conn.execute(
        "SELECT source, kind, source_id, match_id, xmin::text "
        "FROM public.source_mappings ORDER BY source, kind, source_id"
    ).fetchall()


def stored_summary(conn: Conn, league_id: str) -> tuple[int, datetime | None, datetime | None]:
    row = conn.execute(
        "SELECT count(*), min(kickoff), max(kickoff) FROM public.matches WHERE league_id = %s",
        (league_id,),
    ).fetchone()
    assert row is not None
    first = row[1].astimezone(UTC) if row[1] is not None else None
    last = row[2].astimezone(UTC) if row[2] is not None else None
    return (row[0], first, last)


def assert_summaries_match_database(result: LoadResult, conn: Conn) -> None:
    assert [summary.league_id for summary in result.summaries] == list(KEYS)
    for summary in result.summaries:
        expected = stored_summary(conn, summary.league_id)
        assert (summary.matches, summary.earliest_kickoff, summary.latest_kickoff) == expected


def test_load_real_samples_in_write_mode_then_a_second_identical_run_changes_nothing(
    migrated: Conn, run_async: Callable[[Scenario], None]
) -> None:
    skip_without_real_pages()
    seen: dict[str, Any] = {}

    async def scenario(url: str) -> None:
        first, first_db, first_replay = await load(url, LoadMode.WRITE, FIRST_RUN_AT)
        seen["first"] = first
        seen["first_requests"] = len(first_replay.requests)
        seen["after_first"] = (match_rows(migrated), mapping_rows(migrated))
        assert_summaries_match_database(first, migrated)
        second, second_db, second_replay = await load(url, LoadMode.WRITE, SECOND_RUN_AT)
        seen["second"] = second
        seen["second_requests"] = len(second_replay.requests)
        seen["after_second"] = (match_rows(migrated), mapping_rows(migrated))
        assert_summaries_match_database(second, migrated)
        # `load_fixtures` closed both pools: a closed pool refuses to give a connection.
        for database in (first_db, second_db):
            with pytest.raises(DatabaseError):
                await database.probe()

    run_async(scenario)
    first: LoadResult = seen["first"]
    second: LoadResult = seen["second"]
    assert first.succeeded is True
    assert [item.league_key for item in first.leagues] == list(KEYS)
    for item in first.leagues:
        assert item.status is LeagueStatus.SAVED
        assert item.report is not None
        assert item.report.inserted == EXPECTED_FIXTURES[item.league_key]
        assert item.report.mappings_added == EXPECTED_FIXTURES[item.league_key]
        assert (item.report.updated, item.report.held) == (0, ())
    assert seen["first_requests"] == 2  # one request per league
    # The second, identical run: zero inserts, updates and mappings added ...
    assert second.succeeded is True
    for item in second.leagues:
        assert item.report is not None
        assert (item.report.inserted, item.report.updated, item.report.mappings_added) == (0, 0, 0)
        assert item.report.unchanged == EXPECTED_FIXTURES[item.league_key]
        assert item.written is False
    assert seen["second_requests"] == 2
    # ... and the proof: every match and every mapping has the same row version (xmin) and the
    # same updated_at as after the first run, although the second run had a later `now`.
    assert seen["after_second"] == seen["after_first"]
    assert len(seen["after_first"][0]) == sum(EXPECTED_FIXTURES.values())


def test_load_dry_run_on_an_empty_database_writes_zero_rows_and_returns_the_plan(
    migrated: Conn, run_async: Callable[[Scenario], None]
) -> None:
    skip_without_real_pages()
    seen: dict[str, Any] = {}

    async def scenario(url: str) -> None:
        seen["dry"], _db, replay = await load(url, LoadMode.DRY_RUN, FIRST_RUN_AT)
        seen["requests"] = len(replay.requests)
        seen["rows_after_dry"] = (match_rows(migrated), mapping_rows(migrated))
        assert_summaries_match_database(seen["dry"], migrated)
        seen["real"], _db, _replay = await load(url, LoadMode.WRITE, FIRST_RUN_AT)

    run_async(scenario)
    dry: LoadResult = seen["dry"]
    real: LoadResult = seen["real"]
    assert dry.succeeded is True
    assert seen["requests"] == 2
    assert seen["rows_after_dry"] == ([], [])  # zero rows in matches and in source_mappings
    for item in dry.leagues:
        assert item.status is LeagueStatus.PLANNED
        assert item.plan is not None
        assert item.report is not None
        assert len(item.plan.inserts) == EXPECTED_FIXTURES[item.league_key]
        assert item.report.inserted == EXPECTED_FIXTURES[item.league_key]
        assert item.written is False
    # The summary of a dry-run is the current state: an empty database.
    assert [summary.matches for summary in dry.summaries] == [0, 0]
    assert all(summary.earliest_kickoff is None for summary in dry.summaries)
    # What the dry-run planned is what the real run then did.
    for planned, done in zip(dry.leagues, real.leagues, strict=True):
        assert planned.report is not None
        assert done.report is not None
        assert planned.report.inserted == done.report.inserted
        assert planned.report.mappings_added == done.report.mappings_added


def test_load_dry_run_after_a_real_run_changes_nothing_and_plans_nothing(
    migrated: Conn, run_async: Callable[[Scenario], None]
) -> None:
    skip_without_real_pages()
    seen: dict[str, Any] = {}

    async def scenario(url: str) -> None:
        await load(url, LoadMode.WRITE, FIRST_RUN_AT)
        seen["before"] = (match_rows(migrated), mapping_rows(migrated))
        seen["dry"], _db, _replay = await load(url, LoadMode.DRY_RUN, SECOND_RUN_AT)
        seen["after"] = (match_rows(migrated), mapping_rows(migrated))
        assert_summaries_match_database(seen["dry"], migrated)

    run_async(scenario)
    dry: LoadResult = seen["dry"]
    assert seen["after"] == seen["before"]
    for item in dry.leagues:
        assert item.report is not None
        assert (item.report.inserted, item.report.updated, item.report.mappings_added) == (0, 0, 0)
        assert item.report.unchanged == EXPECTED_FIXTURES[item.league_key]


def test_load_a_league_forced_to_fail_does_not_stop_or_change_the_other_league(
    migrated: Conn, run_async: Callable[[Scenario], None]
) -> None:
    skip_without_real_pages()
    seen: dict[str, Any] = {}

    async def scenario(url: str) -> None:
        # MADE UP: the first league gets a typed source error; the second is read from its page.
        seen["result"], _db, _replay = await load(
            url, LoadMode.WRITE, FIRST_RUN_AT, fail_for=frozenset({PREMIER_LEAGUE_KEY})
        )
        seen["rows"] = (match_rows(migrated), mapping_rows(migrated))
        assert_summaries_match_database(seen["result"], migrated)

    run_async(scenario)
    result: LoadResult = seen["result"]
    failed, saved = result.leagues
    assert result.succeeded is False
    assert result.failed_leagues == (PREMIER_LEAGUE_KEY,)
    assert failed.status is LeagueStatus.FAILED
    assert failed.failure is not None
    assert failed.failure.error_type == "SourceBlockedError"
    assert saved.status is LeagueStatus.SAVED
    assert saved.report is not None
    assert saved.report.inserted == EXPECTED_FIXTURES[LA_LIGA_KEY]
    matches, mappings = seen["rows"]
    assert {row[1] for row in matches} == {LA_LIGA_KEY}  # nothing of the failed league
    assert len(matches) == EXPECTED_FIXTURES[LA_LIGA_KEY]
    assert len(mappings) == EXPECTED_FIXTURES[LA_LIGA_KEY]
    summaries = {summary.league_id: summary for summary in result.summaries}
    assert summaries[PREMIER_LEAGUE_KEY].matches == 0
    assert summaries[LA_LIGA_KEY].matches == EXPECTED_FIXTURES[LA_LIGA_KEY]
