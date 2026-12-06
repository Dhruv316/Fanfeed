"""`list_matches_for_planning` on a real PostgreSQL (A09 part 3.1).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Each test starts from an empty
database to which the REAL migrations are applied (the `migrated` fixture). Data, each marked:
- The REAL Flashscore pages in tests/fixtures/flashscore (read only), loaded with the real
  `load_fixtures` (A08b) through `ReplayFetcher` and the real adapter, so nothing reaches the
  network. A test that needs them skips with a reason when a page is absent.
- The REAL seed teams (from the real migrations) are the teams of every MADE UP match.
- MADE UP matches (ids start with `made-up-`) are inserted by this file's own helper, for the
  cases the real samples do not have (a live match far outside the range, a match with no
  mapping, the exact range bounds). They are deleted again at the end of the test.

What the tests prove: the range rule, the live / half time rule, the Flashscore source id, the
order, the number of statements (counted at the cursor, see `CountingConnection`), that the read
is repeatable, and that nothing in the database changes (the read even runs in a READ ONLY
transaction, so any write would be refused by PostgreSQL itself). Every test name has `planning`
in it, so `-k "planning"` runs them all.
"""

import asyncio
import hashlib
from collections.abc import Awaitable, Callable, Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import TracebackType
from typing import Any, LiteralString, cast

import psycopg
import pytest

from fanfeed.config.scheduler import load_scheduler_settings
from fanfeed.config.settings import Settings
from fanfeed.db.planning_matches import (
    DEFAULT_PLANNING_SLACK,
    PLANNING_QUERY_COUNT,
    PlanningMatch,
    list_matches_for_planning,
)
from fanfeed.db.pool import Database
from fanfeed.db.repositories import Connection
from fanfeed.domain.enums import Source
from fanfeed.pipeline.load_fixtures import LoadMode, StaticFixturesAccess, load_fixtures
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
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
LOAD_AT = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
MADE_UP_NOW = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)

SETTINGS = load_scheduler_settings({})
HARD_CAP = timedelta(seconds=SETTINGS.match_max_duration_seconds)
GRACE = timedelta(seconds=SETTINGS.window_grace_seconds)
LOOKAHEAD = timedelta(seconds=SETTINGS.planning_lookahead_seconds)
LIVE_STATUSES = ("live", "half_time")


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


# --- loading the real samples (replay, no network) -------------------------------------------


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


# --- counting the statements -----------------------------------------------------------------


class CountingCursor:
    """Passes every call to the real cursor and records the text of each `execute`."""

    def __init__(self, owner: "CountingConnection", inner: Any) -> None:
        self._owner = owner
        self._inner = inner

    async def execute(self, query: Any, params: Any = None) -> None:
        self._owner.statements.append(str(query))
        await self._inner.execute(query, params)

    async def fetchall(self) -> list[Any]:
        return list(await self._inner.fetchall())

    async def fetchone(self) -> Any:
        return await self._inner.fetchone()


class _CursorContext:
    def __init__(self, owner: "CountingConnection", manager: Any) -> None:
        self._owner = owner
        self._manager = manager

    async def __aenter__(self) -> CountingCursor:
        return CountingCursor(self._owner, await self._manager.__aenter__())

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self._manager.__aexit__(exc_type, exc, tb)


class CountingConnection:
    """Wraps a real connection. It has only `cursor()`: any other way to send SQL would raise
    AttributeError, so the count cannot be bypassed."""

    def __init__(self, inner: psycopg.AsyncConnection[Any]) -> None:
        self._inner = inner
        self.statements: list[str] = []

    def cursor(self, *, row_factory: Any = None) -> _CursorContext:
        return _CursorContext(self, self._inner.cursor(row_factory=row_factory))


