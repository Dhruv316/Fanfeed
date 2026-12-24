"""The lineups poll HANDLER on a real PostgreSQL (A14b).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Every test starts from an empty
database after ALL migrations were applied twice.

REAL: the two Flashscore lineup samples (official Arsenal v Manchester Utd, predicted Liverpool v
Tottenham), served by `ReplayFetcher` through the real adapter and parser, under their real event
ids; and the real team names. MADE UP: the internal ids, the match rows, the kickoffs, the clock,
the late replacement (no real sample shows a lineup that changed before kickoff) and the extra
matches of the query count test.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest

from fanfeed.config.lineup_update import LineupUpdateSettings
from fanfeed.config.lineups_poll import LineupsPollSettings
from fanfeed.config.settings import Settings
from fanfeed.db.pool import Database
from fanfeed.domain.enums import LineupRole, Source
from fanfeed.pipeline.load_fixtures_command import SAMPLE_LINEUPS, build_samples_lineups
from fanfeed.scheduler.jobs import JobContext, JobOutcome, JobResult
from fanfeed.scheduler.lineups_job import LineupsPoll, build_lineups_poll_handler
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import LineupEntryRecord, SourceMatchRef
from fanfeed.sources.replay import ReplayFetcher
from tests.fakes.lineups_fakes import KEY, FakeLineupsAdapter, number, official_answer
from tests.fakes.runner_fakes import FakeClock
from tests.flows.kit import FIXTURES, hash_tree
from tests.unit.lineup_update_helpers import edited, find, official, replace_one, result_of

Conn = psycopg.Connection[Any]
RunDb = Callable[[Callable[[Database], Awaitable[None]]], None]

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)  # MADE UP
KICKOFF = NOW + timedelta(minutes=60)  # MADE UP
ARSENAL, PREDICTED = "made-up-arsenal-match", "made-up-liverpool-match"


@pytest.fixture(scope="module", autouse=True)
def samples_stay_unchanged() -> Iterator[None]:
    """No test here may change a real sample (hashes before and after)."""
    missing = [n for _, n in SAMPLE_LINEUPS if not (FIXTURES / "flashscore" / n).is_file()]
    if missing:
        pytest.skip(f"real samples are absent: {', '.join(missing)}")
    before = hash_tree()
    yield
    assert hash_tree() == before


@pytest.fixture
def run_db(migrated_twice: Conn, test_database_url: str) -> RunDb:
    def run(scenario: Callable[[Database], Awaitable[None]]) -> None:
        async def main() -> None:
            database = Database(Settings(database_url=test_database_url))
            await database.open()
            try:
                async with asyncio.timeout(120):
                    await scenario(database)
            finally:
                await database.close()

        asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)

    return run


def add_match(conn: Conn, match_id: str, home: str, away: str, source_id: str, minute: int) -> None:
    """A MADE UP not-started match between two teams named as the source names them."""
    for team in (home, away):
        conn.execute(
            "INSERT INTO public.teams (id, name) VALUES (%s, %s) ON CONFLICT (id) DO NOTHING",
            (f"made-up-{team}", team),
        )
    conn.execute(
        "INSERT INTO public.matches (id, league_id, kickoff, home_team_id, away_team_id, status, "
        "source, updated_at) VALUES (%s, 'premier-league', %s, %s, %s, 'not_started', "
        "'flashscore', %s)",
        (match_id, KICKOFF + timedelta(minutes=minute), f"made-up-{home}", f"made-up-{away}", NOW),
    )
    conn.execute(
        "INSERT INTO public.source_mappings (source, kind, source_id, match_id) "
        "VALUES ('flashscore', 'match', %s, %s)",
        (source_id, match_id),
    )


def add_sample_matches(conn: Conn) -> None:
    add_match(conn, ARSENAL, "Arsenal", "Manchester Utd", "byL7b0nn", 0)
    add_match(conn, PREDICTED, "Liverpool", "Tottenham", "OK3mBwWi", 1)


class Statements:
    """The pool as the handler sees it, counting every statement and transaction."""

    def __init__(self, inner: Database) -> None:
        self._inner = inner
        self.statements = 0
        self.transactions = 0

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[Any]:
        probe = self

        class CountingCursor(psycopg.AsyncCursor[Any]):
            async def execute(self, query: Any, *args: Any, **kwargs: Any) -> Any:
                probe.statements += 1
                return await super().execute(query, *args, **kwargs)

        class Counted:
            def __init__(self, conn: Any) -> None:
                self._conn = conn

            def cursor(self, *args: Any, **kwargs: Any) -> Any:
                return self._conn.cursor(*args, **kwargs)

            def transaction(self) -> Any:
                probe.transactions += 1
                return self._conn.transaction()

        async with self._inner.connection() as conn:
            previous = conn.cursor_factory
            conn.cursor_factory = CountingCursor
            try:
                yield Counted(conn)
            finally:
                conn.cursor_factory = previous

    def take(self) -> tuple[int, int]:
        taken = (self.statements, self.transactions)
        self.statements = self.transactions = 0
        return taken


def handler_on(database: Any, adapter: Any, clock: FakeClock) -> LineupsPoll:
    return build_lineups_poll_handler(
        database=database,
        adapter=adapter,
        poll_settings=LineupsPollSettings(),
        rules=LineupUpdateSettings(),
        clock=clock,
    )


async def run_at(handler: LineupsPoll, clock: FakeClock, seconds: float) -> JobResult:
    moment = NOW + timedelta(seconds=seconds)
    clock.advance((moment - clock.now()).total_seconds())
    return await handler(JobContext.from_key(KEY, moment))


def rows(conn: Conn) -> list[tuple[Any, ...]]:
    return conn.execute(
        "SELECT match_id, team_id, lineup_key, player_name, role, shirt_number, updated_at, "
        "xmin::text FROM public.match_lineups ORDER BY match_id, team_id, lineup_key"
    ).fetchall()


class LateChange:
    """The real adapter, with one MADE UP change for the Arsenal match once `changed` is set."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.changed = False
        records = official().records
        self.old = find(records, "Arsenal", LineupRole.BENCH)
        new = edited(self.old, player_name="Made Up Player", source_player_id="madeupid")
        self._late = result_of(replace_one(records, self.old, new))

    @property
    def source(self) -> Source:
        return Source.FLASHSCORE

    async def fetch_lineups(
        self,
        match: SourceMatchRef,
        home_team_name: str | None = None,
        away_team_name: str | None = None,
    ) -> ParseResult[LineupEntryRecord]:
        if self.changed and match.match_id == "byL7b0nn":
            return self._late
        answer: ParseResult[LineupEntryRecord] = await self._inner.fetch_lineups(
            match, home_team_name, away_team_name
        )
        return answer


