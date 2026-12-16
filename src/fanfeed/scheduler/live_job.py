"""The live poll handler (A12 step 2): the job kind `live_poll`, one run per poll of the source.

ONE REQUEST SERVES EVERY MATCH. The Flashscore day feed holds all matches of the day (A10), so
the poll is one source-level job (A12 step 1) and this handler is its whole run.

THE STEPS OF ONE RUN
1. Fetch the live state records of the day feed of day offset 0 (the adapter; the resilience layer
   under it already retries, so this handler never does).
2. A typed source error (blocked, cool-down, timeout, changed format, empty result, any other
   source error) ends the run as `failed` with a short fixed message. NOTHING is read, decided or
   written, and the in-memory hold state is left as it was.
3. In ONE database transaction: read the id map (1 query) and the stored live fields (1 query,
   which also returns every stored live or half-time match, in the feed or not), decide with
   `decide_live_update` (A11, pure; no confirming records: the fallback is A19) and save the
   `apply` decisions (1 statement, only real changes). A `hold` is never written.
4. MIDNIGHT RULE. If a stored live or half-time match is missing from the day-0 feed, the run
   ends that first pass WITHOUT writing and makes ONE extra request, day offset -1, merges its
   records (a match that is in both keeps its day-0 record) and decides on the merged list in a
   second pass. At most once per run, so never more than two requests per run; no retry here.
   Which day a match belongs to is NOT known: the A10 study saw one set of matches (2026-12-12
   18:00 to 2026-12-13 19:45 UTC) in both feeds, and the page names ("today", "yesterday") are
   the only evidence for the offsets. So the handler never computes a day; it looks at the data:
   a stored live match that the day-0 feed does not list is the only trigger. If the extra
   request fails with a typed source error the run goes on with the day-0 records alone (they
   are valid) and says so in the summary (`extra_failed`).
5. After a successful save keep the new `HoldState` (a private attribute: a restart loses it,
   which only delays confirmations and writes nothing wrongly). A database error leaves it as it
   was and gives a `failed` result (the transaction rolled back, so nothing was written).
6. Return a SAFE summary: counts and flag codes with counts, never a body, a name or a URL.

REQUESTS PER RUN: 1, or 2 when a stored live match is missing from the day-0 feed.
QUERIES PER RUN: at most 3 (mapping, live read, update); at most 5 on a run with the extra
request (the first pass reads, finds the missing match and writes nothing; the second pass reads
and writes again). No query is made for the update when nothing applies.

LOGGING. The runner writes its one line per run. This handler adds ONE more line
(`live_poll_activity`) only when the run applied a change, held a change, confirmed one, or
raised a flag worth reading, with the internal match ids and the flag codes.
`minute_unavailable` (every live record, by the minute decision) and `unmapped_match`
(counted in the summary) are never worth a line. The flags that stay on for as long as the
condition lasts (`kickoff_suspect`, `missing_from_feed`, `empty_feed`) are logged when they first
appear and again only after they went away. Nothing is logged for a run that changed nothing. No
body, name, URL or database detail is ever logged.

The handler never creates a match, a mapping or a team, and never writes a minute (none is
built); a decision that carries one would be written by the save step, but none does.
"""

from collections import Counter
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import Final, Protocol

import structlog

from fanfeed.config.live_update import LiveUpdateSettings, load_live_update_settings
from fanfeed.db.live_store import DatabaseLiveStore
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    DatabaseError,
    SourceBlockedError,
    SourceCoolDownError,
    SourceEmptyResultError,
    SourceError,
    SourceFormatError,
    SourceTimeoutError,
)
from fanfeed.pipeline.save_live import (
    LiveSaveReport,
    LiveStore,
    read_live_inputs,
    save_live_decisions,
)
from fanfeed.scheduler.due_jobs import JobKind
from fanfeed.scheduler.jobs import HandlerRegistry, JobContext, JobOutcome, JobResult
from fanfeed.scheduler.match_reader import ConnectionSource
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import LiveStateRecord
from fanfeed.validate.live_update import decide_live_update
from fanfeed.validate.live_update_absence import LIVE_STATUSES
from fanfeed.validate.live_update_flags import LiveFlagCode
from fanfeed.validate.live_update_types import HoldState, LiveAction, LiveUpdateResult

