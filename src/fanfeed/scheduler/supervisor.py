"""The supervisor of the scheduler runner inside the web service (A12a step 1).

It runs ONE runner at a time as a background task of the service's event loop and keeps it
alive. It contains no scheduling rule; the runner (A09a) has them all.

THE RULES
- START DELAY. The supervisor waits `start_delay_seconds` (on the injected clock) before it builds
  the first runner, so the web server and `/health` are up first. The wait ends at once on a stop.
- SUPERVISION. If the runner raises, or returns without a stop request, the supervisor logs one
  safe line, counts a restart, waits with an exponential back-off (5 s, 10 s, 20 s ... never more
  than 5 minutes) and builds a NEW runner from the factory (a new runner has new fetchers, because
  the old runner closed its own). A runner that ran for at least 5 minutes before it ended starts
  the back-off over, so a rare crash after days of work does not wait long. A crash never reaches
  the web server: this task catches every `Exception`.
- CLEAN STOP. `stop()` asks the runner to stop (the A09a shutdown: no new jobs, grace time for
  running jobs, cancel the rest, close fetchers). If that takes longer than the grace time plus
  `STOP_MARGIN_SECONDS`, it asks a second time (the A09a prompt stop: no grace time, bounded closes)
  and waits `FORCE_WAIT_SECONDS`; only then does it cancel the task. The shared database pool is
  NOT closed here: the pool belongs to the application and its lifespan closes it after this.
- LOGGING. One line per crash (error type, and the message only for the project's own typed
  errors, whose messages are safe by design, redacted), one per restart wait. Never a URL, a
  header, a body or a secret.
"""

import asyncio
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any, Final, Protocol

import structlog

from fanfeed.domain.errors import FanFeedError
from fanfeed.scheduler.clock import RunnerClock
from fanfeed.scheduler.service_status import SchedulerState, SchedulerStatusHolder
from fanfeed.shared.redact import redact

RESTART_BACKOFF_BASE_SECONDS: Final = 5.0
RESTART_BACKOFF_CAP_SECONDS: Final = 300.0
# A runner that worked this long before it ended starts the back-off over.
STABLE_RUN_SECONDS: Final = 300.0
# After the runner's own grace time, how much longer a stop waits before the prompt stop.
STOP_MARGIN_SECONDS: Final = 5.0
# After the prompt stop, how long to wait before the task is cancelled.
FORCE_WAIT_SECONDS: Final = 5.0
MAX_LOG_TEXT: Final = 200


class SupervisedRunner(Protocol):
    """What the supervisor needs from a runner (the real `Runner` fits)."""

    async def run(self) -> None: ...

    def request_stop(self) -> None: ...

    @property
    def last_tick_at(self) -> datetime | None: ...


RunnerFactory = Callable[[], SupervisedRunner]


def restart_delays(count: int) -> list[float]:
    """The first `count` back-off waits: 5, 10, 20 ... capped at 300 seconds."""
    delays: list[float] = []
    wait = RESTART_BACKOFF_BASE_SECONDS
    for _ in range(count):
        delays.append(wait)
        wait = min(wait * 2, RESTART_BACKOFF_CAP_SECONDS)
    return delays


class RunnerSupervisor:
    """Runs and restarts one runner. `start()` returns at once; `stop()` waits for the end."""

    def __init__(
        self,
        *,
        factory: RunnerFactory,
        status: SchedulerStatusHolder,
        clock: RunnerClock,
        start_delay_seconds: float,
        stop_grace_seconds: float,
        stop_margin_seconds: float | None = None,
        force_wait_seconds: float | None = None,
        secrets: Sequence[str] = (),
    ) -> None:
        self._factory = factory
        self._status = status
        self._clock = clock
        self._delay = start_delay_seconds
        margin = STOP_MARGIN_SECONDS if stop_margin_seconds is None else stop_margin_seconds
        self._stop_wait = stop_grace_seconds + margin
        self._force_wait = FORCE_WAIT_SECONDS if force_wait_seconds is None else force_wait_seconds
        self._secrets = tuple(secrets)
        self._log = structlog.get_logger("fanfeed.scheduler")
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._current: SupervisedRunner | None = None

    def start(self) -> None:
        """Start the supervising task on the running event loop. Returns at once."""
        if self._task is not None:
            raise RuntimeError("the supervisor was already started")
        self._status.set_state(SchedulerState.STARTING)
        self._task = asyncio.create_task(self._supervise(), name="scheduler-supervisor")

    async def stop(self) -> None:
        """Stop the runner (clean first, prompt second, cancel last) and end the task."""
        task = self._task
        if task is None:
            return
        self._status.set_state(SchedulerState.STOPPING)
        self._stop.set()
        runner = self._current
        if runner is not None:
            runner.request_stop()
        done, _ = await asyncio.wait({task}, timeout=self._stop_wait)
        if not done:
            self._log.warning("scheduler_stop_forcing", wait_seconds=self._stop_wait)
            if self._current is not None:
                self._current.request_stop()
            done, _ = await asyncio.wait({task}, timeout=self._force_wait)
        if not done:
            self._log.warning("scheduler_stop_cancelling")
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def _pause(self, seconds: float) -> bool:
        """Sleep on the injected clock, but wake at once on a stop. True when a stop is set."""
        if self._stop.is_set():
            return True
        sleeper = asyncio.create_task(self._clock.sleep(seconds), name="supervisor-sleep")
        waiter = asyncio.create_task(self._stop.wait(), name="supervisor-stop-wait")
        try:
            await asyncio.wait({sleeper, waiter}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in (sleeper, waiter):
                if not task.done():
                    task.cancel()
            await asyncio.gather(sleeper, waiter, return_exceptions=True)
        return self._stop.is_set()

    async def _supervise(self) -> None:
        if await self._pause(self._delay):
            return
        backoff = RESTART_BACKOFF_BASE_SECONDS
        while not self._stop.is_set():
            started = self._clock.now()
            problem = await self._run_one()
            if self._stop.is_set():
                return
            self._status.count_restart()
            self._status.set_state(SchedulerState.RESTARTING)
            ran = (self._clock.now() - started).total_seconds()
            if ran >= STABLE_RUN_SECONDS:
                backoff = RESTART_BACKOFF_BASE_SECONDS
            self._log.error("scheduler_runner_ended", **problem, restart_in_seconds=backoff)
            wait = backoff
            backoff = min(backoff * 2, RESTART_BACKOFF_CAP_SECONDS)
            if await self._pause(wait):
                return

    async def _run_one(self) -> dict[str, Any]:
        """Build and run one runner. Returns the safe description of why it ended."""
        self._status.set_state(SchedulerState.STARTING)
        runner: SupervisedRunner | None = None
        try:
            runner = self._factory()
            self._current = runner
            self._status.watch_runner(runner)
            self._status.watch_ticks(lambda: runner.last_tick_at if runner else None)
            self._status.set_state(SchedulerState.RUNNING)
            await runner.run()
        except Exception as exc:
            return self._describe(exc)
        finally:
            self._current = None
            last = None if runner is None else runner.last_tick_at
            self._status.watch_ticks(lambda: last)
        return {"error_type": "RunnerEnded", "message": "the runner ended without a stop request"}

    def _describe(self, exc: Exception) -> dict[str, Any]:
        """The error type, plus the message for the project's own typed errors only."""
        description: dict[str, Any] = {"error_type": type(exc).__name__}
        if isinstance(exc, FanFeedError):
            description["message"] = redact(str(exc), self._secrets)[:MAX_LOG_TEXT]
        return description
