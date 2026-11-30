"""Time for the resilience layer (A06a), injectable so tests never sleep for real.

`Clock` has only two members: `monotonic()` and `sleep()`. `run_within` bounds an awaitable by
a number of seconds of THAT clock, using only those two members, so a test clock that moves time
by itself (see tests/unit/test_rate_limiter.py) controls waiting and time limits alike.
"""

import asyncio
import time
from collections.abc import Awaitable
from typing import Protocol


class Clock(Protocol):
    """What the rate limiter and the retry layer need from time."""

    def monotonic(self) -> float:
        """Seconds on a clock that never goes back. Only differences mean anything."""
        ...

    async def sleep(self, seconds: float) -> None:
        """Wait without blocking the event loop (no busy waiting)."""
        ...


class SystemClock:
    """The real clock: `time.monotonic` and `asyncio.sleep`."""

    def monotonic(self) -> float:
        return time.monotonic()

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


class TimeLimitReached(Exception):
    """`run_within` gave up because the time ran out. Never raised by the awaited work itself."""


async def run_within[T](clock: Clock, seconds: float, awaitable: Awaitable[T]) -> T:
    """Await `awaitable`, but stop after `seconds` of `clock` and raise `TimeLimitReached`.

    The work is cancelled when the time runs out. An error raised by the work itself is passed
    on unchanged. If the work finishes at the same moment the timer fires, the result wins.
    """
    work = asyncio.ensure_future(awaitable)
    timer = asyncio.ensure_future(clock.sleep(max(seconds, 0.0)))
    try:
        await asyncio.wait({work, timer}, return_when=asyncio.FIRST_COMPLETED)
        if work.done():
            return work.result()
        raise TimeLimitReached
    finally:
        for task in (work, timer):
            if not task.done():
                task.cancel()
        # Collect both outcomes so no "exception was never retrieved" warning can appear.
        await asyncio.gather(work, timer, return_exceptions=True)
