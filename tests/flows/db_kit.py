"""Database helpers for the A14c step 4 flow tests (they need TEST_DATABASE_URL).

The real match is built the way the step 3 tests build it: the real A08b `load_fixtures` replays the
real La Liga fixtures page into the database that holds the real seed (no network, no made-up
row). `DbLoop` is one source's poll loop on a real PostgreSQL: it keeps the hold state and the
clock between polls, counts the statements of every poll and checks after every poll that the row
count never went down (events are never deleted).
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import psycopg

from fanfeed.config.event_update import EventUpdateSettings
from fanfeed.config.settings import Settings
from fanfeed.db.event_store import DatabaseEventStore
from fanfeed.db.pool import Database
from fanfeed.domain.enums import Source
from fanfeed.pipeline.load_fixtures import LoadMode, StaticFixturesAccess, load_fixtures
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, build_fixtures_url
from fanfeed.sources.records import EventRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.validate.event_update_types import EventHoldState, MatchContext
from tests.flows.kit import (
    DEFAULT_SETTINGS,
    FIXTURES,
    FLASHSCORE_MATCH_ID,
    HINT_SCORE,
    LoopResult,
    RealEvents,
    context_for,
    poll_time,
    run_loop,
)

Conn = psycopg.Connection[Any]
Row = dict[str, Any]
LA_LIGA_PAGE = "fixtures_na_20261130-202219.html"
LOAD_AT = poll_time(1).replace(day=7, hour=9)


@dataclass(frozen=True)
class RealMatch:
    match_id: str
    home_team_id: str
    away_team_id: str


def load_real_fixtures(url: str) -> None:
    """`load_fixtures` (A08b) on the real La Liga page, replayed: no network is possible."""
    routes = {build_fixtures_url(LA_LIGA_KEY): ReplaySelection(file_name=LA_LIGA_PAGE)}
    replay = ReplayFetcher(FIXTURES, Source.FLASHSCORE, routes=routes)
    adapter = FlashscoreFixturesAdapter(replay)
    access = StaticFixturesAccess(adapter, replay.aclose)

    async def main() -> None:
        database = Database(Settings(database_url=url))
        await database.open()
        try:
            async with asyncio.timeout(120):
                result = await load_fixtures(
                    (LA_LIGA_KEY,), database, access, mode=LoadMode.WRITE, now=lambda: LOAD_AT
                )
            assert result.succeeded
        finally:
            await database.close()

    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)


def find_real_match(conn: Conn) -> RealMatch:
    """The finished Atletico Madrid v Real Betis match, as the real fixtures page stored it."""
    row = conn.execute(
        "SELECT m.id, m.home_team_id, m.away_team_id "
        "FROM public.source_mappings s JOIN public.matches m ON m.id = s.match_id "
        "WHERE s.source = 'flashscore' AND s.kind = 'match' AND s.source_id = %s",
        (FLASHSCORE_MATCH_ID,),
    ).fetchone()
    assert row is not None, "the finished match is not in the real La Liga page"
    assert conn.execute("SELECT count(*) FROM public.match_events").fetchone() == (0,)
    return RealMatch(*row)


def table(conn: Conn) -> dict[tuple[str, str], Row]:
    """Every row with its row version (`xmin`), keyed by (match, key)."""
    found = conn.execute(
        "SELECT match_id, dedupe_key, xmin::text, to_jsonb(e) FROM public.match_events e"
    ).fetchall()
    return {(m, k): {**row, "xmin": xmin} for m, k, xmin, row in found}


def rows_of_source(conn: Conn, source: Source) -> dict[tuple[str, str], Row]:
    return {k: v for k, v in table(conn).items() if v["source"] == source.value}


def valid_goals(conn: Conn, source: Source, match: RealMatch) -> tuple[int, int, int]:
    """Stored VALID goals of one source: (home, away, any other team)."""
    rows = conn.execute(
        "SELECT team_id, count(*) FROM public.match_events "
        "WHERE source = %s AND match_id = %s AND type = 'goal' AND status = 'valid' "
        "GROUP BY team_id",
        (source.value, match.match_id),
    ).fetchall()
    by_team = dict(rows)
    other = sum(
        n for team, n in by_team.items() if team not in (match.home_team_id, match.away_team_id)
    )
    return by_team.get(match.home_team_id, 0), by_team.get(match.away_team_id, 0), other


class StatementCounter:
    """Counts every statement the cursors of one async connection execute (the driver's own BEGIN,
    COMMIT and SAVEPOINT commands do not go through a cursor). The read of the repository is the
    one that starts with `SELECT id, match_id`; everything else is a write statement."""

    def __init__(self, conn: Any) -> None:
        self.statements: list[str] = []
        self._conn = conn
        self._previous = conn.cursor_factory

    def __enter__(self) -> "StatementCounter":
        counter = self

        class CountingCursor(psycopg.AsyncCursor[Any]):
            async def execute(self, query: Any, *args: Any, **kwargs: Any) -> Any:
                counter.statements.append(str(query))
                return await super().execute(query, *args, **kwargs)

        self._conn.cursor_factory = CountingCursor
        return self

    def __exit__(self, *_exc: object) -> None:
        self._conn.cursor_factory = self._previous

    @property
    def reads(self) -> int:
        return sum(s.lstrip().startswith("SELECT id, match_id") for s in self.statements)

    @property
    def writes(self) -> int:
        return len(self.statements) - self.reads


@dataclass(frozen=True)
class DbPoll:
    done: LoopResult
    reads: int
    writes: int

    @property
    def report(self) -> Any:
        return self.done.report


class DbLoop:
    """The poll loop of ONE source and ONE match on a real database, polls 30 seconds apart."""

    def __init__(
        self,
        database: Database,
        check: Conn,
        match: RealMatch,
        events: RealEvents,
        source: Source,
        settings: EventUpdateSettings = DEFAULT_SETTINGS,
    ) -> None:
        self.database = database
        self.check = check
        self.match = match
        self.events = events
        self.source = source
        self.settings = settings
        self.hold_state = EventHoldState()
        self.polls = 0
        self.most_rows = 0

    def context(self, score: tuple[int, int] | None = HINT_SCORE) -> MatchContext:
        return context_for(
            self.events,
            match_id=self.match.match_id,
            home_team_id=self.match.home_team_id,
            away_team_id=self.match.away_team_id,
            score=score,
        )

    async def poll(
        self,
        records: Sequence[EventRecord],
        score: tuple[int, int] | None = HINT_SCORE,
    ) -> DbPoll:
        self.polls += 1
        async with self.database.connection() as conn:
            store = DatabaseEventStore(conn)
            with StatementCounter(conn) as counter:
                done = await run_loop(
                    store,
                    self.context(score),
                    self.source,
                    records,
                    poll_time(self.polls),
                    self.hold_state,
                    self.settings,
                )
        self.hold_state = done.hold_state
        # Events are never deleted: the row count never goes down, at any step.
        count = self.check.execute("SELECT count(*) FROM public.match_events").fetchone()
        assert count is not None and count[0] >= self.most_rows
        self.most_rows = count[0]
        return DbPoll(done, counter.reads, counter.writes)

    def restart(self) -> None:
        """A service restart: the in-memory hold state is gone, the database is not."""
        self.hold_state = EventHoldState()
