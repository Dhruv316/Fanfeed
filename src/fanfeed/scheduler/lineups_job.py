"""The lineups poll handler (A14b): the job kind `lineups_poll`, one run per poll.

One source-level job; one request serves one match. THE STEPS OF ONE RUN:
(a) READ the matches in the lineup window in ONE query (`db/lineups_poll_matches.py`): not
    started, kickoff between now - grace and now + lead.
(b) READ the stored lineups (source flashscore) of those with a Flashscore id in ONE query.
(c) CHOOSE, see below.
(d) POLL the chosen matches ONE AT A TIME, one request each, no retry here. Before every request
    but the first the injected clock is checked: after `lineups_run_budget_seconds` no new request
    starts. A request still running at budget + 5 s is cut off and counted as `timeout`, so the run
    can save before the runner's job time limit.
(e) DECIDE each answer with `decide_lineup_update` (A14a, pure).
(f) SAVE the writes of all matches in ONE transaction (none when nothing changed).
(g) KEEP the private state, only after the save.

WHO IS CHOSEN
- A match WITHOUT stored entries: every run.
- A match WITH stored entries: only when its last poll is at least the watch interval old (after a
  restart it is polled again, which is safe), and never after its kickoff.
- A match with a PENDING HOLD (a removal waiting for confirmation) that has not kicked off: every
  run, ahead of the others, whatever the watch interval. Without this the hold (it expires after
  `lineup_hold_expiry_seconds`, 600 s) would expire before the next watch poll and no removal
  would ever be confirmed.
The others go round-robin in match id order, starting after the last one served. At most
`lineups_max_matches_per_run` are chosen.

A PREDICTED LINEUP IS NEVER STORED. The parser gives no records for it. If an adapter ever gave
records with the outcome predicted or absent, they are thrown away, the answer is treated as
absent and `lineup_outcome_conflict` is flagged.

STATE, private and in memory: the hold state, the last poll time per match, the last availability
per match, the round-robin cursor. Losing it (a restart) is safe: stored matches are polled again
at once and holds start again, so a removal comes later, never earlier.

ERRORS are isolated as in the events poll (A14d): a typed source error for one match writes
nothing for it and the others go on; blocked or cool-down stops the rest of the run (D12); a
database error fails the run with a safe text and changes no state.

LOGGING. One line (`lineups_poll_activity`) only when a run inserted, updated, removed or held
entries, raised a flag other than `lineup_not_official` (that one repeats at every poll before a
lineup is published), newly found a match without a source id, or saw a match's availability
change. Internal match ids, counts and flag codes only.

SUMMARY. Counts only. A flag count is the number of MATCHES that raised the code in the run.
`in_window` = `polled` + `skipped_cap` + `skipped_budget` + `skipped_throttled` +
`skipped_error` + the errors + `flag_no_source_id`.

The handler never creates a match, a team or a mapping.
"""

import asyncio
from collections import Counter
from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Final, Protocol

import structlog

from fanfeed.config.lineup_update import LineupUpdateSettings, load_lineup_update_settings
from fanfeed.config.lineups_poll import LineupsPollSettings, load_lineups_poll_settings
from fanfeed.db.lineup_store import DatabaseLineupStore
from fanfeed.db.lineups_poll_matches import LineupPollMatch, list_matches_for_lineups
from fanfeed.db.match_lineups import LineupApplyCounts, LineupWrite, StoredLineupRow
from fanfeed.db.repositories import Connection
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import DatabaseError
from fanfeed.pipeline.save_lineups import plan_lineup_writes, stored_lineup_of
from fanfeed.scheduler.clock import RunnerClock, SystemClock
from fanfeed.scheduler.jobs import JobContext, JobOutcome, JobResult
from fanfeed.scheduler.match_reader import ConnectionSource
from fanfeed.scheduler.source_error_codes import ERROR_CODES, STOPPING_CODES, error_code
from fanfeed.sources.parsing import LineupAvailability, ParseResult
from fanfeed.sources.records import LineupEntryRecord, SourceMatchRef
from fanfeed.validate.lineup_update import decide_lineup_update
from fanfeed.validate.lineup_update_flags import LineupFlagCode
from fanfeed.validate.lineup_update_types import LineupHoldState, LineupMatchContext

