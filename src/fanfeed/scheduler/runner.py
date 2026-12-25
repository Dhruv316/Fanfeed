"""The scheduler runner (A09a): ticks, plans with the A09 planners, runs jobs with guard rails.

WHAT IT DOES. On every clock tick it computes the watch windows from the CACHED match list (the
pure planner, no query), asks the due-job planner what is due and starts the due jobs. The match
list is read from the database again only every `match_list_refresh_seconds` and right after a
fixtures refresh finished. The loop is async and ONE task; each job is its own task.

THE RULES
- Restart safe. The start state is empty. The first thing it does is read the match list and log
  one line: "resuming: N windows open, M live matches". Every job is idempotent, so an empty
  schedule state loses nothing; the planner gives each open window a random first phase, so a
  restart makes no burst.
- Database trouble never ends the loop. If the match list cannot be read (at start or later) the
  runner logs one safe line, keeps its cached list, and tries again with a back-off (base, doubled,
  capped). When a read works again it logs one "recovered" line. Reads run in their own task, so
  a slow database never blocks a tick.
- Overlap guard. A key (kind, match id, source) that is running is "locked": the dict of running
  tasks is the lock (one thread, no await between the check and the start, so it is exact). A job
  due while the same key still runs is NOT queued and NOT started: `skipped_overlap` is counted
  and one line is logged for that run.
- Global limit. At most `max_concurrent_jobs` jobs run at once. A due job that has no free slot
  waits (one waiting entry per key) and starts as soon as a slot is free. It is dropped if its
  key is no longer planned (the window closed).
- Retry hint (A18b). A result with `retry_after_seconds` moves the next due time of its key to
  that long after the run finished, if that is earlier than the planned time. It lives in the
  in-memory schedule only, so a restart drops it. A run that raised or timed out has no hint.
- No catch-up. After a long gap the planner reports a job once (A09), so a job fires at most once.
- Failure isolation. A handler may raise anything, including typed source errors and the A06a
  cool-down error. The runner catches it, logs kind, key, error type and a safe message, counts
  it and goes on. A cooling-down source fails fast without a request, and the planner spaces the
  next run by the normal interval, so the loop never spins.
- Time limit. A job that runs longer than `job_timeout_seconds` is cancelled and counted as
  failed (and as timed out).
- Shutdown. `request_stop()` (the first call): no new job starts, running jobs get the grace
  time, the rest are cancelled, the fetchers and then the pool are closed, a summary is logged.
  A second `request_stop()` skips the grace time and bounds every close, so the exit is prompt.
- Kinds without a handler are ignored: one log line per kind at startup, never a failure.
- Logging: one line per job run, one line per state change, a periodic summary, NO line per tick.
  No URL, header, body or secret is ever logged; error texts go through `redact`.

The time limit and the grace time use the real event loop timer (a test sets tiny values). The
clock (`now`, `sleep`) and the random source are injected.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol

import structlog

from fanfeed.config.events_poll import EventsPollSettings
from fanfeed.config.lineups_poll import LineupsPollSettings
from fanfeed.config.links import LinksSettings
from fanfeed.config.runner import RunnerSettings
from fanfeed.config.scheduler import SchedulerSettings
from fanfeed.db.planning_matches import PlanningMatch
from fanfeed.domain.enums import MatchStatus
from fanfeed.domain.errors import DatabaseError
from fanfeed.domain.models import Match
from fanfeed.scheduler.clock import RunnerClock
from fanfeed.scheduler.due_jobs import (
    DueJob,
    EventsPlanning,
    JobKey,
    JobKind,
    LineupPlanning,
    RandomSource,
    ScheduleState,
    plan_due_jobs,
)
from fanfeed.scheduler.jobs import HandlerRegistry, JobContext, JobHandler, JobOutcome, JobResult
from fanfeed.scheduler.lineup_windows import plan_lineup_windows
from fanfeed.scheduler.windows import plan_watch_windows
from fanfeed.shared.redact import redact

MAX_LOG_TEXT = 200
# After a cancel, the longest the runner waits for a job to finish cancelling.
CANCEL_WAIT_SECONDS = 5.0
# The longest one close (a fetcher, the pool) may take.
CLOSE_TIMEOUT_SECONDS = 10.0
_LIVE = frozenset({MatchStatus.LIVE, MatchStatus.HALF_TIME})
_FIRST = asyncio.FIRST_COMPLETED
# The counts that the summary log lines carry for each job kind that has a handler.
SUMMARY_COUNTS = ("started", "ok", "failed", "skipped_overlap", "timed_out")

ReadMatches = Callable[[datetime], Awaitable[Sequence[PlanningMatch]]]
Closer = Callable[[], Awaitable[None]]


class RunnerDatabase(Protocol):
    """The part of the pool that the runner opens and closes (the real `Database` fits)."""

    async def open(self) -> None: ...

    async def close(self) -> None: ...


class RunnerPhase(StrEnum):
    NEW = "new"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    STOPPED = "stopped"


@dataclass(slots=True)
class KindStats:
    """The counts of one job kind. `timed_out` is a part of `failed`."""

    started: int = 0
    ok: int = 0
    failed: int = 0
    skipped: int = 0
    skipped_overlap: int = 0
    timed_out: int = 0
    cancelled: int = 0
    last_outcome: str | None = None
    last_finished_at: datetime | None = None
    last_summary: dict[str, int | str] | None = None
    last_errors: tuple[str, ...] = ()


def key_text(key: JobKey) -> str:
    """A short text for a job key: kind, match id ("-" for none), source."""
    return f"{key.kind}|{key.match_id or '-'}|{key.source}"


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


class Runner:
    """The runner. Build it, then call `run()`, `run_once()` or `start()` plus `tick()`."""

    def __init__(
        self,
        *,
        settings: SchedulerSettings,
        runner_settings: RunnerSettings,
        handlers: HandlerRegistry,
        database: RunnerDatabase,
        read_matches: ReadMatches,
        clock: RunnerClock,
        rng: RandomSource,
        fetcher_closers: Sequence[Closer] = (),
        secrets: Sequence[str] = (),
        events_settings: EventsPollSettings | None = None,
        lineups_settings: LineupsPollSettings | None = None,
        links_settings: LinksSettings | None = None,
    ) -> None:
        self._settings = settings
        self._events_settings = events_settings
        self._lineups_settings = lineups_settings
        self._links_settings = links_settings
        self._runner = runner_settings
        self._handlers = handlers
        self._enabled = handlers.kinds()
        self._database = database
        self._read_matches = read_matches
        self._clock = clock
        self._rng = rng
        self._fetcher_closers = tuple(fetcher_closers)
        self._secrets = tuple(secrets)
        self._log = structlog.get_logger("fanfeed.scheduler")

        self._phase = RunnerPhase.NEW
        self._stop = asyncio.Event()
        self._force = asyncio.Event()
        self._stop_waiter: asyncio.Task[Any] | None = None

        self._schedule = ScheduleState()
        self._matches: tuple[Match, ...] = ()
        self._planning: tuple[PlanningMatch, ...] = ()
        self._mapped_ids: frozenset[str] = frozenset()
        self._live_matches = 0
        self._windows_open = 0
        self._running: dict[JobKey, asyncio.Task[None]] = {}
        self._waiting: dict[JobKey, DueJob] = {}
        self._overlap_logged: set[JobKey] = set()
        self._limit = settings.max_concurrent_jobs
        self._stats: dict[JobKind, KindStats] = {kind: KindStats() for kind in JobKind}

        self._read_task: asyncio.Task[None] | None = None
        self._reread_requested = False
        self._next_read_at: datetime | None = None
        self._read_failures = 0
        self._reads_ok = 0
        self._reads_failed = 0
        self._database_ok = True
        self._database_down_since: datetime | None = None
        self._last_read_at: datetime | None = None
        self._last_database_error_at: datetime | None = None

        self._last_tick_at: datetime | None = None
        self._next_summary_at: datetime | None = None
        self._tick_error_logged_at: datetime | None = None

    # ---- start and read -----------------------------------------------------------------------

    async def start(self) -> None:
        """Startup: empty schedule state, open the pool, read the match list, log one line."""
        if self._phase is not RunnerPhase.NEW:
            raise RuntimeError("the runner was already started")
        self._phase = RunnerPhase.STARTING
        for kind in JobKind:
            if kind not in self._enabled:
                reason = "no handler registered"
                self._log.info("job_kind_ignored", kind=kind.value, reason=reason)
        try:
            await self._database.open()
        except Exception as exc:
            self._note_database_problem(self._clock.now(), exc)
        await self._read_once(self._clock.now())
        now = self._clock.now()
        windows = plan_watch_windows(self._matches, self._settings, now=now)
        self._windows_open = sum(1 for window in windows if window.is_open)
        self._log.info(
            f"resuming: {self._windows_open} windows open, {self._live_matches} live matches",
            windows_open=self._windows_open,
            live_matches=self._live_matches,
            matches=len(self._matches),
            handlers=sorted(kind.value for kind in self._enabled),
        )
        self._stop_waiter = asyncio.create_task(self._stop.wait(), name="stop-waiter")
        self._next_summary_at = now + timedelta(seconds=self._runner.summary_log_interval_seconds)
        self._phase = RunnerPhase.RUNNING

    async def _read_once(self, started: datetime) -> None:
        """One read of the match list. Every error is handled here; nothing is raised."""
        try:
            planning = await self._read_matches(started)
        except Exception as exc:
            self._read_failed(started, exc)
            return
        self._read_ok(started, planning)

    def _read_ok(self, started: datetime, planning: Sequence[PlanningMatch]) -> None:
        self._planning = tuple(planning)
        self._matches = tuple(item.match for item in planning)
        self._mapped_ids = frozenset(
            item.match.id for item in planning if item.flashscore_match_id is not None
        )
        self._live_matches = sum(1 for match in self._matches if match.status in _LIVE)
        self._last_read_at = started
        self._reads_ok += 1
        self._read_failures = 0
        self._next_read_at = started + timedelta(seconds=self._runner.match_list_refresh_seconds)
        if not self._database_ok:
            down_since = self._database_down_since
            seconds = 0.0 if down_since is None else (started - down_since).total_seconds()
            self._database_ok = True
            self._database_down_since = None
            self._log.info("database_recovered", seconds_down=round(seconds, 1))

    def _read_failed(self, started: datetime, exc: Exception) -> None:
        self._reads_failed += 1
        self._read_failures += 1
        delay = self._backoff_seconds(self._read_failures)
        self._next_read_at = started + timedelta(seconds=delay)
        if isinstance(exc, DatabaseError):
            self._note_database_problem(started, exc, retry_in=delay)
            return
        self._last_database_error_at = started
        self._log.warning(
            "match_list_read_failed",
            error_type=type(exc).__name__,
            message=self._safe_text(exc),
            retry_in_seconds=delay,
        )

    def _note_database_problem(
        self, moment: datetime, exc: Exception, retry_in: float | None = None
    ) -> None:
        """Record a database error. The FIRST one after a good state logs one line."""
        self._last_database_error_at = moment
        if not self._database_ok:
            return
        self._database_ok = False
        self._database_down_since = moment
        self._log.warning(
            "database_unreachable",
            error_type=type(exc).__name__,
            message=self._safe_text(exc),
            retry_in_seconds=retry_in,
        )

    def _backoff_seconds(self, failures: int) -> float:
        """Base, doubled after each failure, never above the cap."""
        steps = min(max(failures - 1, 0), 20)
        grown = float(self._runner.db_retry_base_seconds * 2**steps)
        return min(self._runner.db_retry_cap_seconds, grown)

    def _safe_text(self, exc: BaseException) -> str:
        return redact(str(exc), self._secrets)[:MAX_LOG_TEXT]

    def _maybe_start_read(self, now: datetime) -> None:
        task = self._read_task
        if task is not None:
            if not task.done():
                return
            self._read_task = None
        due_by_time = self._next_read_at is not None and now >= self._next_read_at
        if not (due_by_time or self._reread_requested):
            return
        floor = self._next_read_at
        if self._read_failures > 0 and floor is not None and now < floor:
            return  # still backing off
        self._reread_requested = False
        self._read_task = asyncio.create_task(self._read_once(now), name="match-list-read")

    # ---- one tick -----------------------------------------------------------------------------

    async def tick(self) -> None:
        """One tick: plan from the cached list and start what is due. No query, no sleep."""
        if self._phase is not RunnerPhase.RUNNING or self._stop.is_set():
            return
        now = self._clock.now()
        self._last_tick_at = now
        self._maybe_start_read(now)
        windows = plan_watch_windows(self._matches, self._settings, now=now)
        self._windows_open = sum(1 for window in windows if window.is_open)
        events = (
            None
            if self._events_settings is None
            else EventsPlanning(self._events_settings, self._mapped_ids)
        )
        lineups = (
            None
            if self._lineups_settings is None
            else LineupPlanning(
                self._lineups_settings,
                plan_lineup_windows(self._planning, self._lineups_settings, now=now),
            )
        )
        plan = plan_due_jobs(
            now,
            windows,
            self._settings,
            self._schedule,
            self._rng,
            self._enabled,
            events,
            lineups,
            self._links_settings,
        )
        self._schedule = plan.state
        self._limit = plan.max_concurrent_jobs
        planned = {job.key for job in plan.state.jobs}
        for key in [key for key in self._waiting if key not in planned]:
            del self._waiting[key]
        for due in plan.due:
            self._offer(due)
        self._start_waiting(now)
        self._maybe_log_summary(now)

    def _offer(self, due: DueJob) -> None:
        """A job is due. Running key: skip. Otherwise it waits for a slot (one entry per key)."""
        key = due.key
        if key in self._running:
            stats = self._stats[JobKind(key.kind)]
            stats.skipped_overlap += 1
            if key not in self._overlap_logged:
                self._overlap_logged.add(key)
                self._log.info("job_skipped_overlap", kind=key.kind, key=key_text(key))
            return
        self._waiting[key] = due

    def _start_waiting(self, now: datetime) -> None:
        """Start waiting jobs while a slot is free. Nothing starts once a stop was requested."""
        if self._stop.is_set():
            return
        for key in sorted(self._waiting, key=lambda item: (self._waiting[item].due_at, item)):
            if len(self._running) >= self._limit:
                break
            del self._waiting[key]
            self._start(key, now)

    def _start(self, key: JobKey, now: datetime) -> None:
        kind = JobKind(key.kind)
        handler = self._handlers.get(kind)
        if handler is None:  # cannot happen: only enabled kinds are planned
            return
        context = JobContext.from_key(key, now)
        self._stats[kind].started += 1
        self._running[key] = asyncio.create_task(
            self._execute(context, handler), name=f"job:{key.kind}"
        )

    # ---- one job ------------------------------------------------------------------------------

    async def _call(
        self, handler: JobHandler, context: JobContext
    ) -> tuple[JobResult | None, bool]:
        """Run the handler under the time limit. Returns (result, timed out)."""
        scope = asyncio.timeout(self._runner.job_timeout_seconds)
        try:
            async with scope:
                return await handler(context), False
        except TimeoutError:
            if scope.expired():
                return None, True
            raise

    async def _execute(self, context: JobContext, handler: JobHandler) -> None:
        key = context.key
        kind = context.kind
        stats = self._stats[kind]
        started = self._clock.now()
        result: JobResult | None = None
        timed_out = False
        error: Exception | None = None
        try:
            result, timed_out = await self._call(handler, context)
        except asyncio.CancelledError:
            stats.cancelled += 1
            stats.last_outcome = "cancelled"
            stats.last_finished_at = self._clock.now()
            self._log.warning("job_cancelled", kind=kind.value, key=key_text(key))
            raise
        except Exception as exc:
            error = exc
        finally:
            self._running.pop(key, None)
            self._overlap_logged.discard(key)
        finished = self._clock.now()
        self._finish(context, started, finished, result, timed_out, error)

    def _finish(
        self,
        context: JobContext,
        started: datetime,
        finished: datetime,
        result: JobResult | None,
        timed_out: bool,
        error: Exception | None,
    ) -> None:
        """Count the run and write its ONE log line."""
        key = context.key
        stats = self._stats[context.kind]
        fields: dict[str, Any] = {
            "kind": context.kind.value,
            "key": key_text(key),
            "duration_seconds": round((finished - started).total_seconds(), 3),
        }
        if timed_out:
            outcome = "timed_out"
            stats.failed += 1
            stats.timed_out += 1
            stats.last_summary = None
            stats.last_errors = ("the job ran longer than the time limit and was cancelled",)
            fields["timeout_seconds"] = self._runner.job_timeout_seconds
        elif error is not None:
            outcome = "failed"
            stats.failed += 1
            fields["error_type"] = type(error).__name__
            fields["message"] = self._safe_text(error)
            stats.last_summary = None
            stats.last_errors = (f"{type(error).__name__}: {self._safe_text(error)}",)
            if isinstance(error, DatabaseError):
                self._last_database_error_at = finished
        else:
            assert result is not None
            outcome = result.outcome.value
            if result.outcome is JobOutcome.OK:
                stats.ok += 1
            elif result.outcome is JobOutcome.FAILED:
                stats.failed += 1
            else:
                stats.skipped += 1
            fields["summary"] = dict(result.summary)
            lines = [redact(line, self._secrets)[:MAX_LOG_TEXT] for line in result.errors]
            stats.last_summary = dict(result.summary)
            stats.last_errors = tuple(lines)
            if lines:
                fields["errors"] = lines
            if result.retry_after_seconds is not None:
                self._retry_sooner(key, finished, result.retry_after_seconds)
                fields["retry_after_seconds"] = result.retry_after_seconds
        stats.last_outcome = outcome
        stats.last_finished_at = finished
        fields["outcome"] = outcome
        if outcome in ("ok", "skipped"):
            self._log.info("job_finished", **fields)
        else:
            self._log.warning("job_finished", **fields)
        if context.kind is JobKind.FIXTURES_REFRESH:
            self._reread_requested = True  # a refresh may have saved matches: read the list now

    def _retry_sooner(self, key: JobKey, finished: datetime, seconds: float) -> None:
        """Bring the next due time of `key` forward. It is never moved later."""
        retry_at = finished + timedelta(seconds=seconds)
        self._schedule = ScheduleState(
            jobs=tuple(
                replace(job, next_due_at=retry_at)
                if job.key == key and retry_at < job.next_due_at
                else job
                for job in self._schedule.jobs
            )
        )

    # ---- the loops ----------------------------------------------------------------------------

    def request_stop(self) -> None:
        """Ask for a clean stop. A second call asks for a prompt one (no grace time)."""
        if self._stop.is_set():
            if not self._force.is_set():
                self._force.set()
                self._log.warning("shutdown_forced")
            return
        self._stop.set()

    @property
    def stop_requested(self) -> bool:
        return self._stop.is_set()

    @property
    def last_tick_at(self) -> datetime | None:
        """The clock time of the last tick, or None before the first one (A12a, read-only)."""
        return self._last_tick_at

    async def run(self, *, duration: timedelta | None = None) -> None:
        """Start, tick until a stop is requested (or `duration` has passed), then shut down."""
        await self.start()
        until = None if duration is None else self._clock.now() + duration
        try:
            while not self._stop.is_set():
                await self._safe_tick()
                if until is not None and self._clock.now() >= until:
                    break
                await self._pause(self._runner.tick_interval_seconds)
        finally:
            await self.shutdown()

    async def run_once(self) -> bool:
        """Start, ONE tick, wait for every due job, shut down. True when no job failed."""
        await self.start()
        try:
            await self.tick()
            while (self._running or self._waiting) and not self._stop.is_set():
                if self._running:
                    await asyncio.wait(set(self._running.values()), return_when=_FIRST)
                self._start_waiting(self._clock.now())
        finally:
            await self.shutdown()
        return not any(stats.failed for stats in self._stats.values())

    async def _safe_tick(self) -> None:
        """A tick that fails (a bug) is logged at most once per summary interval, never fatal."""
        try:
            await self.tick()
        except Exception as exc:
            now = self._clock.now()
            last = self._tick_error_logged_at
            gap = timedelta(seconds=self._runner.summary_log_interval_seconds)
            if last is None or now - last >= gap:
                self._tick_error_logged_at = now
                self._log.error("tick_failed", error_type=type(exc).__name__)

    async def _pause(self, seconds: float) -> None:
        """Sleep, but wake at once when a stop is requested."""
        waiter = self._stop_waiter
        sleeper = asyncio.create_task(self._clock.sleep(seconds), name="tick-sleep")
        try:
            wait_for: set[asyncio.Task[Any]] = {sleeper}
            if waiter is not None:
                wait_for.add(waiter)
            await asyncio.wait(wait_for, return_when=asyncio.FIRST_COMPLETED)
        finally:
            if not sleeper.done():
                sleeper.cancel()
            await asyncio.gather(sleeper, return_exceptions=True)

    def _maybe_log_summary(self, now: datetime) -> None:
        due = self._next_summary_at
        if due is None or now < due:
            return
        self._next_summary_at = now + timedelta(seconds=self._runner.summary_log_interval_seconds)
        self._log.info("scheduler_summary", **self._flat_summary())

    # ---- shutdown -----------------------------------------------------------------------------

    async def shutdown(self) -> None:
        """Stop starting jobs, wait for the grace time, cancel the rest, close, log the summary."""
        if self._phase in (RunnerPhase.STOPPING, RunnerPhase.STOPPED):
            return
        self._phase = RunnerPhase.STOPPING
        self._stop.set()
        self._log.info(
            "shutdown_started",
            jobs_running=len(self._running),
            grace_seconds=self._runner.shutdown_grace_seconds,
        )
        self._waiting.clear()
        await self._cancel_task(self._read_task)
        await self._cancel_task(self._stop_waiter)
        await self._wait_for_jobs()
        for number, closer in enumerate(self._fetcher_closers, start=1):
            await self._close_one(f"fetcher_{number}", closer)
        await self._close_one("database", self._database.close)
        self._phase = RunnerPhase.STOPPED
        self._log.info("shutdown_complete", **self._flat_summary())

    async def _cancel_task(self, task: asyncio.Task[Any] | None) -> None:
        if task is None:
            return
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def _wait_for_jobs(self) -> None:
        tasks = list(self._running.values())
        if not tasks:
            return
        all_done = asyncio.gather(*tasks, return_exceptions=True)
        force = asyncio.create_task(self._force.wait(), name="force-waiter")
        grace = 0.0 if self._force.is_set() else self._runner.shutdown_grace_seconds
        watched: set[asyncio.Future[Any]] = {all_done, force}
        try:
            await asyncio.wait(watched, timeout=grace, return_when=_FIRST)
        finally:
            force.cancel()
        if all_done.done():
            return
        left = [task for task in tasks if not task.done()]
        self._log.warning("shutdown_cancelling_jobs", count=len(left), forced=self._force.is_set())
        for task in left:
            task.cancel()
        await asyncio.wait(tasks, timeout=CANCEL_WAIT_SECONDS)
        all_done.cancel()
        await asyncio.gather(all_done, return_exceptions=True)

    async def _close_one(self, label: str, closer: Closer) -> None:
        """Close one resource. A slow close is abandoned after the timeout or a second stop."""

        async def run_closer() -> None:
            await closer()

        task = asyncio.create_task(run_closer(), name=f"close:{label}")
        force = asyncio.create_task(self._force.wait(), name="force-waiter")
        watched: set[asyncio.Future[Any]] = {task, force}
        try:
            await asyncio.wait(watched, timeout=CLOSE_TIMEOUT_SECONDS, return_when=_FIRST)
        finally:
            force.cancel()
        if not task.done():
            task.cancel()
            await asyncio.wait({task}, timeout=1.0)
            self._log.warning("close_abandoned", resource=label, forced=self._force.is_set())
            return
        if task.cancelled():
            return
        problem = task.exception()
        if problem is not None:
            self._log.warning("close_failed", resource=label, error_type=type(problem).__name__)

    # ---- plain data ---------------------------------------------------------------------------

    def snapshot(self) -> dict[str, Any]:
        """The state as plain data (dict, list, int, str, bool, None). No database, no I/O."""
        jobs: dict[str, Any] = {}
        for kind in JobKind:
            stats = self._stats[kind]
            jobs[kind.value] = {
                "handler": kind in self._enabled,
                "started": stats.started,
                "ok": stats.ok,
                "failed": stats.failed,
                "skipped": stats.skipped,
                "skipped_overlap": stats.skipped_overlap,
                "timed_out": stats.timed_out,
                "cancelled": stats.cancelled,
                "last_outcome": stats.last_outcome,
                "last_finished_at": _iso(stats.last_finished_at),
                "last_summary": None if stats.last_summary is None else dict(stats.last_summary),
                "last_errors": list(stats.last_errors),
            }
        return {
            "state": self._phase.value,
            "last_tick_at": _iso(self._last_tick_at),
            "last_match_list_read_at": _iso(self._last_read_at),
            "matches_cached": len(self._matches),
            "windows_open": self._windows_open,
            "live_matches": self._live_matches,
            "jobs_running": len(self._running),
            "jobs_waiting": len(self._waiting),
            "match_list_reads_ok": self._reads_ok,
            "match_list_reads_failed": self._reads_failed,
            "database_reachable": self._database_ok,
            "last_database_error_at": _iso(self._last_database_error_at),
            "jobs": jobs,
        }

    def _flat_summary(self) -> dict[str, Any]:
        """The fields of the summary log lines: the snapshot, with one entry per job kind."""
        data = self.snapshot()
        jobs = data.pop("jobs")
        data["jobs"] = {
            kind: {name: jobs[kind][name] for name in SUMMARY_COUNTS}
            for kind in jobs
            if jobs[kind]["handler"]
        }
        return data
