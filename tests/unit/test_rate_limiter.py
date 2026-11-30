"""The per-source rate limiter (A06a-1). A virtual clock moves time; nothing waits for real."""

import asyncio
import heapq
from collections.abc import Awaitable
from typing import Any

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceDeadlineError, SourceTimeoutError
from fanfeed.sources.fetch.rate_limiter import RateLimiter, RateLimitPolicy


class FakeClock:
    """Virtual time. `sleep` waits on a timer; `run` moves time to the next timer whenever every
    task is idle. Nothing here ever waits for real."""

    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []
        self._timers: list[tuple[float, int, asyncio.Future[None]]] = []
        self._counter = 0

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        if seconds <= 0:
            await asyncio.sleep(0)
            return
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        heapq.heappush(self._timers, (self.now + seconds, self._counter, future))
        self._counter += 1
        await future

    async def settle(self) -> None:
        for _ in range(100):
            await asyncio.sleep(0)

    def _fire_next_timer(self) -> bool:
        while self._timers:
            when, _, future = heapq.heappop(self._timers)
            if future.done():  # cancelled by whoever waited on it
                continue
            self.now = max(self.now, when)
            future.set_result(None)
            return True
        return False

    async def run(self, *awaitables: Awaitable[Any]) -> list[Any]:
        """Run to completion. Each outcome is the result, or the exception that was raised."""
        tasks = [asyncio.ensure_future(item) for item in awaitables]
        while True:
            await self.settle()
            if all(task.done() for task in tasks):
                break
            if not self._fire_next_timer():
                raise AssertionError("every task is waiting and none is waiting for time")
        return [
            task.exception() if not task.cancelled() and task.exception() else task.result()
            for task in tasks
        ]

    async def run_one(self, awaitable: Awaitable[Any]) -> Any:
        (outcome,) = await self.run(awaitable)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def make_limiter(clock: FakeClock, **per_source: tuple[float, int]) -> RateLimiter:
    policies = {
        Source(name): RateLimitPolicy(min_interval_seconds=interval, max_concurrent=places)
        for name, (interval, places) in per_source.items()
    }
    return RateLimiter(policies, clock)


async def use_slot(
    limiter: RateLimiter,
    clock: FakeClock,
    source: Source,
    starts: list[float],
    *,
    hold: float = 0.0,
    deadline_at: float | None = None,
) -> None:
    async with limiter.slot(source, deadline_at=deadline_at):
        starts.append(clock.now)
        if hold:
            await clock.sleep(hold)


# ---- policy ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("interval", "places"),
    [(-1.0, 1), (float("nan"), 1), (float("inf"), 1), (1.0, 0), (1.0, -3)],
)
def test_a_bad_policy_is_refused(interval: float, places: int) -> None:
    with pytest.raises(ValueError):
        RateLimitPolicy(min_interval_seconds=interval, max_concurrent=places)


def test_a_zero_interval_is_allowed_and_means_no_spacing() -> None:
    assert RateLimitPolicy(min_interval_seconds=0.0, max_concurrent=1).min_interval_seconds == 0.0


def test_the_limiter_needs_at_least_one_policy() -> None:
    with pytest.raises(ValueError):
        RateLimiter({})


async def test_a_source_without_a_policy_is_a_loud_error_not_unlimited() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(1.0, 1))
    with pytest.raises(ValueError, match="rubiscore"):
        async with limiter.slot(Source.RUBISCORE):
            pass


# ---- spacing ---------------------------------------------------------------------------------


async def test_requests_to_one_source_are_spaced_by_the_minimum_interval() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(2.0, 5))
    starts: list[float] = []
    await clock.run(*(use_slot(limiter, clock, Source.FLASHSCORE, starts) for _ in range(4)))
    assert starts == [0.0, 2.0, 4.0, 6.0]


async def test_the_first_request_does_not_wait() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(30.0, 1))
    starts: list[float] = []
    await clock.run_one(use_slot(limiter, clock, Source.FLASHSCORE, starts))
    assert starts == [0.0]
    assert clock.slept == []


async def test_spacing_counts_from_request_start_not_request_end() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(2.0, 3))
    starts: list[float] = []
    # Each request takes 5 s. The second may still start 2 s after the first.
    await clock.run(
        *(use_slot(limiter, clock, Source.FLASHSCORE, starts, hold=5.0) for _ in range(3))
    )
    assert starts == [0.0, 2.0, 4.0]