SOURCE: Final = Source.FLASHSCORE
# The statements of one run: one read of matches, one read of lineups, at most one write.
MATCH_READ_QUERIES: Final = 1
LINEUP_READ_QUERIES: Final = 1
MAX_WRITE_TRANSACTIONS: Final = 1
MAX_LOGGED_MATCH_IDS: Final = 20
# A request still running this long after the run budget is cut off.
REQUEST_MARGIN: Final = timedelta(seconds=5)
OUTCOME_CONFLICT_FLAG: Final = "lineup_outcome_conflict"
NO_SOURCE_ID_FLAG: Final = "no_source_id"


class LineupsSource(Protocol):
    """The lineups adapter (the Flashscore one fits). One request per call."""

    @property
    def source(self) -> Source: ...

    async def fetch_lineups(
        self,
        match: SourceMatchRef,
        home_team_name: str | None = None,
        away_team_name: str | None = None,
    ) -> ParseResult[LineupEntryRecord]: ...


class LineupsPollStore(Protocol):
    """The database side of one connection: the two reads and the one write of a run."""

    async def read_poll_matches(
        self, now: datetime, lead: timedelta, grace: timedelta
    ) -> tuple[LineupPollMatch, ...]: ...

    async def read_lineups(
        self, source: Source, match_ids: Sequence[str]
    ) -> dict[str, tuple[StoredLineupRow, ...]]: ...

    async def apply_writes(self, writes: Sequence[LineupWrite]) -> LineupApplyCounts: ...


class LineupsStoreSource(Protocol):
    """Opens the database side of one step: one connection, closed again when the step is done."""

    def open_store(self) -> AbstractAsyncContextManager[LineupsPollStore]: ...


class DatabaseLineupsPollStore:
    """The real `LineupsPollStore` on an open connection."""

    def __init__(self, conn: Connection) -> None:
        self._conn = conn
        self._lineups = DatabaseLineupStore(conn)

    async def read_poll_matches(
        self, now: datetime, lead: timedelta, grace: timedelta
    ) -> tuple[LineupPollMatch, ...]:
        return await list_matches_for_lineups(self._conn, now=now, lead=lead, grace=grace)

    async def read_lineups(
        self, source: Source, match_ids: Sequence[str]
    ) -> dict[str, tuple[StoredLineupRow, ...]]:
        return await self._lineups.read_lineups(source, match_ids)

    async def apply_writes(self, writes: Sequence[LineupWrite]) -> LineupApplyCounts:
        return await self._lineups.apply_writes(writes)


class DatabaseLineupsStoreSource:
    """The real `LineupsStoreSource`: a pooled connection around the store, one per step."""

    def __init__(self, database: ConnectionSource) -> None:
        self._database = database

    @asynccontextmanager
    async def open_store(self) -> AsyncIterator[LineupsPollStore]:
        async with self._database.connection() as conn:
            yield DatabaseLineupsPollStore(conn)


@dataclass(slots=True)
class _Run:
    """The tally of ONE run. The handler's private state is changed from it only after the save."""

    hold_state: LineupHoldState
    in_window: int = 0
    requests: int = 0
    polled: int = 0
    skipped_cap: int = 0
    skipped_budget: int = 0
    skipped_throttled: int = 0
    skipped_error: int = 0
    no_source: set[str] = field(default_factory=set)
    writes: list[LineupWrite] = field(default_factory=list)
    held: int = 0
    no_change: int = 0
    availability: Counter[str] = field(default_factory=Counter)
    flags: Counter[str] = field(default_factory=Counter)
    errors: Counter[str] = field(default_factory=Counter)
    last_polled: dict[str, datetime] = field(default_factory=dict)
    last_availability: dict[str, str] = field(default_factory=dict)
    cursor: str | None = None
    logged_ids: set[str] = field(default_factory=set)
    availability_changed: int = 0
    noteworthy: bool = False