async def read_planning(
    url: str, now: datetime
) -> tuple[tuple[PlanningMatch, ...], list[str], bool]:
    """One call of the function on its own connection in a READ ONLY transaction.

    Returns the matches, the statements that were sent, and what PostgreSQL says about the
    transaction (`transaction_read_only`, so a test can see the read-only mode really was on).
    """
    async with await psycopg.AsyncConnection.connect(url) as raw:
        await raw.set_read_only(True)
        counting = CountingConnection(raw)
        found = await list_matches_for_planning(
            cast(Connection, counting),
            now=now,
            hard_cap=HARD_CAP,
            grace=GRACE,
            lookahead=LOOKAHEAD,
        )
        cursor = await raw.execute("SHOW transaction_read_only")
        row = await cursor.fetchone()
    assert row is not None
    return found, counting.statements, row[0] == "on"


# --- helpers over the database (plain SQL, independent of the function under test) ------------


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


def all_matches(conn: Conn) -> list[tuple[Any, ...]]:
    return conn.execute(
        "SELECT id, league_id, kickoff, home_team_id, away_team_id, status FROM public.matches"
    ).fetchall()


def flashscore_ids(conn: Conn) -> dict[str, str]:
    rows = conn.execute(
        "SELECT match_id, source_id FROM public.source_mappings "
        "WHERE source = 'flashscore' AND kind = 'match'"
    ).fetchall()
    return {match_id: source_id for match_id, source_id in rows}


def expected_pairs(
    rows: Sequence[tuple[Any, ...]], ids: dict[str, str], now: datetime
) -> list[tuple[str, str | None]]:
    """The rule written out a second time, in Python, by plain arithmetic (not the SQL)."""
    start = now - HARD_CAP - GRACE - DEFAULT_PLANNING_SLACK
    end = now + LOOKAHEAD
    chosen = [row for row in rows if start <= row[2] <= end or row[5] in LIVE_STATUSES]
    chosen.sort(key=lambda row: (row[2], row[0].encode("utf-8")))
    return [(row[0], ids.get(row[0])) for row in chosen]


def actual_pairs(found: Sequence[PlanningMatch]) -> list[tuple[str, str | None]]:
    return [(item.match.id, item.flashscore_match_id) for item in found]


def seed_team_ids(conn: Conn, count: int) -> list[str]:
    rows = conn.execute("SELECT id FROM public.teams ORDER BY id LIMIT %s", (count,)).fetchall()
    assert len(rows) == count, "the real seed migration should provide the teams"
    return [row[0] for row in rows]


def insert_made_up_match(
    conn: Conn,
    match_id: str,
    kickoff: datetime,
    status: str,
    home_team_id: str,
    away_team_id: str,
    flashscore_id: str | None = None,
) -> None:
    """MADE UP match on the real seed teams, with an optional Flashscore mapping."""
    assert match_id.startswith("made-up-")
    conn.execute(
        "INSERT INTO public.matches "
        "(id, league_id, kickoff, home_team_id, away_team_id, status, source, updated_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, 'flashscore', %s)",
        (match_id, PREMIER_LEAGUE_KEY, kickoff, home_team_id, away_team_id, status, LOAD_AT),
    )
    if flashscore_id is not None:
        conn.execute(
            "INSERT INTO public.source_mappings (source, kind, source_id, match_id) "
            "VALUES ('flashscore', 'match', %s, %s)",
            (flashscore_id, match_id),
        )


def delete_made_up(conn: Conn) -> None:
    conn.execute(
        "DELETE FROM public.source_mappings WHERE starts_with(match_id, 'made-up-') "
        "AND source = 'flashscore' AND kind = 'match'"
    )
    conn.execute("DELETE FROM public.matches WHERE starts_with(id, 'made-up-')")


# --- tests -----------------------------------------------------------------------------------


