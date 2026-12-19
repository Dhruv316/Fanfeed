"""The events poll handler CORE (A14d step 2): the job kind `events_poll`, one run per poll.

ONE REQUEST SERVES ONE MATCH. The Flashscore events answer holds the events of ONE match (A13), so
the job is one source-level job (A14d step 1) and one run polls the due matches in turn.

THE STEPS OF ONE RUN
(a) READ the matches to poll, in ONE query: live, half time, or finished and still inside the grace
    time (`window_grace_seconds`, the planner's number) with a Flashscore `match` mapping. Each
    comes with its internal ids, the Flashscore match id, the team names and the stored score.
(b) READ the stored events of ALL those matches for the source flashscore, in ONE query (the A14c
    read). No query at all when no match is due.
(c) CHOOSE the matches: live and half time first, then finished-in-grace, each group in round-robin
    order from the saved position (`events_round_robin.py`), at most `events_max_matches_per_run`.
(d) POLL the chosen matches ONE AT A TIME, one request each, no retry here (the resilience layer
    under the adapter retries). Before every request but the first, the run looks at the injected
    clock: when the time budget (`events_run_budget_seconds`) is used up it starts no new request.
    The first request is always made, so a slow read can never leave a run with no progress.
(e) DECIDE each polled match with `decide_event_updates` (A14, pure): the match context, its stored
    events, the parse result (complete), the match's hold state and `now`.
(f) SAVE all decisions of the run in ONE transaction: the writes of every match come from the A14c
    save step's pure planner (`plan_event_writes`, which also checks the teams) and go to the
    repository in ONE `apply_writes` call. A run in which nothing changed opens no write at all.
    A held decision is never written, nothing is ever deleted.
(g) KEEP the new hold states and the new round-robin position, after the save. The hold state of a
    match that is no longer in the read list is dropped.
(h) RETURN a SAFE summary: counts and flag codes with counts, never a name, a body or a URL.

QUERIES PER RUN: one read of matches, one read of events (none when no match is due) and at most
one write transaction, whether 2 or 12 matches are polled. The database connection is closed
between the reads and the save: it is never held while a request is waiting.

TEAM NAMES. The adapter compares the names it is given with the names in the answer and raises
`SourceFormatError` when they differ. The handler passes the OFFICIAL names (`teams.name`, D28:
Flashscore's own spelling), read in the matches query. It does not read `team_aliases`: an alias
is another spelling that Flashscore also uses somewhere (for example a second spelling in another
kind of answer), and nothing observed says which spelling the events answer uses for a team; the
only evidence (the real events sample against the fixtures feed) shows the official spelling. A
team whose events answer uses another spelling fails the check and the run (see TEMPORARY).

STATE. The `EventHoldState` per match and the round-robin position are PRIVATE and in memory. A
restart loses them and that is SAFE: holds start again, so a void or a reinstate comes only after
the configured number of polls after the restart, and the groups start at their first match.

TEMPORARY (step 3 replaces it): any error from the adapter for a match, and any other error of the
run, propagates out of the run UNCHANGED. Nothing is written (the save is at the end) and neither
the hold state nor the position changes, so the next run starts again at the same match. Step 3
adds error isolation (a typed error for one match does not stop the others), the goals-versus-score
mismatch counter, the extra log line, the health addition and the registration. Not built here.

The handler never creates a match, a team or a mapping. It is built by a factory and NOT
registered anywhere: no events are polled by the service in this step.
"""

from collections import Counter
from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime, timedelta
from typing import Final, Protocol

from fanfeed.config.event_update import EventUpdateSettings, load_event_update_settings
from fanfeed.config.events_poll import (
    EventsPollSettings,
    events_run_budget_seconds,
    load_events_poll_settings,
)
from fanfeed.config.scheduler import SchedulerSettings, load_scheduler_settings
from fanfeed.db.event_store import DatabaseEventStore
from fanfeed.db.events_poll_matches import PollMatch, list_matches_to_poll
from fanfeed.db.match_events import EventApplyCounts, EventWrite, StoredEventRow
from fanfeed.db.repositories import Connection
from fanfeed.domain.enums import Source
from fanfeed.pipeline.save_events import plan_event_writes, stored_event_of
from fanfeed.scheduler.clock import RunnerClock, SystemClock
from fanfeed.scheduler.events_round_robin import (
    RoundRobinPosition,
    advance_position,
    order_matches,
)
from fanfeed.scheduler.jobs import JobContext, JobOutcome, JobResult
from fanfeed.scheduler.match_reader import ConnectionSource
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import EventRecord, SourceMatchRef
from fanfeed.validate.event_update import decide_event_updates
from fanfeed.validate.event_update_types import EventHoldState, MatchContext