TODAY_OFFSET: Final = 0
PREVIOUS_DAY_OFFSET: Final = -1
MAX_REQUESTS_PER_RUN: Final = 2
QUERIES_PER_RUN: Final = 3  # mapping + live read + update (the step 1 constant)
QUERIES_PER_RUN_WITH_EXTRA_DAY: Final = 5  # a first read-only pass, then the three again
MAX_LOGGED_MATCH_IDS: Final = 20

# Flags that are expected on a normal poll. They are counted in the summary and never logged.
QUIET_FLAGS: Final = frozenset({LiveFlagCode.MINUTE_UNAVAILABLE, LiveFlagCode.UNMAPPED_MATCH})
# Flags that stay on while a condition lasts: logged when they appear, not at every poll.
STICKY_FLAGS: Final = frozenset(
    {LiveFlagCode.KICKOFF_SUSPECT, LiveFlagCode.MISSING_FROM_FEED, LiveFlagCode.EMPTY_FEED}
)
_POLL_WIDE: Final = "-"  # the "match id" of a flag that belongs to the whole poll


class LiveStateSource(Protocol):
    """The live state adapter (the Flashscore one fits). One request per call."""

    @property
    def source(self) -> Source: ...

    async def fetch_live_state(self, day_offset: int | str = 0) -> ParseResult[LiveStateRecord]: ...


class LiveStoreSource(Protocol):
    """Opens the database side of one pass: one connection, one transaction."""

    def open_store(self) -> AbstractAsyncContextManager[LiveStore]: ...


class DatabaseLiveStoreSource:
    """The real `LiveStoreSource`: a pooled connection (one transaction) around the store."""

    def __init__(self, database: ConnectionSource) -> None:
        self._database = database

    @asynccontextmanager
    async def open_store(self) -> AsyncIterator[LiveStore]:
        async with self._database.connection() as conn:
            yield DatabaseLiveStore(conn)


def error_kind(error: Exception) -> str:
    """A short fixed word for a failure. It never holds text of the error itself."""
    if isinstance(error, SourceCoolDownError):
        return "cool-down"
    if isinstance(error, SourceBlockedError):
        return "blocked"
    if isinstance(error, SourceTimeoutError):
        return "timeout"
    if isinstance(error, SourceFormatError):
        return "changed format"
    if isinstance(error, SourceEmptyResultError):
        return "empty result"
    if isinstance(error, SourceError):
        return "source error"
    return "database error"


def _failure_line(error: Exception) -> str:
    return f"live poll failed: {error_kind(error)} ({type(error).__name__})"


@dataclass(frozen=True, slots=True)
class _Pass:
    result: LiveUpdateResult
    report: LiveSaveReport


