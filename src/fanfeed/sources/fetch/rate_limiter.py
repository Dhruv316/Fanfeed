"""Per-source rate limiter (A06a-1): minimum spacing between requests and a concurrency cap.

Each source has its own gate, so a slow or busy source never delays another one. A caller does

    async with limiter.slot(source, deadline_at=...):
        ... one request ...

`slot` returns when BOTH rules allow a request: a concurrency place is free, and at least
`min_interval_seconds` have passed since the start of the previous request to that source.
Waiting uses `Clock.sleep` and asyncio primitives, never a polling loop. If the wait cannot end
before `deadline_at` (a `Clock.monotonic` value), `slot` raises `SourceDeadlineError` at once
instead of waiting, so waiting for the limiter counts against the fetch deadline.

How the spacing works: every request reserves its start time (the later of "now" and the end of
the previous reservation), then sleeps until that time. Reservations are made in arrival order
and need no lock because nothing is awaited while one is made. A reservation is never given
back, even when the request later fails or is cancelled: that can only make the spacing larger,
never smaller. Spacing counts from request START to request START.

The limiter keeps its state in memory only (one process, one event loop). The state is just a
timestamp and a counter per source, so a restart simply starts with an empty slate.
"""

import asyncio
import math
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceDeadlineError
from fanfeed.sources.fetch.clock import Clock, SystemClock, TimeLimitReached, run_within


@dataclass(frozen=True)
class RateLimitPolicy:
    """Rules for one source."""

    min_interval_seconds: float
    max_concurrent: int

    def __post_init__(self) -> None:
        if not math.isfinite(self.min_interval_seconds) or self.min_interval_seconds < 0:
            raise ValueError("min_interval_seconds must be a number that is 0 or more")
        if self.max_concurrent < 1:
            raise ValueError("max_concurrent must be at least 1")


class _SourceGate:
    """The two rules for one source."""

    def __init__(self, source: Source, policy: RateLimitPolicy, clock: Clock) -> None:
        self._source = source
        self._policy = policy
        self._clock = clock
        self._places = asyncio.Semaphore(policy.max_concurrent)
        self._next_start = -math.inf

    async def enter(self, deadline_at: float | None) -> None:
        await self._take_place(deadline_at)
        try:
            await self._wait_for_spacing(deadline_at)
        except BaseException:
            self._places.release()
            raise

    def leave(self) -> None:
        self._places.release()

    async def _take_place(self, deadline_at: float | None) -> None:
        if not self._places.locked():
            await self._places.acquire()  # a free place: returns without waiting
            return
        if deadline_at is None:
            await self._places.acquire()
            return
        remaining = deadline_at - self._clock.monotonic()
        if remaining <= 0:
            raise self._deadline_error("a free place")
        try:
            await run_within(self._clock, remaining, self._places.acquire())
        except TimeLimitReached:
            raise self._deadline_error("a free place") from None

    async def _wait_for_spacing(self, deadline_at: float | None) -> None:
        now = self._clock.monotonic()
        start = max(now, self._next_start)
        if deadline_at is not None and start > deadline_at:
            raise self._deadline_error("the minimum spacing")
        # Reserve before sleeping, so the next caller counts from this start.
        self._next_start = start + self._policy.min_interval_seconds
        if start > now:
            await self._clock.sleep(start - now)

    def _deadline_error(self, waiting_for: str) -> SourceDeadlineError:
        return SourceDeadlineError(
            self._source,
            f"the fetch deadline would run out while waiting for {waiting_for} (rate limiter)",
        )


class RateLimiter:
    """One gate per configured source. Use `slot` around each request."""

    def __init__(
        self, policies: Mapping[Source, RateLimitPolicy], clock: Clock | None = None
    ) -> None:
        if not policies:
            raise ValueError("the rate limiter needs a policy for at least one source")
        used_clock = clock if clock is not None else SystemClock()
        self._gates = {
            source: _SourceGate(source, policy, used_clock) for source, policy in policies.items()
        }

    @asynccontextmanager
    async def slot(
        self, source: Source, *, deadline_at: float | None = None
    ) -> AsyncIterator[None]:
        """Wait for a free place and the spacing, hold the place inside the block.

        Raises `SourceDeadlineError` when the wait cannot end before `deadline_at`. Raises
        `ValueError` for a source that has no policy (a setup mistake, never silently unlimited).
        """
        gate = self._gates.get(source)
        if gate is None:
            raise ValueError(f"no rate limit policy for source {source.value}")
        await gate.enter(deadline_at)
        try:
            yield
        finally:
            gate.leave()