def test_planning_read_of_the_real_samples_returns_exactly_the_matches_in_range(
    migrated: Conn, run_async: Callable[[Scenario], None]
) -> None:
    skip_without_real_pages()
    seen: dict[str, Any] = {}

    async def scenario(url: str) -> None:
        await load_real_samples(url)
        rows = all_matches(migrated)
        seen["rows"] = rows
        seen["ids"] = flashscore_ids(migrated)
        # `now` is a REAL kickoff (the middle one of the loaded fixtures), so the range holds
        # some of the loaded matches and not all of them.
        kickoffs = sorted(row[2] for row in rows)
        seen["now"] = kickoffs[len(kickoffs) // 2]
        seen["before"] = snapshot(migrated)
        seen["first"] = await read_planning(url, seen["now"])
        seen["second"] = await read_planning(url, seen["now"])
        seen["after"] = snapshot(migrated)

    run_async(scenario)
    rows: list[tuple[Any, ...]] = seen["rows"]
    ids: dict[str, str] = seen["ids"]
    found, statements, read_only = seen["first"]
    again, again_statements, _ = seen["second"]
    expected = expected_pairs(rows, ids, seen["now"])
    # The real samples fill the database, and the range holds some of them but not all.
    assert len(rows) == len(ids) > 0
    assert 0 < len(expected) < len(rows)
    # Exactly the matches in range, each with its Flashscore id, in kickoff / id order.
    assert actual_pairs(found) == expected
    assert all(source_id is not None for _id, source_id in expected)
    # The A02 model carries the stored values.
    stored = {row[0]: row for row in rows}
    for item in found:
        row = stored[item.match.id]
        assert (item.match.league_id, item.match.home_team_id, item.match.away_team_id) == (
            row[1],
            row[3],
            row[4],
        )
        assert item.match.kickoff == row[2]
        assert item.match.status.value == row[5]
    # The documented query count, measured: ONE statement, and it is a SELECT.
    assert PLANNING_QUERY_COUNT == 1
    assert len(statements) == PLANNING_QUERY_COUNT
    assert statements[0].lstrip().upper().startswith("SELECT")
    assert len(again_statements) == PLANNING_QUERY_COUNT
    assert read_only is True  # the read ran in a READ ONLY transaction
    # Repeatable, and nothing in the database changed (counts, xmin, updated_at).
    assert again == found
    assert seen["after"] == seen["before"]
    assert len(seen["after"]["matches"]) == len(rows)


def test_planning_read_returns_a_made_up_live_match_far_outside_the_range(
    migrated: Conn, run_async: Callable[[Scenario], None]
) -> None:
    skip_without_real_pages()
    seen: dict[str, Any] = {}

    async def scenario(url: str) -> None:
        await load_real_samples(url)
        teams = seed_team_ids(migrated, 8)
        kickoffs = sorted(row[2] for row in all_matches(migrated))
        now = kickoffs[len(kickoffs) // 2]
        seen["now"] = now
        home = teams[0]
        try:
            # MADE UP rows. Live and half time: far outside the range, still wanted. The
            # finished and the not started one are far outside too and must stay out. The half
            # time match has NO mapping.
            made_up = [
                # (id, kickoff, status, away team, Flashscore id)
                ("made-up-live", now - timedelta(days=30), "live", teams[1], "made-up-fs-live"),
                ("made-up-half", now + timedelta(days=300), "half_time", teams[2], None),
                (
                    "made-up-old-finished",
                    now - timedelta(days=30, hours=1),
                    "finished",
                    teams[3],
                    "made-up-fs-fin",
                ),
                (
                    "made-up-far-not-started",
                    now + timedelta(days=300, hours=1),
                    "not_started",
                    teams[4],
                    None,
                ),
            ]
            for match_id, kickoff, status, away, source_id in made_up:
                insert_made_up_match(migrated, match_id, kickoff, status, home, away, source_id)
            seen["rows"] = all_matches(migrated)
            seen["ids"] = flashscore_ids(migrated)
            seen["before"] = snapshot(migrated)
            seen["result"] = await read_planning(url, now)
            seen["after"] = snapshot(migrated)
        finally:
            delete_made_up(migrated)
            seen["left_over"] = scalar(
                migrated, "SELECT count(*) FROM public.matches WHERE starts_with(id, 'made-up-')"
            )

    run_async(scenario)
    found, statements, _read_only = seen["result"]
    pairs = actual_pairs(found)
    assert pairs == expected_pairs(seen["rows"], seen["ids"], seen["now"])
    by_id = dict(pairs)
    assert by_id["made-up-live"] == "made-up-fs-live"
    assert "made-up-half" in by_id
    assert by_id["made-up-half"] is None  # no Flashscore mapping: no source id
    assert "made-up-old-finished" not in by_id
    assert "made-up-far-not-started" not in by_id
    order = [match_id for match_id, _source_id in pairs]
    assert order.index("made-up-live") < order.index("made-up-half")
    assert len(statements) == PLANNING_QUERY_COUNT
    assert seen["after"] == seen["before"]
    assert seen["left_over"] == 0


def test_planning_read_range_bounds_are_inclusive_and_status_does_not_limit_the_range(
    migrated: Conn, run_async: Callable[[Scenario], None]
) -> None:
    """Only made up matches: the exact edges of the range, with the default slack."""
    seen: dict[str, Any] = {}
    start = MADE_UP_NOW - HARD_CAP - GRACE - DEFAULT_PLANNING_SLACK
    end = MADE_UP_NOW + LOOKAHEAD
    second = timedelta(seconds=1)

    async def scenario(url: str) -> None:
        teams = seed_team_ids(migrated, 12)
        home = teams[0]
        try:
            cases = [
                # (id, kickoff, status, Flashscore id)
                ("made-up-a-before-start", start - second, "not_started", None),
                ("made-up-b-at-start", start, "finished", "made-up-fs-b"),
                ("made-up-c-in-range-postponed", MADE_UP_NOW, "postponed", None),
                ("made-up-d-at-end", end, "not_started", "made-up-fs-d"),
                ("made-up-e-after-end", end + second, "not_started", "made-up-fs-e"),
                ("made-up-f-live-before", start - timedelta(days=9), "live", "made-up-fs-f"),
                ("made-up-g-half-after", end + timedelta(days=9), "half_time", None),
                ("made-up-h-old-cancelled", start - timedelta(days=9), "cancelled", None),
                ("made-up-i-old-abandoned", end + timedelta(days=9), "abandoned", None),
            ]
            for index, (match_id, kickoff, status, source_id) in enumerate(cases, start=1):
                insert_made_up_match(
                    migrated, match_id, kickoff, status, home, teams[index], source_id
                )
            seen["before"] = snapshot(migrated)
            seen["result"] = await read_planning(url, MADE_UP_NOW)
            seen["after"] = snapshot(migrated)
        finally:
            delete_made_up(migrated)

    run_async(scenario)
    found, statements, _read_only = seen["result"]
    assert actual_pairs(found) == [
        ("made-up-f-live-before", "made-up-fs-f"),  # live, 9 days before the start
        ("made-up-b-at-start", "made-up-fs-b"),  # exactly at the start: in
        ("made-up-c-in-range-postponed", None),  # status never limits a match inside the range
        ("made-up-d-at-end", "made-up-fs-d"),  # exactly at the end: in
        ("made-up-g-half-after", None),  # half time, 9 days after the end
    ]
    assert len(statements) == PLANNING_QUERY_COUNT
    assert seen["after"] == seen["before"]


def test_planning_read_of_an_empty_database_is_empty_and_still_one_statement(
    migrated: Conn, run_async: Callable[[Scenario], None]
) -> None:
    seen: dict[str, Any] = {}

    async def scenario(url: str) -> None:
        seen["result"] = await read_planning(url, MADE_UP_NOW)
        seen["rows"] = snapshot(migrated)

    run_async(scenario)
    found, statements, read_only = seen["result"]
    assert found == ()
    assert len(statements) == PLANNING_QUERY_COUNT
    assert read_only is True
    assert seen["rows"] == {"matches": [], "mappings": []}
