"""Fakes for the runner tests (A09a). They live under tests/. All data is MADE UP.

- `FakeClock`: a clock and a sleep that move a made-up time. `sleep` never waits for real; it
  moves the time and lets other tasks run for a few loop turns.
- `FixedRandom`: a random source that always gives the same number.
- `FakeReader`: the match list read. Counts and times every call, can fail on demand.
- `FakeDatabase`: open and close are counted and written to a shared list of events.
- `RecordingHandler`: a job handler that records every call and the number of runs at once.
- `make_runner`: a `Runner` over the fakes, with the default A09 and A09a settings.

None of this proves anything about PostgreSQL (the integration tests do).
"""

import asyncio
import random
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta

from fanfeed.config.events_poll import EventsPollSettings
from fanfeed.config.lineups_poll import LineupsPollSettings
from fanfeed.config.links import LinksSettings
from fanfeed.config.runner import RunnerSettings, load_runner_settings
from fanfeed.config.scheduler import SchedulerSettings, load_scheduler_settings
from fanfeed.db.planning_matches import PlanningMatch
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import DatabaseUnavailableError
from fanfeed.domain.models import Match
from fanfeed.scheduler.due_jobs import JobKind
from fanfeed.scheduler.jobs import HandlerRegistry, JobContext, JobHandler, JobOutcome, JobResult
from fanfeed.scheduler.runner import Closer, Runner

START = datetime(2026, 12, 12, 14, 0, tzinfo=UTC)
LEAGUE = "made-up-league"
LOOP_TURNS_PER_SLEEP = 6


class FakeClock:
    """A made-up clock. `sleep` moves the time forward and yields to other tasks."""

    def __init__(self, start: datetime = START) -> None:
        self._now = start
        self.sleeps = 0

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)

    async def sleep(self, seconds: float) -> None:
        self.sleeps += 1
        self._now += timedelta(seconds=seconds)
        for _ in range(LOOP_TURNS_PER_SLEEP):
            await asyncio.sleep(0)


class FixedRandom:
    """A random source that always gives `value`."""

    def __init__(self, value: float) -> None:
        self._value = value

    def random(self) -> float:
        return self._value


def made_up_match(
    match_id: str,
    *,
    status: MatchStatus = MatchStatus.LIVE,
    kickoff: datetime | None = None,
    updated_at: datetime | None = None,
) -> PlanningMatch:
    """A made-up match. The default is live, kicked off 30 minutes before START."""
    kickoff_at = kickoff if kickoff is not None else START - timedelta(minutes=30)
    match = Match(
        id=match_id,
        league_id=LEAGUE,
        kickoff=kickoff_at,
        home_team_id=f"{match_id}-home",
        away_team_id=f"{match_id}-away",
        status=status,
        source=Source.FLASHSCORE,
        updated_at=updated_at if updated_at is not None else START,
    )
    return PlanningMatch(match=match, flashscore_match_id=f"fs-{match_id}")


class FakeReader:
    """The match list read. `matches` can be changed between calls. Records the time of each."""

    def __init__(self, matches: Sequence[PlanningMatch] = ()) -> None:
        self.matches = list(matches)
        self.calls: list[datetime] = []
        self.fail_with: Exception | None = None
        self.fail_calls = 0  # while above zero, each call fails and counts this down

    async def __call__(self, now: datetime) -> tuple[PlanningMatch, ...]:
        self.calls.append(now)
        if self.fail_calls > 0:
            self.fail_calls -= 1
            raise DatabaseUnavailableError("made-up: the database cannot be reached")
        if self.fail_with is not None:
            raise self.fail_with
        return tuple(self.matches)


class FakeDatabase:
    """The pool, as far as the runner opens and closes it. Writes to a shared event list."""

    def __init__(self, events: list[str] | None = None) -> None:
        self.events = events if events is not None else []
        self.open_calls = 0
        self.close_calls = 0

    async def open(self) -> None:
        self.open_calls += 1
        self.events.append("database.open")

    async def close(self) -> None:
        self.close_calls += 1
        self.events.append("database.close")


def recording_closer(events: list[str], name: str) -> Closer:
    async def close() -> None:
        events.append(name)

    return close


class RecordingHandler:
    """A handler that records its calls and how many runs overlap in time.

    `behavior(context)` may be set to run extra async code (wait on a gate, raise, ...). A
    handler with no behavior returns an ok result at once.
    """

    def __init__(
        self,
        behavior: Callable[[JobContext], Awaitable[JobResult | None]] | None = None,
    ) -> None:
        self.behavior = behavior
        self.calls: list[JobContext] = []
        self.running = 0
        self.max_running = 0
        self.cancelled = 0

    async def __call__(self, context: JobContext) -> JobResult:
        self.calls.append(context)
        self.running += 1
        self.max_running = max(self.max_running, self.running)
        try:
            if self.behavior is not None:
                result = await self.behavior(context)
                if result is not None:
                    return result
            return JobResult(JobOutcome.OK, {"calls": len(self.calls)})
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        finally:
            self.running -= 1

    def times(self) -> list[datetime]:
        return [call.now for call in self.calls]


def registry_of(handlers: dict[JobKind, JobHandler]) -> HandlerRegistry:
    registry = HandlerRegistry()
    for kind, handler in handlers.items():
        registry.register(kind, handler)
    return registry


class Setup:
    """A runner and the fakes around it."""

    def __init__(
        self,
        runner: Runner,
        clock: FakeClock,
        reader: FakeReader,
        database: FakeDatabase,
        events: list[str],
    ) -> None:
        self.runner = runner
        self.clock = clock
        self.reader = reader
        self.database = database
        self.events = events

    async def ticks(self, count: int, seconds: float = 2.0) -> None:
        """`count` ticks, `seconds` apart on the made-up clock (the first one is at once)."""
        for _ in range(count):
            await self.runner.tick()
            await self.clock.sleep(seconds)


def make_runner(
    handlers: dict[JobKind, JobHandler],
    *,
    matches: Sequence[PlanningMatch] = (),
    scheduler: SchedulerSettings | None = None,
    runner_settings: RunnerSettings | None = None,
    rng: random.Random | FixedRandom | None = None,
    clock: FakeClock | None = None,
    reader: FakeReader | None = None,
    events: list[str] | None = None,
    secrets: Sequence[str] = (),
    events_settings: EventsPollSettings | None = None,
    lineups_settings: LineupsPollSettings | None = None,
    links_settings: LinksSettings | None = None,
) -> Setup:
    shared = events if events is not None else []
    the_clock = clock if clock is not None else FakeClock()
    the_reader = reader if reader is not None else FakeReader(matches)
    database = FakeDatabase(shared)
    runner = Runner(
        settings=scheduler if scheduler is not None else load_scheduler_settings({}),
        runner_settings=runner_settings or load_runner_settings({}),
        handlers=registry_of(handlers),
        database=database,
        read_matches=the_reader,
        clock=the_clock,
        rng=rng if rng is not None else random.Random(7),
        fetcher_closers=[recording_closer(shared, "fetcher.close")],
        secrets=secrets,
        events_settings=events_settings,
        lineups_settings=lineups_settings,
        links_settings=links_settings,
    )
    return Setup(runner, the_clock, the_reader, database, shared)