async def test_no_extra_wait_when_the_interval_has_already_passed() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(2.0, 1))
    starts: list[float] = []
    await clock.run_one(use_slot(limiter, clock, Source.FLASHSCORE, starts))
    clock.now = 10.0
    await clock.run_one(use_slot(limiter, clock, Source.FLASHSCORE, starts))
    assert starts == [0.0, 10.0]
    assert clock.slept == []  # no sleep at all: nothing to wait for


async def test_a_waiting_request_sleeps_once_for_the_whole_wait_no_busy_waiting() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(5.0, 2))
    starts: list[float] = []
    await clock.run(*(use_slot(limiter, clock, Source.FLASHSCORE, starts) for _ in range(2)))
    assert starts == [0.0, 5.0]
    assert clock.slept == [5.0]  # one sleep of 5 s, not many small ones


async def test_a_zero_interval_never_waits_for_spacing() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(0.0, 5))
    starts: list[float] = []
    await clock.run(*(use_slot(limiter, clock, Source.FLASHSCORE, starts) for _ in range(5)))
    assert starts == [0.0] * 5
    assert clock.slept == []


# ---- concurrency -----------------------------------------------------------------------------


async def test_never_more_requests_at_once_than_the_cap() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(0.0, 2))
    state = {"running": 0, "most": 0}
    starts: list[float] = []

    async def job() -> None:
        async with limiter.slot(Source.FLASHSCORE):
            state["running"] += 1
            state["most"] = max(state["most"], state["running"])
            starts.append(clock.now)
            await clock.sleep(3.0)
            state["running"] -= 1

    await clock.run(*(job() for _ in range(5)))
    assert state["most"] == 2
    assert starts == [0.0, 0.0, 3.0, 3.0, 6.0]
    assert clock.now == 9.0


async def test_a_cap_of_one_runs_requests_one_after_the_other() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(0.0, 1))
    starts: list[float] = []
    await clock.run(
        *(use_slot(limiter, clock, Source.FLASHSCORE, starts, hold=4.0) for _ in range(3))
    )
    assert starts == [0.0, 4.0, 8.0]


async def test_a_place_is_given_back_when_the_block_raises() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(0.0, 1))

    async def failing() -> None:
        async with limiter.slot(Source.FLASHSCORE):
            raise RuntimeError("the request failed")

    outcomes = await clock.run(failing())
    assert isinstance(outcomes[0], RuntimeError)
    starts: list[float] = []
    await clock.run_one(use_slot(limiter, clock, Source.FLASHSCORE, starts))  # would hang if kept
    assert starts == [0.0]


async def test_a_place_is_given_back_when_a_waiter_is_cancelled_during_the_spacing_wait() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(10.0, 1))
    starts: list[float] = []
    await clock.run_one(use_slot(limiter, clock, Source.FLASHSCORE, starts))
    waiter = asyncio.ensure_future(use_slot(limiter, clock, Source.FLASHSCORE, starts))
    await clock.settle()  # the waiter holds the only place and sleeps until its start time
    assert starts == [0.0]
    waiter.cancel()
    await clock.settle()
    assert waiter.cancelled()
    # The place is free again. The cancelled waiter's start time stays reserved: spacing can only
    # get larger, never smaller, so the next start is at 20 (0 + 10 + 10).
    await clock.run_one(use_slot(limiter, clock, Source.FLASHSCORE, starts))
    assert starts == [0.0, 20.0]


# ---- independence between sources ------------------------------------------------------------


async def test_spacing_of_one_source_never_delays_another() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(100.0, 5), rubiscore=(1.0, 5), scores365=(1.0, 5))
    slow: list[float] = []
    other: list[float] = []
    await clock.run(
        *(use_slot(limiter, clock, Source.FLASHSCORE, slow) for _ in range(2)),
        use_slot(limiter, clock, Source.RUBISCORE, other),
        use_slot(limiter, clock, Source.SCORES365, other),
    )
    assert slow == [0.0, 100.0]
    assert other == [0.0, 0.0]  # each source starts at once: they do not share a spacing clock


