"""Fakes for the events handler tests (A14d step 2). They live under tests/. All data is MADE UP.

- `FakeEventsStores`: the database side of the handler. It keeps a made-up list of matches (each
  with a status, a last-update time and a mapped flag) and an `InMemoryEventStore` for the events.
  Its match read follows the rule of the SQL of `db/events_poll_matches.py` (live and half time;
  finished inside the grace time; a mapping is needed), and it counts every read and every write
  (`match_reads`, `event_reads`, `write_batches`) and how many stores are open at this moment, so a
  test can see that no connection is held while a request waits. It proves nothing about
  PostgreSQL: the SQL is checked on a real database in step 4.
- `FakeEventsAdapter`: scripted answers per Flashscore match id (the last one repeats; an exception
  in the script is raised). It records every call with the team names, notes how many calls are
  in flight at once and how many stores were open during a call, and moves the made-up clock by
  `cost_seconds` per call.
"""

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from fanfeed.db.events_poll_matches import PollMatch
from fanfeed.db.match_events import EventApplyCounts, EventWrite, StoredEventRow
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.scheduler.events_job import EventsPollStore
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import EventRecord, SourceMatchRef
from tests.fakes.event_store import InMemoryEventStore
from tests.fakes.runner_fakes import FakeClock

NOON = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
FETCHED_AT = datetime(2026, 12, 19, 11, 59, tzinfo=UTC)


@dataclass(slots=True)
class MadeUpMatch:
    """A made-up row of the matches table with its mapping (None: no Flashscore mapping)."""

    index: int
    status: MatchStatus = MatchStatus.LIVE
    updated_at: datetime = NOON
    mapped: bool = True
    home_name: str = "Atl. Madrid"
    away_name: str = "Betis"
    home_score: int | None = 5
    away_score: int | None = 6

    @property
    def match_id(self) -> str:
        return f"made-up-m{self.index:02d}"

    @property
    def source_id(self) -> str:
        return f"fs-{self.index:02d}"

    def poll_match(self) -> PollMatch:
        return PollMatch(
            match_id=self.match_id,
            status=self.status,
            flashscore_match_id=self.source_id,
            home_team_id=f"made-up-home-{self.index:02d}",
            away_team_id=f"made-up-away-{self.index:02d}",
            home_team_name=self.home_name,
            away_team_name=self.away_name,
            home_score=self.home_score,
            away_score=self.away_score,
        )


class _Store:
    def __init__(self, owner: "FakeEventsStores") -> None:
        self._owner = owner

    async def read_poll_matches(self, now: datetime, grace: timedelta) -> tuple[PollMatch, ...]:
        owner = self._owner
        owner.match_reads.append((now, grace))
        found = []
        for match in owner.matches:
            if not match.mapped:
                continue
            live = match.status in (MatchStatus.LIVE, MatchStatus.HALF_TIME)
            in_grace = match.status is MatchStatus.FINISHED and match.updated_at >= now - grace
            if live or in_grace:
                found.append(match.poll_match())
        return tuple(sorted(found, key=lambda match: match.match_id))

    async def read_events(
        self, source: Source, match_ids: Sequence[str]
    ) -> dict[str, tuple[StoredEventRow, ...]]:
        self._owner.event_reads += 1
        return await self._owner.events.read_events(source, match_ids)

    async def apply_writes(self, writes: Sequence[EventWrite]) -> EventApplyCounts:
        self._owner.write_batches.append(tuple(writes))
        return await self._owner.events.apply_writes(writes)


@dataclass(slots=True)
class FakeEventsStores:
    """The `EventsStoreSource` of the tests."""

    matches: list[MadeUpMatch] = field(default_factory=list)
    events: InMemoryEventStore = field(default_factory=InMemoryEventStore)
    match_reads: list[tuple[datetime, timedelta]] = field(default_factory=list)
    event_reads: int = 0
    write_batches: list[tuple[EventWrite, ...]] = field(default_factory=list)
    opened: int = 0
    open_now: int = 0

    @asynccontextmanager
    async def open_store(self) -> AsyncIterator[EventsPollStore]:
        self.opened += 1
        self.open_now += 1
        try:
            yield _Store(self)
        finally:
            self.open_now -= 1


def parsed(records: Sequence[EventRecord]) -> ParseResult[EventRecord]:
    """A parse result as the Flashscore events parser builds it (a made-up body hash)."""
    fetched_at = records[0].fetched_at if records else FETCHED_AT
    return ParseResult(
        source=Source.FLASHSCORE,
        fetched_at=fetched_at,
        body_sha256="0" * 64,
        records=tuple(records),
    )


@dataclass(frozen=True, slots=True)
class Call:
    source_match_id: str
    home_team_name: str | None
    away_team_name: str | None


class FakeEventsAdapter:
    """Scripted events answers. `script` maps a Flashscore match id to its answers in order."""

    source = Source.FLASHSCORE

    def __init__(
        self,
        stores: FakeEventsStores,
        default: Sequence[EventRecord] = (),
        *,
        clock: FakeClock | None = None,
        cost_seconds: float = 0.0,
    ) -> None:
        self._stores = stores
        self._default: list[Sequence[EventRecord] | Exception] = [default]
        self._clock = clock
        self._cost = cost_seconds
        self.script: dict[str, list[Sequence[EventRecord] | Exception]] = {}
        self.calls: list[Call] = []
        self.in_flight = 0
        self.max_in_flight = 0
        self.stores_open_during_calls: list[int] = []

    def answers(self, source_id: str, *answers: Sequence[EventRecord] | Exception) -> None:
        self.script[source_id] = list(answers)

    def answer_all(self, *answers: Sequence[EventRecord] | Exception) -> None:
        self._default = list(answers)

    async def fetch_events(
        self,
        match: SourceMatchRef,
        home_team_name: str | None = None,
        away_team_name: str | None = None,
    ) -> ParseResult[EventRecord]:
        self.calls.append(Call(match.match_id, home_team_name, away_team_name))
        self.stores_open_during_calls.append(self._stores.open_now)
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            await asyncio.sleep(0)  # a point where a second call could start, if there were one
            if self._clock is not None:
                self._clock.advance(self._cost)
            queue = self.script.get(match.match_id, self._default)
            answer = queue.pop(0) if len(queue) > 1 else queue[0]
            if isinstance(answer, Exception):
                raise answer
            return parsed(answer)
        finally:
            self.in_flight -= 1
