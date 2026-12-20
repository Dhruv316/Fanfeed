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
team whose events answer uses another spelling fails the check for THAT match only: it is counted
as a changed-format error (step 3, error isolation) and the other matches go on.

STATE. The `EventHoldState` per match, the round-robin position and the mismatch counters are
PRIVATE and in memory. A restart loses them and that is SAFE: holds start again, so a void or a
reinstate comes only after the configured number of polls after the restart, the groups start at
their first match, and a mismatch is reported only after the threshold again. All of it is
changed only AFTER the save succeeded, so a failed run leaves it as it was.

ERROR ISOLATION (A14d step 3). A typed source error for ONE match (blocked, timeout, changed
format, empty result, cool-down) makes NO decision for that match: its stored events and its hold
state stay as they were, it is counted under its own code, and the other matches go on.
    blocked, cool-down: the source will not answer again in this run (D12: never bypassed), so the
        REST of the run is skipped (`skipped_error`). The match that was blocked and the matches
        after it keep their turn: the position does not move past them.
    timeout, changed format, empty result, any other error of one match (counted as `other`): the
        match has had its turn (the position moves on, so one bad match cannot hold the queue) and
        it is never retried in the run.
    cancellation is NOT caught: it propagates (the runner's shutdown depends on it).
    a DATABASE error (the reads or the save) fails the run with a short safe text; the save is one
        transaction, so nothing is half written, and no private state changes.
The matches that succeeded are still saved in the ONE transaction at the end. A run in which every
request failed ends as `failed`, so `/health` shows it; any other run ends as `ok`.

MISMATCH COUNTER. `decide_event_updates` reports whether the valid goals of the source add up to
the match score (the A14 goal consistency report; goals voided by the rules are not valid goals,
so they never count). The handler counts, per match, the CONSECUTIVE polls in which the report
said `goals_vs_score_mismatch`. A consistent report or an unknown score resets the counter; a match
that leaves the read list drops it; a match that was not polled (error, cap, budget) keeps it.
When the counter reaches `events_mismatch_polls` (default 3) the mismatch is reported ONCE as a
problem (flag `goals_vs_score_problem` in the summary and one line in the log) and not again until
the counter has been reset. A mismatch never blocks, changes or holds anything.

LOGGING. The runner writes its one line per run. This handler adds ONE line (`events_poll_activity`)
only when the run inserted, updated, voided or reinstated events, held a change, raised a flag, hit
an error or reported a mismatch problem: internal match ids, counts, error codes and flag codes.
Nothing is logged for a run that changed nothing. Never a name, a body, a URL or a secret.

The handler never creates a match, a team or a mapping and never deletes. It is built by a factory
and registered under `events_poll` by the service wiring and by the `run` command, only when
`FANFEED_EVENTS_ENABLED` is true (and, in the service, only when the scheduler is switched on).
"""

from collections import Counter
from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final, Protocol

import structlog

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
from fanfeed.domain.errors import DatabaseError
from fanfeed.pipeline.save_events import plan_event_writes, stored_event_of
from fanfeed.scheduler.clock import RunnerClock, SystemClock
from fanfeed.scheduler.events_round_robin import (
    RoundRobinPosition,
    advance_position,
    order_matches,
)
from fanfeed.scheduler.jobs import JobContext, JobOutcome, JobResult
from fanfeed.scheduler.match_reader import ConnectionSource
from fanfeed.scheduler.source_error_codes import ERROR_CODES, STOPPING_CODES, error_code
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import EventRecord, SourceMatchRef
from fanfeed.validate.event_update import decide_event_updates
from fanfeed.validate.event_update_types import (
    EventHoldState,
    GoalConsistencyFlag,
    MatchContext,
)

SOURCE: Final = Source.FLASHSCORE
# The statements of one run: one read of matches, one read of events, at most one write.
MATCH_READ_QUERIES: Final = 1
EVENT_READ_QUERIES: Final = 1
MAX_WRITE_TRANSACTIONS: Final = 1
MAX_LOGGED_MATCH_IDS: Final = 20
PROBLEM_FLAG: Final = "goals_vs_score_problem"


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


@dataclass(frozen=True, slots=True)
class _Decided:
    """What deciding ONE match gave. Nothing of it is kept until the whole run is saved."""

    writes: tuple[EventWrite, ...]
    no_change: int
    held: int
    flag_codes: tuple[str, ...]
    hold_state: EventHoldState
    mismatch: bool


@dataclass(slots=True)
class _Run:
    """The tally of ONE run. The handler's private state is changed from it only after the save."""

    due: int = 0
    chosen: int = 0
    requests: int = 0
    polled: int = 0
    skipped_error: int = 0
    writes: list[EventWrite] = field(default_factory=list)
    no_change: int = 0
    held: int = 0
    flags: Counter[str] = field(default_factory=Counter)
    errors: Counter[str] = field(default_factory=Counter)
    turns: list[PollMatch] = field(default_factory=list)  # matches that used up their turn
    changed_ids: set[str] = field(default_factory=set)
    held_ids: set[str] = field(default_factory=set)
    flagged_ids: set[str] = field(default_factory=set)
    error_ids: set[str] = field(default_factory=set)
    hold_state: EventHoldState = field(default_factory=EventHoldState)
    mismatch: dict[str, int] = field(default_factory=dict)
    reported: set[str] = field(default_factory=set)
    new_problems: list[str] = field(default_factory=list)


class EventsPoll:
    """The handler of the `events_poll` kind. Owns the hold state, the position and the mismatch
    counters (all private, in memory, changed only after a successful save)."""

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
        self._threshold = poll_settings.events_mismatch_polls
        self._rules = rules
        self._clock = clock
        self._hold_state = EventHoldState()
        self._position = RoundRobinPosition()
        self._mismatch: dict[str, int] = {}
        self._reported: set[str] = set()
        self._log = structlog.get_logger("fanfeed.events")

    @property
    def hold_state(self) -> EventHoldState:
        """The hold state kept between runs (read only; a restart loses it, safely)."""
        return self._hold_state

    @property
    def position(self) -> RoundRobinPosition:
        """The round-robin position kept between runs (read only; a restart loses it, safely)."""
        return self._position

    @property
    def mismatch_counters(self) -> dict[str, int]:
        """A copy of the consecutive mismatch polls per match id (a restart loses them, safely)."""
        return dict(self._mismatch)

    async def __call__(self, context: JobContext) -> JobResult:
        started = self._clock.now()
        run = _Run(hold_state=self._hold_state, mismatch=dict(self._mismatch))
        run.reported = set(self._reported)
        try:
            matches, stored = await self._read(context.now)
            run.due = len(matches)
            chosen = order_matches(matches, self._position)[: self._cap]
            run.chosen = len(chosen)
            await self._poll_chosen(context, chosen, stored, started, run)
            counts = EventApplyCounts()
            if run.writes:
                async with self._stores.open_store() as store:
                    counts = await store.apply_writes(run.writes)
        except DatabaseError as error:
            return self._database_failed(error, run)
        self._commit(run, matches)
        self._log_activity(run, counts)
        return self._result(run, counts)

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

    async def _poll_chosen(
        self,
        context: JobContext,
        chosen: Sequence[PollMatch],
        stored: dict[str, tuple[StoredEventRow, ...]],
        started: datetime,
        run: _Run,
    ) -> None:
        """(c) to (e): one request and one decision per match. An error stays with its match."""
        for index, match in enumerate(chosen):
            if run.requests and self._clock.now() - started >= self._budget:
                break
            run.requests += 1
            try:
                parsed = await self._poll_one(match)
                decided = self._decide(context, match, stored, parsed, run.hold_state)
            except Exception as error:  # CancelledError is not an Exception: it propagates
                code = error_code(error)
                run.errors[code] += 1
                run.error_ids.add(match.match_id)
                if code in STOPPING_CODES:
                    run.skipped_error = len(chosen) - index - 1
                    return
                run.turns.append(match)
                continue
            run.turns.append(match)
            run.polled += 1
            self._merge(run, match, decided)

    async def _poll_one(self, match: PollMatch) -> ParseResult[EventRecord]:
        """(d): ONE request for ONE match, no retry (the resilience layer retries)."""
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
    ) -> _Decided:
        """(e) and the planning half of (f): decide one match. PURE: nothing is changed."""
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
        codes = [code.value for decision in result.decisions for code in decision.flag_codes]
        codes += [flag.code.value for flag in result.flags]
        report = result.consistency
        mismatch = report is not None and report.flag is GoalConsistencyFlag.GOALS_VS_SCORE_MISMATCH
        return _Decided(
            writes=tuple(plan.writes),
            no_change=plan.no_change,
            held=plan.held,
            flag_codes=tuple(codes),
            hold_state=result.hold_state,
            mismatch=mismatch,
        )

    def _merge(self, run: _Run, match: PollMatch, decided: _Decided) -> None:
        """Take the decision of one match into the run tally and count its goal mismatch."""
        match_id = match.match_id
        run.writes.extend(decided.writes)
        run.no_change += decided.no_change
        run.held += decided.held
        run.flags.update(decided.flag_codes)
        run.hold_state = decided.hold_state
        if decided.writes:
            run.changed_ids.add(match_id)
        if decided.held:
            run.held_ids.add(match_id)
        if decided.flag_codes:
            run.flagged_ids.add(match_id)
        if not decided.mismatch:  # consistent, or the score is unknown: the count starts again
            run.mismatch.pop(match_id, None)
            run.reported.discard(match_id)
            return
        polls = run.mismatch.get(match_id, 0) + 1
        run.mismatch[match_id] = polls
        if polls >= self._threshold and match_id not in run.reported:
            run.reported.add(match_id)
            run.new_problems.append(match_id)

    def _commit(self, run: _Run, matches: Sequence[PollMatch]) -> None:
        """(g): keep the new private state, after the save. Gone matches are dropped."""
        due = {match.match_id for match in matches}
        state = run.hold_state
        self._hold_state = EventHoldState(
            holds=tuple(hold for hold in state.holds if hold.match_id in due),
            empty_lists=tuple(entry for entry in state.empty_lists if entry.match_id in due),
        )
        self._position = advance_position(self._position, run.turns, matches)
        self._mismatch = {key: polls for key, polls in run.mismatch.items() if key in due}
        self._reported = {key for key in run.reported if key in self._mismatch}

    def _log_activity(self, run: _Run, counts: EventApplyCounts) -> None:
        """ONE line, only when the run wrote, held, flagged, hit an error or found a problem."""
        wrote = counts.inserted + counts.updated + counts.voided + counts.reinstated > 0
        if not (wrote or run.held or run.flags or run.errors or run.new_problems):
            return
        involved = sorted(run.changed_ids | run.held_ids | run.flagged_ids | run.error_ids)
        self._log.info(
            "events_poll_activity",
            inserted=counts.inserted,
            updated=counts.updated,
            voided=counts.voided,
            reinstated=counts.reinstated,
            held=run.held,
            errors={code: run.errors[code] for code in ERROR_CODES if run.errors[code]},
            skipped_error=run.skipped_error,
            flags=sorted(run.flags),
            match_ids=involved[:MAX_LOGGED_MATCH_IDS],
            match_ids_more=max(0, len(involved) - MAX_LOGGED_MATCH_IDS),
            mismatch_problem_match_ids=sorted(run.new_problems)[:MAX_LOGGED_MATCH_IDS],
        )

    def _summary(
        self, run: _Run, counts: EventApplyCounts, *, wrote: bool, problems: int, counted: int
    ) -> dict[str, int | str]:
        """(h): counts and flag codes only. No name, body, URL or secret can get in."""
        attempted = run.requests
        summary: dict[str, int | str] = {
            "due": run.due,
            "polled": run.polled,
            "requests": attempted,
            "skipped_cap": run.due - run.chosen,
            "skipped_budget": run.chosen - attempted - run.skipped_error,
            "skipped_error": run.skipped_error,
            "inserted": counts.inserted,
            "updated": counts.updated,
            "voided": counts.voided,
            "reinstated": counts.reinstated,
            "unchanged": counts.unchanged,
            "not_found": counts.not_found,
            "no_change": run.no_change,
            "held": run.held,
            "write_transactions": 1 if wrote else 0,
        }
        for code in ERROR_CODES:
            summary[f"errors_{code}"] = run.errors[code]
        summary["mismatch_counted"] = counted
        summary["mismatch_in_problem"] = problems
        flags = Counter(run.flags)
        if run.new_problems:
            flags[PROBLEM_FLAG] = len(run.new_problems)
        for code, number in sorted(flags.items()):
            summary[f"flag_{code}"] = number
        return summary

    def _result(self, run: _Run, counts: EventApplyCounts) -> JobResult:
        summary = self._summary(
            run,
            counts,
            wrote=bool(run.writes),
            problems=len(self._reported),
            counted=len(self._mismatch),
        )
        total = sum(run.errors.values())
        if run.requests and run.polled == 0 and total:
            words = ", ".join(
                f"{code} {run.errors[code]}" for code in ERROR_CODES if run.errors[code]
            )
            return JobResult(
                JobOutcome.FAILED, summary, (f"events poll: every request failed ({words})",)
            )
        return JobResult(JobOutcome.OK, summary)

    def _database_failed(self, error: DatabaseError, run: _Run) -> JobResult:
        """A database error: nothing was written (one transaction), the state is as it was."""
        summary = self._summary(
            run,
            EventApplyCounts(),
            wrote=False,
            problems=len(self._reported),
            counted=len(self._mismatch),
        )
        line = f"events poll failed: database error ({type(error).__name__})"
        return JobResult(JobOutcome.FAILED, summary, (line,))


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