async def test_a_full_source_does_not_block_another_source() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(0.0, 1), rubiscore=(0.0, 1))
    flash: list[float] = []
    rubi: list[float] = []
    await clock.run(
        use_slot(limiter, clock, Source.FLASHSCORE, flash, hold=50.0),
        use_slot(limiter, clock, Source.FLASHSCORE, flash, hold=50.0),
        use_slot(limiter, clock, Source.RUBISCORE, rubi, hold=1.0),
    )
    assert flash == [0.0, 50.0]
    assert rubi == [0.0]


# ---- the deadline ----------------------------------------------------------------------------


async def test_a_spacing_wait_that_passes_the_deadline_fails_at_once_without_waiting() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(10.0, 3))
    starts: list[float] = []
    await clock.run_one(use_slot(limiter, clock, Source.FLASHSCORE, starts))
    with pytest.raises(SourceDeadlineError):
        await clock.run_one(use_slot(limiter, clock, Source.FLASHSCORE, starts, deadline_at=5.0))
    assert clock.now == 0.0  # it did not wait for the 10 s
    assert starts == [0.0]
    # The refused request reserved nothing: the next one starts at 10, not 20.
    await clock.run_one(use_slot(limiter, clock, Source.FLASHSCORE, starts))
    assert starts == [0.0, 10.0]


async def test_a_spacing_wait_that_ends_exactly_at_the_deadline_is_allowed() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(10.0, 3))
    starts: list[float] = []
    await clock.run_one(use_slot(limiter, clock, Source.FLASHSCORE, starts))
    await clock.run_one(use_slot(limiter, clock, Source.FLASHSCORE, starts, deadline_at=10.0))
    assert starts == [0.0, 10.0]


async def test_waiting_for_a_free_place_counts_against_the_deadline() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(0.0, 1))
    starts: list[float] = []
    holder = asyncio.ensure_future(use_slot(limiter, clock, Source.FLASHSCORE, starts, hold=30.0))
    await clock.settle()
    with pytest.raises(SourceDeadlineError):
        await clock.run_one(use_slot(limiter, clock, Source.FLASHSCORE, starts, deadline_at=5.0))
    assert clock.now == 5.0  # it gave up when the deadline arrived, not before and not after
    await clock.run(holder)
    assert starts == [0.0]
    # The give-up did not leak or steal a place.
    await clock.run_one(use_slot(limiter, clock, Source.FLASHSCORE, starts))
    assert starts == [0.0, 30.0]


async def test_waiting_for_a_place_can_end_before_the_deadline() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(0.0, 1))
    starts: list[float] = []
    await clock.run(
        use_slot(limiter, clock, Source.FLASHSCORE, starts, hold=3.0),
        use_slot(limiter, clock, Source.FLASHSCORE, starts, deadline_at=5.0),
    )
    assert starts == [0.0, 3.0]


async def test_a_deadline_that_already_passed_fails_when_a_wait_would_be_needed() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(0.0, 1))
    starts: list[float] = []
    holder = asyncio.ensure_future(use_slot(limiter, clock, Source.FLASHSCORE, starts, hold=30.0))
    await clock.settle()
    clock.now = 7.0
    with pytest.raises(SourceDeadlineError):
        await clock.run_one(use_slot(limiter, clock, Source.FLASHSCORE, starts, deadline_at=5.0))
    assert clock.now == 7.0
    await clock.run(holder)


async def test_the_deadline_error_is_a_timeout_error_that_names_the_source() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, rubiscore=(10.0, 1))
    starts: list[float] = []
    await clock.run_one(use_slot(limiter, clock, Source.RUBISCORE, starts))
    with pytest.raises(SourceDeadlineError) as caught:
        await clock.run_one(use_slot(limiter, clock, Source.RUBISCORE, starts, deadline_at=1.0))
    assert isinstance(caught.value, SourceTimeoutError)
    assert caught.value.source is Source.RUBISCORE
    assert "rate limiter" in str(caught.value)


async def test_without_a_deadline_a_request_just_waits() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, flashscore=(60.0, 1))
    starts: list[float] = []
    await clock.run(*(use_slot(limiter, clock, Source.FLASHSCORE, starts) for _ in range(3)))
    assert starts == [0.0, 60.0, 120.0]