SOURCE: Final = Source.FLASHSCORE
# The statements of one run: one read of matches, one read of events, at most one write.
MATCH_READ_QUERIES: Final = 1
EVENT_READ_QUERIES: Final = 1
MAX_WRITE_TRANSACTIONS: Final = 1


class EventsSource(Protocol):
    """The events adapter (the Flashscore one fits). One request per call."""

    @property
    def source(self) -> Source: ...

    async def fetch_events(
        self,
        match: SourceMatchRef,
        home_team_name: str | None = None,
        away_team_name: str | None = None,
    ) -> ParseResult[EventRecord]: ...


class EventsPollStore(Protocol):
    """The database side of one connection: the two reads and the one write of a run."""

    async def read_poll_matches(self, now: datetime, grace: timedelta) -> tuple[PollMatch, ...]: ...

    async def read_events(
        self, source: Source, match_ids: Sequence[str]
    ) -> dict[str, tuple[StoredEventRow, ...]]: ...

    async def apply_writes(self, writes: Sequence[EventWrite]) -> EventApplyCounts: ...


class EventsStoreSource(Protocol):
    """Opens the database side of one step: one connection, closed again when the step is done."""

    def open_store(self) -> AbstractAsyncContextManager[EventsPollStore]: ...


class DatabaseEventsPollStore:
    """The real `EventsPollStore` on an open connection: the three existing functions."""

    def __init__(self, conn: Connection) -> None:
        self._conn = conn
        self._events = DatabaseEventStore(conn)

    async def read_poll_matches(self, now: datetime, grace: timedelta) -> tuple[PollMatch, ...]:
        return await list_matches_to_poll(self._conn, now=now, grace=grace)

    async def read_events(
        self, source: Source, match_ids: Sequence[str]
    ) -> dict[str, tuple[StoredEventRow, ...]]:
        return await self._events.read_events(source, match_ids)

    async def apply_writes(self, writes: Sequence[EventWrite]) -> EventApplyCounts:
        return await self._events.apply_writes(writes)


class DatabaseEventsStoreSource:
    """The real `EventsStoreSource`: a pooled connection around the store, one per step."""

    def __init__(self, database: ConnectionSource) -> None:
        self._database = database

    @asynccontextmanager
    async def open_store(self) -> AsyncIterator[EventsPollStore]:
        async with self._database.connection() as conn:
            yield DatabaseEventsPollStore(conn)