class LineupsPoll:
    """The handler of the `lineups_poll` kind. Its state is private and in memory."""

    def __init__(
        self,
        *,
        stores: LineupsStoreSource,
        adapter: LineupsSource,
        poll_settings: LineupsPollSettings,
        rules: LineupUpdateSettings,
        clock: RunnerClock,
    ) -> None:
        if adapter.source is not SOURCE:
            raise ValueError("the lineups poll reads the matches of Flashscore only")
        self._stores = stores
        self._adapter = adapter
        self._rules = rules
        self._clock = clock
        self._lead = timedelta(seconds=poll_settings.lineups_window_before_kickoff_seconds)
        self._grace = timedelta(seconds=poll_settings.lineups_grace_after_kickoff_seconds)
        self._watch = timedelta(seconds=poll_settings.lineups_watch_interval_seconds)
        self._budget = timedelta(seconds=poll_settings.lineups_run_budget_seconds)
        self._cap = poll_settings.lineups_max_matches_per_run
        self._hold_expiry = timedelta(seconds=rules.lineup_hold_expiry_seconds)
        self._hold_state = LineupHoldState()
        self._last_polled: dict[str, datetime] = {}
        self._availability: dict[str, str] = {}
        self._cursor: str | None = None
        self._no_source: set[str] = set()
        self._log = structlog.get_logger("fanfeed.lineups")

    @property
    def hold_state(self) -> LineupHoldState:
        """The hold state kept between runs (read only; a restart loses it, safely)."""
        return self._hold_state

    async def __call__(self, context: JobContext) -> JobResult:
        started = self._clock.now()
        run = _Run(
            hold_state=self._hold_state,
            last_polled=dict(self._last_polled),
            last_availability=dict(self._availability),
            cursor=self._cursor,
        )
        try:
            matches, stored = await self._read(context.now)
            run.in_window = len(matches)
            chosen = self._choose(context.now, matches, stored, run)
            await self._poll_chosen(context, chosen, stored, started, run)
            counts = LineupApplyCounts()
            if run.writes:
                async with self._stores.open_store() as store:
                    counts = await store.apply_writes(run.writes)
        except DatabaseError as error:
            line = f"lineups poll failed: database error ({type(error).__name__})"
            summary = self._summary(run, LineupApplyCounts(), wrote=False)
            return JobResult(JobOutcome.FAILED, summary, (line,))
        new_no_source = run.no_source - self._no_source
        self._commit(run, matches)
        self._log_activity(run, counts, new_no_source)
        return self._result(run, counts)

    async def _read(
        self, now: datetime
    ) -> tuple[tuple[LineupPollMatch, ...], dict[str, tuple[StoredLineupRow, ...]]]:
        """(a) and (b): the two reads, on one connection that is closed before any request."""
        async with self._stores.open_store() as store:
            matches = await store.read_poll_matches(now, self._lead, self._grace)
            ids = [match.match_id for match in matches if match.flashscore_match_id is not None]
            if not ids:
                return matches, {}
            stored = await store.read_lineups(SOURCE, ids)
        return matches, stored

    def _choose(
        self,
        now: datetime,
        matches: Sequence[LineupPollMatch],
        stored: dict[str, tuple[StoredLineupRow, ...]],
        run: _Run,
    ) -> list[tuple[LineupPollMatch, bool]]:
        """(c): the matches of this run in serving order, each with "is it a pending hold"."""
        pending = {
            hold.match_id
            for hold in self._hold_state.holds
            if now - hold.since <= self._hold_expiry
        }
        first: list[LineupPollMatch] = []
        rest: list[LineupPollMatch] = []
        for match in sorted(matches, key=lambda item: item.match_id):
            match_id = match.match_id
            if match.flashscore_match_id is None:
                run.no_source.add(match_id)
                continue
            if not stored.get(match_id):
                rest.append(match)
                continue
            if now > match.kickoff:
                run.skipped_throttled += 1
                continue
            last = run.last_polled.get(match_id)
            if match_id in pending:
                first.append(match)
            elif last is None or now - last >= self._watch:
                rest.append(match)
            else:
                run.skipped_throttled += 1
        cursor = run.cursor
        if cursor is not None:
            rest = [m for m in rest if m.match_id > cursor] + [
                m for m in rest if m.match_id <= cursor
            ]
        ordered = [(match, True) for match in first] + [(match, False) for match in rest]
        run.skipped_cap = max(0, len(ordered) - self._cap)
        return ordered[: self._cap]

    async def _poll_chosen(
        self,
        context: JobContext,
        chosen: Sequence[tuple[LineupPollMatch, bool]],
        stored: dict[str, tuple[StoredLineupRow, ...]],
        started: datetime,
        run: _Run,
    ) -> None:
        """(d) and (e): one request and one decision per match. An error stays with its match."""
        for index, (match, priority) in enumerate(chosen):
            elapsed = self._clock.now() - started
            if run.requests and elapsed >= self._budget:
                run.skipped_budget = len(chosen) - index
                return
            run.requests += 1
            limit = max(self._budget + REQUEST_MARGIN - elapsed, REQUEST_MARGIN)
            try:
                async with asyncio.timeout(limit.total_seconds()):
                    parsed = await self._poll_one(match)
                self._decide(context, match, stored, parsed, run)
            except Exception as error:  # CancelledError is not an Exception: it propagates
                code = "timeout" if isinstance(error, TimeoutError) else error_code(error)
                run.errors[code] += 1
                if code in STOPPING_CODES:
                    run.skipped_error = len(chosen) - index - 1
                    return
            else:
                run.polled += 1
            run.last_polled[match.match_id] = context.now
            if not priority:
                run.cursor = match.match_id

    async def _poll_one(self, match: LineupPollMatch) -> ParseResult[LineupEntryRecord]:
        assert match.flashscore_match_id is not None  # _choose leaves the others out
        reference = SourceMatchRef(source=SOURCE, match_id=match.flashscore_match_id)
        return await self._adapter.fetch_lineups(
            reference, match.home_team_name, match.away_team_name
        )

    def _decide(
        self,
        context: JobContext,
        match: LineupPollMatch,
        stored: dict[str, tuple[StoredLineupRow, ...]],
        parsed: ParseResult[LineupEntryRecord],
        run: _Run,
    ) -> None:
        """(e): decide one match and add it to the run tally. Nothing is written here."""
        conflict = bool(parsed.records) and parsed.availability in (
            LineupAvailability.PREDICTED,
            LineupAvailability.ABSENT,
        )
        if conflict:
            parsed = replace(parsed, records=(), availability=LineupAvailability.ABSENT)
        lineup_context = LineupMatchContext(
            match_id=match.match_id,
            status=match.status,
            kickoff=match.kickoff,
            home_team_id=match.home_team_id,
            away_team_id=match.away_team_id,
            home_team_name=match.home_team_name,
            away_team_name=match.away_team_name,
        )
        # The later of the planned time and the clock: a removal is never allowed too late.
        now = max(context.now, self._clock.now())
        result = decide_lineup_update(
            lineup_context,
            tuple(stored_lineup_of(row) for row in stored.get(match.match_id, ())),
            parsed,
            hold_state=run.hold_state,
            now=now,
            settings=self._rules,
        )
        plan = plan_lineup_writes(result.decisions, context=lineup_context, source=SOURCE, now=now)
        run.hold_state = result.hold_state
        run.writes.extend(plan.writes)
        run.held += plan.held
        run.no_change += plan.no_change

        codes = {code.value for decision in result.decisions for code in decision.flag_codes}
        codes |= {flag.code.value for flag in result.flags}
        if conflict:
            codes.add(OUTCOME_CONFLICT_FLAG)
        run.flags.update(codes)
        availability = result.availability.value
        run.availability[availability] += 1
        before = run.last_availability.get(match.match_id)
        changed = before is not None and before != availability
        run.availability_changed += changed
        run.last_availability[match.match_id] = availability
        notable = codes - {LineupFlagCode.LINEUP_NOT_OFFICIAL.value}
        if plan.writes or plan.held or notable or changed:
            run.noteworthy = True
            run.logged_ids.add(match.match_id)

    def _commit(self, run: _Run, matches: Sequence[LineupPollMatch]) -> None:
        """(g): keep the new private state, after the save. Matches that left are dropped."""
        ids = {match.match_id for match in matches}
        self._hold_state = LineupHoldState(
            holds=tuple(hold for hold in run.hold_state.holds if hold.match_id in ids)
        )
        self._last_polled = {key: at for key, at in run.last_polled.items() if key in ids}
        self._availability = {k: v for k, v in run.last_availability.items() if k in ids}
        self._cursor = run.cursor
        self._no_source = set(run.no_source)

    def _log_activity(self, run: _Run, counts: LineupApplyCounts, new_no_source: set[str]) -> None:
        if not (run.noteworthy or new_no_source):
            return
        involved = sorted(run.logged_ids | new_no_source)
        flags = set(run.flags)
        if new_no_source:
            flags.add(NO_SOURCE_ID_FLAG)
        self._log.info(
            "lineups_poll_activity",
            inserted=counts.inserted,
            updated=counts.updated,
            removed=counts.removed,
            held=run.held,
            availability_changed=run.availability_changed,
            flags=sorted(flags),
            match_ids=involved[:MAX_LOGGED_MATCH_IDS],
            match_ids_more=max(0, len(involved) - MAX_LOGGED_MATCH_IDS),
        )

    def _summary(
        self, run: _Run, counts: LineupApplyCounts, *, wrote: bool
    ) -> dict[str, int | str]:
        """Counts and flag codes only. No name, body, URL or secret can get in."""
        summary: dict[str, int | str] = {
            "in_window": run.in_window,
            "polled": run.polled,
            "requests": run.requests,
            "skipped_cap": run.skipped_cap,
            "skipped_budget": run.skipped_budget,
            "skipped_throttled": run.skipped_throttled,
            "skipped_error": run.skipped_error,
        }
        for availability in LineupAvailability:
            summary[f"availability_{availability.value}"] = run.availability[availability.value]
        summary.update(
            inserted=counts.inserted,
            updated=counts.updated,
            removed=counts.removed,
            unchanged=counts.unchanged + run.no_change,
            held=run.held,
            not_found=counts.not_found,
            write_transactions=1 if wrote else 0,
        )
        for code in ERROR_CODES:
            summary[f"errors_{code}"] = run.errors[code]
        for code, number in sorted(run.flags.items()):
            summary[f"flag_{code}"] = number
        if run.no_source:
            summary[f"flag_{NO_SOURCE_ID_FLAG}"] = len(run.no_source)
        return summary

    def _result(self, run: _Run, counts: LineupApplyCounts) -> JobResult:
        summary = self._summary(run, counts, wrote=bool(run.writes))
        if run.requests and run.polled == 0 and run.errors:
            words = ", ".join(
                f"{code} {run.errors[code]}" for code in ERROR_CODES if run.errors[code]
            )
            line = f"lineups poll: every request failed ({words})"
            return JobResult(JobOutcome.FAILED, summary, (line,))
        return JobResult(JobOutcome.OK, summary)


def build_lineups_poll_handler(
    *,
    database: ConnectionSource,
    adapter: LineupsSource,
    poll_settings: LineupsPollSettings | None = None,
    rules: LineupUpdateSettings | None = None,
    clock: RunnerClock | None = None,
) -> LineupsPoll:
    """The handler on the real database. Settings not given are read from the environment."""
    return LineupsPoll(
        stores=DatabaseLineupsStoreSource(database),
        adapter=adapter,
        poll_settings=load_lineups_poll_settings() if poll_settings is None else poll_settings,
        rules=load_lineup_update_settings() if rules is None else rules,
        clock=SystemClock() if clock is None else clock,
    )
