"""`run_within` and `SystemClock` (A06a-1). Uses a zero time limit, so nothing waits for real."""

import asyncio

import pytest

from fanfeed.sources.fetch.clock import SystemClock, TimeLimitReached, run_within


def test_system_clock_goes_forward() -> None:
    clock = SystemClock()
    first = clock.monotonic()
    second = clock.monotonic()
    assert isinstance(first, float)
    assert second >= first


async def test_run_within_returns_the_result_of_work_that_finishes() -> None:
    async def work() -> str:
        return "done"

    assert await run_within(SystemClock(), 30.0, work()) == "done"
    # A tie (zero limit, work already ready) is won by the work.
    assert await run_within(SystemClock(), 0.0, work()) == "done"


async def test_run_within_stops_work_that_never_finishes_and_cancels_it() -> None:
    state = {"cancelled": False}

    async def hang() -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            state["cancelled"] = True
            raise

    with pytest.raises(TimeLimitReached):
        await run_within(SystemClock(), 0.0, hang())
    assert state["cancelled"] is True


async def test_run_within_passes_on_an_error_of_the_work_unchanged() -> None:
    async def fail() -> None:
        raise TimeoutError("the work's own timeout")  # not a TimeLimitReached

    with pytest.raises(TimeoutError, match="the work's own timeout"):
        await run_within(SystemClock(), 30.0, fail())


async def test_cancelling_the_caller_cancels_the_work() -> None:
    state = {"cancelled": False}

    async def hang() -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            state["cancelled"] = True
            raise

    task = asyncio.ensure_future(run_within(SystemClock(), 3600.0, hang()))
    for _ in range(10):
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert state["cancelled"] is True