class LivePoll:
    """The handler of the `live_poll` kind. Owns the in-memory `HoldState` (private)."""

    def __init__(
        self,
        *,
        stores: LiveStoreSource,
        adapter: LiveStateSource,
        settings: LiveUpdateSettings,
    ) -> None:
        self._stores = stores
        self._adapter = adapter
        self._settings = settings
        self._hold_state = HoldState()
        self._sticky: frozenset[tuple[str, str]] = frozenset()
        self._log = structlog.get_logger("fanfeed.live")

    async def __call__(self, context: JobContext) -> JobResult:
        requests = 1
        try:
            first = await self._adapter.fetch_live_state(day_offset=TODAY_OFFSET)
        except SourceError as error:
            return self._failed(error, requests)
        records = list(first.records)
        extra_failed = 0
        try:
            outcome = await self._pass(records, context, may_defer=True)
            if outcome is None:
                requests += 1
                try:
                    extra = await self._adapter.fetch_live_state(day_offset=PREVIOUS_DAY_OFFSET)
                except SourceError:
                    extra_failed = 1
                else:
                    seen = {record.match_id for record in records}
                    records += [r for r in extra.records if r.match_id not in seen]
                outcome = await self._pass(records, context, may_defer=False)
        except DatabaseError as error:
            return self._failed(error, requests)
        assert outcome is not None
        self._hold_state = outcome.result.hold_state
        self._log_activity(outcome.result)
        return self._success(outcome, len(records), requests, extra_failed)

    async def _pass(
        self, records: list[LiveStateRecord], context: JobContext, *, may_defer: bool
    ) -> _Pass | None:
        """Read, decide and save in ONE transaction. None: a live match is missing (no write)."""
        source = self._adapter.source
        async with self._stores.open_store() as store:
            inputs = await read_live_inputs(
                store, source, [record.match_id for record in records], include_live=True
            )
            if may_defer:
                present = set(inputs.id_map.values())
                if any(
                    state.status in LIVE_STATUSES and match_id not in present
                    for match_id, state in inputs.stored.items()
                ):
                    return None
            result = decide_live_update(
                inputs.stored,
                records,
                inputs.id_map,
                self._hold_state,
                [],
                context.now,
                self._settings,
            )
            report = await save_live_decisions(
                store, result.decisions, source=source, now=context.now
            )
        return _Pass(result, report)

    def _failed(self, error: Exception, requests: int) -> JobResult:
        summary: dict[str, int | str] = {"requests": requests, "updated": 0}
        return JobResult(JobOutcome.FAILED, summary, (_failure_line(error),))

    def _success(self, outcome: _Pass, records: int, requests: int, extra_failed: int) -> JobResult:
        counts = outcome.result.counts
        summary: dict[str, int | str] = {
            "requests": requests,
            "records": records,
            "mapped": records - counts.unmapped,
            "unmapped": counts.unmapped,
            "applied": counts.applied,
            "updated": outcome.report.updated,
            "no_change": counts.no_change,
            "held": counts.held,
            "skipped": counts.skipped,
            "missing_live": counts.missing_live,
            "confirmed": counts.confirmed,
            "cleared": counts.cleared,
            "expired": counts.expired,
            "extra_failed": extra_failed,
        }
        for code, number in sorted(self._flag_counts(outcome.result).items()):
            summary[f"flag_{code}"] = number
        return JobResult(JobOutcome.OK, summary)

    @staticmethod
    def _flag_counts(result: LiveUpdateResult) -> Counter[str]:
        found: Counter[str] = Counter()
        for decision in result.decisions:
            found.update(code.value for code in decision.flag_codes)
        found.update(flag.code.value for flag in result.flags)
        for missing in result.missing_live:
            found.update(flag.code.value for flag in missing.flags)
        return found

    def _log_activity(self, result: LiveUpdateResult) -> None:
        """ONE line, only when the run did or raised something worth reading."""
        changed: set[str] = set()
        held: set[str] = set()
        flagged: set[str] = set()
        codes: set[str] = set()
        sticky_now: set[tuple[str, str]] = set()
        for decision in result.decisions:
            match_id = decision.match_id or _POLL_WIDE
            if decision.action is LiveAction.APPLY and decision.changes:
                changed.add(match_id)
            if decision.action is LiveAction.HOLD:
                held.add(match_id)
            for code in decision.flag_codes:
                if code in STICKY_FLAGS:
                    sticky_now.add((match_id, code.value))
                elif code not in QUIET_FLAGS:
                    flagged.add(match_id)
                    codes.add(code.value)
        for flag in result.flags:
            if flag.code in STICKY_FLAGS:
                sticky_now.add((_POLL_WIDE, flag.code.value))
        for missing in result.missing_live:
            sticky_now.add((missing.match_id, LiveFlagCode.MISSING_FROM_FEED.value))
        fresh = sticky_now - self._sticky
        self._sticky = frozenset(sticky_now)
        for fresh_id, fresh_code in fresh:
            flagged.add(fresh_id)
            codes.add(fresh_code)
        if not (changed or held or flagged):
            return
        involved = sorted((changed | held | flagged) - {_POLL_WIDE})
        self._log.info(
            "live_poll_activity",
            applied=len(changed),
            held=len(held),
            confirmed=result.counts.confirmed,
            flagged=len(flagged),
            match_ids=involved[:MAX_LOGGED_MATCH_IDS],
            match_ids_more=max(0, len(involved) - MAX_LOGGED_MATCH_IDS),
            flags=sorted(codes),
        )


def build_live_poll_handler(
    *,
    database: ConnectionSource,
    adapter: LiveStateSource,
    settings: LiveUpdateSettings | None = None,
) -> LivePoll:
    """The factory: the shared pool, the live state adapter and the settings give the handler.

    `settings` default to `load_live_update_settings()` (the environment). Nothing is opened
    here: the pool and the adapter belong to the runner.
    """
    chosen = settings if settings is not None else load_live_update_settings()
    return LivePoll(stores=DatabaseLiveStoreSource(database), adapter=adapter, settings=chosen)


def register_live_poll_handler(registry: HandlerRegistry, handler: LivePoll) -> None:
    """Register the handler under the job kind `live_poll` (a second call is an error)."""
    registry.register(JobKind.LIVE_POLL, handler)