class EventsPoll:
    """The handler of the `events_poll` kind. Owns the hold state and the position (private)."""

    def __init__(
        self,
        *,
        stores: EventsStoreSource,
        adapter: EventsSource,
        scheduler_settings: SchedulerSettings,
        poll_settings: EventsPollSettings,
        rules: EventUpdateSettings,
        clock: RunnerClock,
    ) -> None:
        if adapter.source is not SOURCE:
            raise ValueError("the events poll reads the matches of Flashscore only")
        self._stores = stores
        self._adapter = adapter
        self._grace = timedelta(seconds=scheduler_settings.window_grace_seconds)
        self._budget = timedelta(
            seconds=events_run_budget_seconds(scheduler_settings, poll_settings)
        )
        self._cap = poll_settings.events_max_matches_per_run
        self._rules = rules
        self._clock = clock
        self._hold_state = EventHoldState()
        self._position = RoundRobinPosition()

    @property
    def hold_state(self) -> EventHoldState:
        """The hold state kept between runs (read only; a restart loses it, safely)."""
        return self._hold_state

    @property
    def position(self) -> RoundRobinPosition:
        """The round-robin position kept between runs (read only; a restart loses it, safely)."""
        return self._position

    async def __call__(self, context: JobContext) -> JobResult:
        started = self._clock.now()
        matches, stored = await self._read(context.now)
        chosen = order_matches(matches, self._position)[: self._cap]
        state = self._hold_state
        served: list[PollMatch] = []
        writes: list[EventWrite] = []
        tally: Counter[str] = Counter()
        flags: Counter[str] = Counter()
        for match in chosen:
            if served and self._clock.now() - started >= self._budget:
                break
            parsed = await self._poll_one(match)
            served.append(match)
            state = self._decide(context, match, stored, parsed, state, writes, tally, flags)
        counts = EventApplyCounts()
        if writes:
            async with self._stores.open_store() as store:
                counts = await store.apply_writes(writes)
        due = {match.match_id for match in matches}
        self._hold_state = EventHoldState(
            holds=tuple(hold for hold in state.holds if hold.match_id in due),
            empty_lists=tuple(entry for entry in state.empty_lists if entry.match_id in due),
        )
        self._position = advance_position(self._position, served, matches)
        return self._result(len(matches), served, len(chosen), counts, tally, flags, bool(writes))

    async def _read(
        self, now: datetime
    ) -> tuple[tuple[PollMatch, ...], dict[str, tuple[StoredEventRow, ...]]]:
        """(a) and (b): the two reads, on one connection that is closed before any request."""
        async with self._stores.open_store() as store:
            matches = await store.read_poll_matches(now, self._grace)
            if not matches:
                return matches, {}
            stored = await store.read_events(SOURCE, [match.match_id for match in matches])
        return matches, stored

    async def _poll_one(self, match: PollMatch) -> ParseResult[EventRecord]:
        """(d): ONE request for ONE match. An error propagates unchanged (TEMPORARY, step 3)."""
        reference = SourceMatchRef(source=SOURCE, match_id=match.flashscore_match_id)
        return await self._adapter.fetch_events(
            reference, match.home_team_name, match.away_team_name
        )

    def _decide(
        self,
        context: JobContext,
        match: PollMatch,
        stored: dict[str, tuple[StoredEventRow, ...]],
        parsed: ParseResult[EventRecord],
        state: EventHoldState,
        writes: list[EventWrite],
        tally: Counter[str],
        flags: Counter[str],
    ) -> EventHoldState:
        """(e) and the planning half of (f): decide one match and collect its writes."""
        events_context = MatchContext(
            match_id=match.match_id,
            home_team_id=match.home_team_id,
            away_team_id=match.away_team_id,
            home_team_name=match.home_team_name,
            away_team_name=match.away_team_name,
            home_score=match.home_score,
            away_score=match.away_score,
        )
        rows = tuple(stored_event_of(row) for row in stored.get(match.match_id, ()))
        result = decide_event_updates(
            events_context,
            rows,
            parsed.records,
            source=SOURCE,
            complete=True,
            hold_state=state,
            now=context.now,
            settings=self._rules,
        )
        plan = plan_event_writes(
            result.decisions,
            context=events_context,
            source=SOURCE,
            now=context.now,
            records=parsed.records,
        )
        writes.extend(plan.writes)
        tally["no_change"] += plan.no_change
        tally["held"] += plan.held
        for decision in result.decisions:
            flags.update(code.value for code in decision.flag_codes)
        flags.update(flag.code.value for flag in result.flags)
        return result.hold_state

    @staticmethod
    def _result(
        due: int,
        served: Sequence[PollMatch],
        chosen: int,
        counts: EventApplyCounts,
        tally: Counter[str],
        flags: Counter[str],
        wrote: bool,
    ) -> JobResult:
        """(h): counts and flag codes only. No name, body, URL or secret can get in."""
        summary: dict[str, int | str] = {
            "due": due,
            "polled": len(served),
            "requests": len(served),
            "skipped_cap": due - chosen,
            "skipped_budget": chosen - len(served),
            "inserted": counts.inserted,
            "updated": counts.updated,
            "voided": counts.voided,
            "reinstated": counts.reinstated,
            "unchanged": counts.unchanged,
            "not_found": counts.not_found,
            "no_change": tally["no_change"],
            "held": tally["held"],
            "write_transactions": 1 if wrote else 0,
        }
        for code, number in sorted(flags.items()):
            summary[f"flag_{code}"] = number
        return JobResult(JobOutcome.OK, summary)


def build_events_poll_handler(
    *,
    database: ConnectionSource,
    adapter: EventsSource,
    poll_settings: EventsPollSettings | None = None,
    scheduler_settings: SchedulerSettings | None = None,
    rules: EventUpdateSettings | None = None,
    clock: RunnerClock | None = None,
) -> EventsPoll:
    """The factory: the shared pool, the events adapter and the settings give the handler.

    Settings not given are read from the environment. The clock (for the time budget) defaults to
    the real one. Nothing is opened here: the pool and the adapter belong to the runner. The
    handler is NOT registered by this function.
    """
    return EventsPoll(
        stores=DatabaseEventsStoreSource(database),
        adapter=adapter,
        scheduler_settings=(
            scheduler_settings if scheduler_settings is not None else load_scheduler_settings()
        ),
        poll_settings=poll_settings if poll_settings is not None else load_events_poll_settings(),
        rules=rules if rules is not None else load_event_update_settings(),
        clock=clock if clock is not None else SystemClock(),
    )
