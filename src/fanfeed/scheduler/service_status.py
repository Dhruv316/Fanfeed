"""The scheduler's state inside the web service (A12a step 1): a small read-only status holder.

Plain data for step 2, which shows it in `/health`. The supervisor writes it; everything else only
calls `read()`, which returns an immutable snapshot. Nothing here does I/O or reads a clock.

States: `disabled` (the switch is off), `not_configured` (the switch is on but there is no
DATABASE_URL), `starting` (the start delay, or a runner being built), `running`, `restarting`
(a runner ended unexpectedly, waiting to start the next one) and `stopping` (shutdown began).
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any


class SchedulerState(StrEnum):
    DISABLED = "disabled"
    NOT_CONFIGURED = "not_configured"
    STARTING = "starting"
    RUNNING = "running"
    RESTARTING = "restarting"
    STOPPING = "stopping"


@dataclass(frozen=True, slots=True)
class SchedulerStatus:
    """One reading: the state, how many times the runner was restarted, the last tick time."""

    state: SchedulerState
    restarts: int
    last_tick_at: datetime | None


class SchedulerStatusHolder:
    """Holds the status. Writers use the `set_*` and `count_restart` methods; readers `read()`."""

    def __init__(self, state: SchedulerState = SchedulerState.DISABLED) -> None:
        self._state = state
        self._restarts = 0
        self._last_tick: Callable[[], datetime | None] | None = None
        self._runner: object | None = None

    def read(self) -> SchedulerStatus:
        """An immutable snapshot. Cheap: no query, no I/O."""
        tick = None if self._last_tick is None else self._last_tick()
        return SchedulerStatus(self._state, self._restarts, tick)

    def set_state(self, state: SchedulerState) -> None:
        self._state = state

    def count_restart(self) -> None:
        self._restarts += 1

    def watch_ticks(self, last_tick: Callable[[], datetime | None] | None) -> None:
        """Say where the last tick time comes from (the current runner), or None for no runner."""
        self._last_tick = last_tick

    def watch_runner(self, runner: object) -> None:
        """The current runner. It is kept after it ends, until the next one is built."""
        self._runner = runner

    def runner_snapshot(self) -> Mapping[str, Any] | None:
        """The counters of the watched runner, or None when there is none. May raise."""
        snapshot = getattr(self._runner, "snapshot", None)
        if snapshot is None:
            return None
        data: Mapping[str, Any] = snapshot()
        return data