def test_predicted_writes_nothing_official_is_stored_and_the_second_run_writes_nothing(
    migrated_twice: Conn, run_db: RunDb
) -> None:
    add_sample_matches(migrated_twice)
    lines: list[str] = []

    async def scenario(database: Database) -> None:
        real, close = build_samples_lineups(FIXTURES)
        replay = real._fetcher
        assert isinstance(replay, ReplayFetcher)
        adapter = LateChange(real)
        probe = Statements(database)
        clock = FakeClock(NOW)
        handler = handler_on(probe, adapter, clock)

        first = await run_at(handler, clock, 0)
        assert first.outcome is JobOutcome.OK
        assert number(first, "polled") == 2
        assert number(first, "availability_official") == 1
        assert number(first, "availability_predicted") == 1
        assert number(first, "inserted") == 40
        statements, transactions = probe.take()
        assert transactions == 1 and statements <= 5  # 2 reads and at most 3 writes
        stored = rows(migrated_twice)
        assert len(stored) == 40 and {row[0] for row in stored} == {ARSENAL}
        starters = migrated_twice.execute(
            "SELECT team_id, count(*) FILTER (WHERE role = 'starter'), "
            "count(*) FILTER (WHERE role = 'bench') FROM public.match_lineups "
            "GROUP BY team_id ORDER BY team_id"
        ).fetchall()
        assert starters == [("made-up-Arsenal", 11, 9), ("made-up-Manchester Utd", 11, 9)]
        expected = {record.player_name for record in official().records}
        assert {row[3] for row in stored} == expected
        sent = len(replay.requests)
        assert sent == 2
        lines.append(f"run 1: {statements} statements, inserted 40, requests {sent}")

        # The same moment again, inside the watch interval: the stored match gets NO request.
        second = await run_at(handler, clock, 120)
        statements, transactions = probe.take()
        assert number(second, "requests") == 1 and number(second, "skipped_throttled") == 1
        assert number(second, "inserted") == number(second, "updated") == 0
        assert number(second, "write_transactions") == 0
        assert (statements, transactions) == (2, 0)
        assert len(replay.requests) == sent + 1  # only the predicted match was asked again
        assert rows(migrated_twice) == stored  # every column, updated_at and xmin
        lines.append(f"run 2: {statements} statements, 0 writes, 1 request (predicted match)")

        # After the watch interval it is asked again, and nothing changes.
        third = await run_at(handler, clock, 720)
        probe.take()
        assert number(third, "requests") == 2 and number(third, "unchanged") == 40
        assert rows(migrated_twice) == stored

        # MADE UP late replacement: the new player at once, the old one held, then removed.
        adapter.changed = True
        held = await run_at(handler, clock, 1320)
        assert number(held, "inserted") == 1 and number(held, "held") == 1
        names = {row[3] for row in rows(migrated_twice)}
        assert {"Made Up Player", adapter.old.player_name} <= names and len(names) >= 40
        confirmed = await run_at(handler, clock, 1440)
        assert number(confirmed, "removed") == 1
        after = rows(migrated_twice)
        assert len(after) == 40
        assert adapter.old.player_name not in {row[3] for row in after}
        await close()

    run_db(scenario)
    print("\n".join(lines))


@pytest.mark.parametrize("count", [2, 12])
def test_the_statements_per_run_do_not_grow_with_the_matches(
    count: int, migrated_twice: Conn, run_db: RunDb
) -> None:
    """MADE UP matches, each answered with the real official records."""
    for n in range(count):
        add_match(migrated_twice, f"made-up-{n:02d}", "Arsenal", "Manchester Utd", f"fs{n}", n)

    async def scenario(database: Database) -> None:
        probe = Statements(database)
        clock = FakeClock(NOW)
        handler = handler_on(probe, FakeLineupsAdapter(official_answer()), clock)
        first = await run_at(handler, clock, 0)
        statements, transactions = probe.take()
        assert number(first, "inserted") == 40 * count
        assert (statements, transactions) == (3, 1)  # two reads and one insert statement
        second = await run_at(handler, clock, 720)
        assert number(second, "unchanged") == 40 * count
        assert probe.take() == (2, 0)
        print(f"{count} matches: first run 3 statements, second run 2, 1 transaction then 0")

    run_db(scenario)
