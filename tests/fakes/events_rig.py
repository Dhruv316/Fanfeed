"""A rig for the events handler tests of A14d step 3. ALL DATA IS MADE UP except record shapes.

`Rig` builds one `EventsPoll` over the made-up stores, adapter and clock of
`tests/fakes/events_poll_fakes.py`. `FlakyStores` wraps the stores and can fail a read or the
save (before anything is applied, like a rolled back transaction). `load_real_events` reads the 22
real events of Atletico Madrid v Betis (5-6; the final score is an EXTERNAL HINT) with the real
parser; every changing sequence built from them is MADE UP and labeled so.
"""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest

from fanfeed.config.event_update import EventUpdateSettings
from fanfeed.config.events_poll import EventsPollSettings
from fanfeed.config.scheduler import SchedulerSettings
from fanfeed.db.events_poll_matches import PollMatch
from fanfeed.db.match_events import EventApplyCounts, EventWrite, StoredEventRow
from fanfeed.domain.enums import Source
from fanfeed.scheduler.due_jobs import JobKey, JobKind
from fanfeed.scheduler.events_job import EventsPoll, EventsPollStore
from fanfeed.scheduler.jobs import JobContext, JobResult
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.events_parser import parse_match_events
from fanfeed.sources.records import EventRecord, GoalRecord
from tests.fakes.events_poll_fakes import (
    NOON,
    FakeEventsAdapter,
    FakeEventsStores,
    MadeUpMatch,
)
from tests.fakes.runner_fakes import FakeClock
from tests.unit.conftest import FLASHSCORE_SAMPLES

KEY = JobKey.of(JobKind.EVENTS_POLL, None, Source.FLASHSCORE)
SAMPLE = "lineups_finished_20261207-105333.json"
STEP = timedelta(seconds=15)


def load_real_events() -> list[EventRecord]:
    """The 22 real events of Atletico Madrid v Betis, parsed by the real parser (or skip)."""
    path = FLASHSCORE_SAMPLES / SAMPLE
    if not path.is_file():
        pytest.skip(f"real sample {SAMPLE} is absent from tests/fixtures/flashscore")
    response = RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/sample",
        status=200,
        headers={"content-type": "application/json"},
        body=path.read_bytes(),
        fetched_at=datetime(2026, 12, 8, 10, 0, tzinfo=UTC),
        elapsed_ms=0,
    )
    result = parse_match_events(
        response, match_id="tUkaf7Sj", home_team_name="Atl. Madrid", away_team_name="Betis"
    )
    assert len(result.records) == 22
    return list(result.records)


def goal_indexes(events: Sequence[EventRecord]) -> list[int]:
    return [index for index, record in enumerate(events) if isinstance(record, GoalRecord)]


class _FlakyStore:
    def __init__(self, inner: EventsPollStore, owner: "FlakyStores") -> None:
        self._inner = inner
        self._owner = owner

    async def read_poll_matches(self, now: datetime, grace: timedelta) -> tuple[PollMatch, ...]:
        if self._owner.fail_read is not None:
            raise self._owner.fail_read
        return await self._inner.read_poll_matches(now, grace)

    async def read_events(
        self, source: Source, match_ids: Sequence[str]
    ) -> dict[str, tuple[StoredEventRow, ...]]:
        return await self._inner.read_events(source, match_ids)

    async def apply_writes(self, writes: Sequence[EventWrite]) -> EventApplyCounts:
        if self._owner.fail_write is not None:
            raise self._owner.fail_write  # nothing is applied: the transaction rolled back
        return await self._inner.apply_writes(writes)


class FlakyStores:
    """The stores of a rig. `fail_read` and `fail_write` are raised when set."""

    def __init__(self, inner: FakeEventsStores) -> None:
        self.inner = inner
        self.fail_read: Exception | None = None
        self.fail_write: Exception | None = None

    @asynccontextmanager
    async def open_store(self) -> AsyncIterator[EventsPollStore]:
        async with self.inner.open_store() as store:
            yield _FlakyStore(store, self)


class Rig:
    """One handler over the made-up fakes. Each `run` is one planner step (15 s) later."""

    def __init__(
        self,
        matches: list[MadeUpMatch],
        events: list[EventRecord],
        *,
        cap: int = 12,
        mismatch_polls: int = 3,
        cost: float = 0.0,
    ) -> None:
        self.clock = FakeClock(NOON)
        self.stores = FakeEventsStores(matches=matches)
        self.flaky = FlakyStores(self.stores)
        self.adapter = FakeEventsAdapter(self.stores, events, clock=self.clock, cost_seconds=cost)
        self.scheduler = SchedulerSettings()
        self.poll_settings = EventsPollSettings(
            events_max_matches_per_run=cap, events_mismatch_polls=mismatch_polls
        )
        self.rules = EventUpdateSettings()
        self.handler = self.new_handler()
        self.step = 0

    def new_handler(self) -> EventsPoll:
        return EventsPoll(
            stores=self.flaky,
            adapter=self.adapter,
            scheduler_settings=self.scheduler,
            poll_settings=self.poll_settings,
            rules=self.rules,
            clock=self.clock,
        )

    async def run(self, handler: EventsPoll | None = None) -> JobResult:
        context = JobContext.from_key(KEY, NOON + STEP * self.step)
        self.step += 1
        return await (handler or self.handler)(context)


def number(result: JobResult, name: str) -> int:
    value = result.summary[name]
    assert isinstance(value, int)
    return value


def made_up_goal(events: Sequence[EventRecord], *, source_event_id: str = "made-up-incident"):  # type: ignore[no-untyped-def]
    """A MADE UP extra goal (a copy of the first real event with other identity fields)."""
    return events[0].model_copy(
        update={
            "minute": 95,
            "player_name": "Made Up Player",
            "assist_player_name": None,
            "source_event_id": source_event_id,
        }
    )
