"""Retry with backoff and jitter (A06a-1). A virtual clock, a fake fetcher and a fake random
source: nothing sleeps for real, nothing touches the network. All values are MADE UP."""

import asyncio
import heapq
import random
from collections.abc import Awaitable
from datetime import UTC, datetime
from typing import Any

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceDeadlineError,
    SourceError,
    SourceFormatError,
    SourceHttpStatusError,
    SourceTimeoutError,
    SourceUnavailableError,
)
from fanfeed.sources.fetch import retry as retry_module
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.fetch.rate_limiter import RateLimiter, RateLimitPolicy
from fanfeed.sources.fetch.retry import (
    RetryingFetcher,
    RetryPolicy,
    backoff_ceiling,
    backoff_delay,
    retry_reason,
)

SOURCE = Source.FLASHSCORE
REQUEST = FetchRequest(source=SOURCE, url="https://example.invalid/made-up")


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


def ok_response() -> RawResponse:
    return RawResponse(
        source=SOURCE,
        url="https://example.invalid/made-up",
        status=200,
        headers={},
        body=b"{}",
        fetched_at=datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
        elapsed_ms=1,
    )


Outcome = RawResponse | BaseException


class FakeFetcher:
    """Answers from a script (the last outcome repeats). Records when each call started."""

    def __init__(self, clock: FakeClock, script: list[Outcome], duration: float = 0.0) -> None:
        self._clock = clock
        self._script = script
        self._duration = duration
        self.calls: list[float] = []
        self.cancelled = False
        self.closed = False

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls.append(self._clock.now)
        outcome = self._script[min(len(self.calls), len(self._script)) - 1]
        try:
            if self._duration:
                await self._clock.sleep(self._duration)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    async def aclose(self) -> None:
        self.closed = True


class RecordingLog:
    def __init__(self) -> None:
        self.events: list[tuple[str, str, dict[str, Any]]] = []

    def warning(self, event: str, **fields: Any) -> None:
        self.events.append(("warning", event, fields))

    def info(self, event: str, **fields: Any) -> None:
        self.events.append(("info", event, fields))

    def named(self, event: str) -> list[dict[str, Any]]:
        return [fields for _, name, fields in self.events if name == event]


@pytest.fixture
def log(monkeypatch: pytest.MonkeyPatch) -> RecordingLog:
    recorder = RecordingLog()
    monkeypatch.setattr(retry_module, "_log", recorder)
    return recorder


def policy(
    attempts: int = 4, base: float = 1.0, cap: float = 8.0, deadline: float = 60.0
) -> RetryPolicy:
    return RetryPolicy(
        max_attempts=attempts,
        backoff_base_seconds=base,
        backoff_cap_seconds=cap,
        deadline_seconds=deadline,
    )


def unavailable(status: int | None = 503, retryable: bool = True) -> SourceUnavailableError:
    return SourceUnavailableError(SOURCE, "made-up server error", retryable, status)


def timeout() -> SourceTimeoutError:
    return SourceTimeoutError(SOURCE, "made-up timeout")


def blocked(status: int | None, retry_after: float | None = None) -> SourceBlockedError:
    return SourceBlockedError(
        SOURCE, "made-up block", status=status, retry_after_seconds=retry_after
    )


def build(
    clock: FakeClock,
    script: list[Outcome],
    retry_policy: RetryPolicy | None = None,
    *,
    duration: float = 0.0,
    draws: float = 0.0,
    gate: RateLimiter | None = None,
) -> tuple[RetryingFetcher, FakeFetcher]:
    fake = FakeFetcher(clock, script, duration)
    fetcher = RetryingFetcher(
        fake,
        retry_policy or policy(),
        gate=gate,
        clock=clock,
        random_source=lambda: draws,
    )
    return fetcher, fake


def gaps(calls: list[float]) -> list[float]:
    return [round(later - earlier, 6) for earlier, later in zip(calls, calls[1:], strict=False)]


# ---- policy and the pure backoff functions ---------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        {"attempts": 0},
        {"base": 0.0},
        {"base": -1.0},
        {"cap": 0.5},  # below the base of 1
        {"deadline": 0.0},
        {"base": float("nan")},
        {"deadline": float("inf")},
    ],
)
def test_a_bad_retry_policy_is_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        policy(**bad)


def test_one_attempt_means_no_retry_and_is_a_valid_policy() -> None:
    assert policy(attempts=1).max_attempts == 1


def test_the_ceiling_doubles_until_the_cap() -> None:
    p = policy(base=1.0, cap=10.0)
    assert [backoff_ceiling(p, n) for n in range(1, 8)] == [1.0, 2.0, 4.0, 8.0, 10.0, 10.0, 10.0]


def test_the_ceiling_never_overflows_for_a_large_retry_number() -> None:
    assert backoff_ceiling(policy(base=1.0, cap=8.0), 10_000) == 8.0


def test_retry_numbers_start_at_one() -> None:
    with pytest.raises(ValueError):
        backoff_ceiling(policy(), 0)


def test_the_delay_is_half_the_ceiling_plus_a_share_of_the_other_half() -> None:
    p = policy(base=4.0, cap=100.0)
    assert backoff_delay(p, 1, 0.0) == 2.0
    assert backoff_delay(p, 1, 0.5) == 3.0
    assert backoff_delay(p, 1, 1.0) == 4.0
    assert backoff_delay(p, 2, 0.0) == 4.0  # ceiling 8


def test_the_delay_needs_a_random_number_between_0_and_1() -> None:
    with pytest.raises(ValueError):
        backoff_delay(policy(), 1, 1.5)
    with pytest.raises(ValueError):
        backoff_delay(policy(), 1, -0.1)


@pytest.mark.parametrize("seed", range(5))
def test_with_real_random_numbers_every_delay_stays_inside_its_bounds(seed: int) -> None:
    rng = random.Random(seed)
    for base, cap in [(1.0, 8.0), (0.5, 0.5), (2.0, 300.0), (7.0, 7.0), (0.1, 60.0)]:
        p = policy(base=base, cap=cap)
        previous_ceiling = 0.0
        for retry_number in range(1, 40):
            ceiling = backoff_ceiling(p, retry_number)
            assert ceiling <= cap
            assert ceiling >= previous_ceiling  # never shrinks
            previous_ceiling = ceiling
            for _ in range(50):
                delay = backoff_delay(p, retry_number, rng.random())
                assert ceiling / 2 <= delay <= ceiling
                assert delay <= cap


# ---- which errors are retried ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (timeout(), "timeout"),
        (unavailable(503), "unavailable"),
        (unavailable(None), "unavailable"),
        (unavailable(503, retryable=False), None),
        (blocked(429, 5.0), "rate_limited"),
        (blocked(429, 0.0), "rate_limited"),
        (blocked(429, None), None),
        (blocked(403, 5.0), None),
        (blocked(403), None),
        (blocked(None), None),
        (SourceHttpStatusError(SOURCE, "made-up", 404), None),
        (SourceFormatError(SOURCE, "made-up"), None),
        (SourceDeadlineError(SOURCE, "made-up"), None),
    ],
)
def test_retry_reason(error: SourceError, expected: str | None) -> None:
    assert retry_reason(error) == expected


# ---- retries and the backoff schedule --------------------------------------------------------


async def test_a_success_on_the_first_try_has_no_retry_and_no_wait(log: RecordingLog) -> None:
    clock = FakeClock()
    fetcher, fake = build(clock, [ok_response()])
    response = await clock.run_one(fetcher.fetch(REQUEST))
    assert response.status == 200
    assert fake.calls == [0.0]
    assert log.events == []


@pytest.mark.parametrize("error", [timeout(), unavailable(503), unavailable(None)])
async def test_a_retryable_error_is_retried_and_the_later_success_is_returned(
    error: SourceError,
) -> None:
    clock = FakeClock()
    fetcher, fake = build(clock, [error, error, ok_response()])
    response = await clock.run_one(fetcher.fetch(REQUEST))
    assert response.status == 200
    assert len(fake.calls) == 3


async def test_the_backoff_schedule_with_jitter_inside_its_bounds() -> None:
    clock = FakeClock()
    draws = iter([0.0, 0.5, 1.0])
    fake = FakeFetcher(clock, [unavailable()])
    fetcher = RetryingFetcher(
        fake, policy(attempts=4, base=1.0, cap=8.0), clock=clock, random_source=lambda: next(draws)
    )
    with pytest.raises(SourceUnavailableError):
        await clock.run_one(fetcher.fetch(REQUEST))
    # Ceilings 1, 2, 4. Delays: 1/2 + 0 = 0.5, 2/2 + 0.5 = 1.5, 4/2 + 2 = 4.
    assert gaps(fake.calls) == [0.5, 1.5, 4.0]
    assert len(fake.calls) == 4  # exactly max_attempts


async def test_the_wait_never_goes_above_the_cap_however_many_retries() -> None:
    clock = FakeClock()
    fetcher, fake = build(clock, [unavailable()], policy(attempts=10, base=1.0, cap=3.0), draws=1.0)
    with pytest.raises(SourceUnavailableError):
        await clock.run_one(fetcher.fetch(REQUEST))
    assert gaps(fake.calls) == [1.0, 2.0, 3.0, 3.0, 3.0, 3.0, 3.0, 3.0, 3.0]


async def test_with_real_random_numbers_every_wait_is_inside_its_bounds() -> None:
    clock = FakeClock()
    p = policy(attempts=6, base=1.0, cap=8.0, deadline=1000.0)
    fake = FakeFetcher(clock, [unavailable()])
    fetcher = RetryingFetcher(fake, p, clock=clock, random_source=random.Random(7).random)
    with pytest.raises(SourceUnavailableError):
        await clock.run_one(fetcher.fetch(REQUEST))
    for retry_number, wait in enumerate(gaps(fake.calls), start=1):
        ceiling = backoff_ceiling(p, retry_number)
        assert ceiling / 2 - 1e-9 <= wait <= ceiling + 1e-9


async def test_the_last_error_is_raised_after_the_attempts_run_out(log: RecordingLog) -> None:
    clock = FakeClock()
    last = unavailable(502)
    fetcher, fake = build(clock, [unavailable(500), unavailable(503), last], policy(attempts=3))
    with pytest.raises(SourceUnavailableError) as caught:
        await clock.run_one(fetcher.fetch(REQUEST))
    assert caught.value is last
    assert len(fake.calls) == 3
    stopped = log.named("fetch_retry_stopped")
    assert stopped and stopped[0]["why"] == "attempts"


async def test_one_attempt_means_no_retry_at_all() -> None:
    clock = FakeClock()
    fetcher, fake = build(clock, [unavailable()], policy(attempts=1))
    with pytest.raises(SourceUnavailableError):
        await clock.run_one(fetcher.fetch(REQUEST))
    assert len(fake.calls) == 1


async def test_every_retry_is_logged_with_source_attempt_and_wait(log: RecordingLog) -> None:
    clock = FakeClock()
    fetcher, _ = build(
        clock, [unavailable(503), timeout(), ok_response()], policy(base=2.0), draws=1.0
    )
    await clock.run_one(fetcher.fetch(REQUEST))
    retries = log.named("fetch_retry")
    assert len(retries) == 2
    assert retries[0]["source"] == "flashscore"
    assert retries[0]["attempt"] == 1
    assert retries[0]["next_attempt"] == 2
    assert retries[0]["wait_seconds"] == 2.0
    assert retries[0]["reason"] == "unavailable"
    assert retries[0]["status"] == 503
    assert retries[1]["attempt"] == 2
    assert retries[1]["wait_seconds"] == 4.0
    assert retries[1]["reason"] == "timeout"
    assert all(level == "warning" for level, name, _ in log.events if name == "fetch_retry")
    for fields in retries:  # nothing that could hold a URL, header or body
        assert not {"url", "headers", "body"} & set(fields)


# ---- errors that must never be retried -------------------------------------------------------


@pytest.mark.parametrize(
    "error",
    [
        blocked(403),
        blocked(403, 30.0),
        blocked(None),  # for example a CAPTCHA page: no status
        blocked(429),  # 429 without Retry-After
        unavailable(503, retryable=False),
        SourceHttpStatusError(SOURCE, "made-up", 404),
        SourceFormatError(SOURCE, "made-up"),
        SourceDeadlineError(SOURCE, "made-up"),
    ],
)
async def test_these_errors_go_up_at_once_with_one_call_and_no_wait(error: SourceError) -> None:
    clock = FakeClock()
    fetcher, fake = build(clock, [error, ok_response()])
    with pytest.raises(type(error)) as caught:
        await clock.run_one(fetcher.fetch(REQUEST))
    assert caught.value is error
    assert fake.calls == [0.0]
    assert clock.now == 0.0


async def test_an_error_that_is_not_a_source_error_is_never_hidden_or_retried() -> None:
    clock = FakeClock()
    fetcher, fake = build(clock, [RuntimeError("a bug"), ok_response()])
    with pytest.raises(RuntimeError, match="a bug"):
        await clock.run_one(fetcher.fetch(REQUEST))
    assert fake.calls == [0.0]


# ---- 429 and Retry-After ---------------------------------------------------------------------


async def test_a_429_waits_exactly_the_retry_after_and_tries_again(log: RecordingLog) -> None:
    clock = FakeClock()
    fetcher, fake = build(clock, [blocked(429, 7.0), ok_response()], draws=0.0)
    response = await clock.run_one(fetcher.fetch(REQUEST))
    assert response.status == 200
    assert gaps(fake.calls) == [7.0]  # not the (shorter) backoff
    retry = log.named("fetch_retry")[0]
    assert retry["wait_seconds"] == 7.0
    assert retry["reason"] == "rate_limited"
    assert retry["status"] == 429


async def test_a_retry_after_that_does_not_fit_in_the_deadline_goes_up_at_once() -> None:
    clock = FakeClock()
    error = blocked(429, 100.0)
    fetcher, fake = build(clock, [error, ok_response()], policy(deadline=60.0))
    with pytest.raises(SourceBlockedError) as caught:
        await clock.run_one(fetcher.fetch(REQUEST))
    assert caught.value is error
    assert caught.value.retry_after_seconds == 100.0  # still there for the cool-down (part 2)
    assert fake.calls == [0.0]
    assert clock.now == 0.0  # it did not wait at all


async def test_a_retry_after_equal_to_the_time_left_is_not_waited_for() -> None:
    clock = FakeClock()
    fetcher, fake = build(clock, [blocked(429, 60.0), ok_response()], policy(deadline=60.0))
    with pytest.raises(SourceBlockedError):
        await clock.run_one(fetcher.fetch(REQUEST))
    assert fake.calls == [0.0]  # no time would be left for the next attempt


async def test_a_retry_after_just_inside_the_deadline_is_honored() -> None:
    clock = FakeClock()
    fetcher, fake = build(clock, [blocked(429, 59.5), ok_response()], policy(deadline=60.0))
    await clock.run_one(fetcher.fetch(REQUEST))
    assert gaps(fake.calls) == [59.5]


async def test_the_time_a_failed_attempt_took_is_part_of_the_time_left() -> None:
    clock = FakeClock()
    # The attempt takes 10 s, then answers 429 with Retry-After 55: 10 + 55 > 60.
    fetcher, fake = build(
        clock, [blocked(429, 55.0), ok_response()], policy(deadline=60.0), duration=10.0
    )
    with pytest.raises(SourceBlockedError):
        await clock.run_one(fetcher.fetch(REQUEST))
    assert len(fake.calls) == 1
    assert clock.now == 10.0


async def test_429_retries_count_against_the_attempt_limit() -> None:
    clock = FakeClock()
    fetcher, fake = build(clock, [blocked(429, 1.0)], policy(attempts=3))
    with pytest.raises(SourceBlockedError):
        await clock.run_one(fetcher.fetch(REQUEST))
    assert gaps(fake.calls) == [1.0, 1.0]
    assert len(fake.calls) == 3


async def test_a_403_after_a_retryable_error_is_not_retried() -> None:
    clock = FakeClock()
    fetcher, fake = build(clock, [unavailable(), blocked(403), ok_response()])
    with pytest.raises(SourceBlockedError):
        await clock.run_one(fetcher.fetch(REQUEST))
    assert len(fake.calls) == 2


# ---- the deadline ----------------------------------------------------------------------------


async def test_no_retry_is_started_that_would_end_after_the_deadline(log: RecordingLog) -> None:
    clock = FakeClock()
    last = unavailable()
    fetcher, fake = build(
        clock, [last], policy(attempts=10, base=4.0, cap=8.0, deadline=5.0), draws=1.0
    )
    with pytest.raises(SourceUnavailableError) as caught:
        await clock.run_one(fetcher.fetch(REQUEST))
    # First wait 4 s fits (ends at 4 < 5). The second wait is 8 s and does not fit: stop.
    assert fake.calls == [0.0, 4.0]
    assert clock.now == 4.0
    assert caught.value is last
    assert log.named("fetch_retry_stopped")[0]["why"] == "deadline"


@pytest.mark.parametrize("duration", [0.0, 0.5, 3.0, 7.0])
@pytest.mark.parametrize("deadline", [4.0, 10.0, 25.0])
@pytest.mark.parametrize("draws", [0.0, 1.0])
async def test_one_fetch_never_runs_longer_than_the_deadline(
    duration: float, deadline: float, draws: float
) -> None:
    clock = FakeClock()
    fetcher, _ = build(
        clock,
        [timeout()],
        policy(attempts=10, base=1.0, cap=8.0, deadline=deadline),
        duration=duration,
        draws=draws,
    )
    with pytest.raises(SourceError):
        await clock.run_one(fetcher.fetch(REQUEST))
    assert clock.now <= deadline


async def test_an_attempt_that_is_still_running_at_the_deadline_is_cut_off() -> None:
    clock = FakeClock()
    fetcher, fake = build(clock, [ok_response()], policy(deadline=10.0), duration=1000.0)
    with pytest.raises(SourceDeadlineError):
        await clock.run_one(fetcher.fetch(REQUEST))
    assert clock.now == 10.0
    assert fake.cancelled is True
    assert len(fake.calls) == 1  # a deadline is never retried


async def test_the_deadline_is_counted_from_the_start_of_each_fetch() -> None:
    clock = FakeClock()
    fetcher, fake = build(clock, [ok_response()], policy(deadline=10.0), duration=6.0)
    clock.now = 500.0
    await clock.run_one(fetcher.fetch(REQUEST))
    await clock.run_one(fetcher.fetch(REQUEST))  # a second fetch gets a fresh 10 s
    assert fake.calls == [500.0, 506.0]


async def test_the_deadline_error_keeps_the_earlier_failure_as_its_cause() -> None:
    clock = FakeClock()
    # Attempt 1 fails after 6 s; the wait of 2 s fits (ends at 8 of 10); attempt 2 hangs.
    first = unavailable()

    class TwoStep(FakeFetcher):
        async def fetch(self, request: FetchRequest) -> RawResponse:
            self.calls.append(self._clock.now)
            if len(self.calls) == 1:
                await self._clock.sleep(6.0)
                raise first
            await self._clock.sleep(1000.0)
            return ok_response()

    fake = TwoStep(clock, [])
    fetcher = RetryingFetcher(
        fake, policy(base=4.0, cap=8.0, deadline=10.0), clock=clock, random_source=lambda: 0.0
    )
    with pytest.raises(SourceDeadlineError) as caught:
        await clock.run_one(fetcher.fetch(REQUEST))
    assert caught.value.__cause__ is first
    assert clock.now == 10.0


# ---- the rate limiter inside the retry loop --------------------------------------------------


def limiter(clock: FakeClock, interval: float, places: int = 2) -> RateLimiter:
    return RateLimiter(
        {SOURCE: RateLimitPolicy(min_interval_seconds=interval, max_concurrent=places)}, clock
    )


async def test_every_retry_waits_for_its_turn_at_the_rate_limiter() -> None:
    clock = FakeClock()
    fetcher, fake = build(
        clock,
        [unavailable(), ok_response()],
        policy(base=1.0, deadline=60.0),
        draws=0.0,
        gate=limiter(clock, interval=5.0),
    )
    await clock.run_one(fetcher.fetch(REQUEST))
    # The backoff alone would retry at 0.5. The limiter holds it until 5 s after the first start.
    assert fake.calls == [0.0, 5.0]


async def test_waiting_for_the_limiter_counts_against_the_deadline() -> None:
    clock = FakeClock()
    shared = limiter(clock, interval=10.0, places=5)
    first_fetcher, first_fake = build(clock, [ok_response()], policy(deadline=5.0), gate=shared)
    second_fetcher, second_fake = build(clock, [ok_response()], policy(deadline=5.0), gate=shared)
    outcomes = await clock.run(first_fetcher.fetch(REQUEST), second_fetcher.fetch(REQUEST))
    assert isinstance(outcomes[0], RawResponse)
    assert isinstance(outcomes[1], SourceDeadlineError)  # its turn was at 10 s, deadline 5 s
    assert second_fake.calls == []  # the request never went out
    assert first_fake.calls == [0.0]
    assert clock.now == 0.0  # and it did not wait to find out


async def test_time_spent_waiting_for_the_limiter_shortens_the_attempt() -> None:
    clock = FakeClock()
    shared = limiter(clock, interval=4.0, places=5)
    first_fetcher, _ = build(clock, [ok_response()], policy(deadline=5.0), gate=shared)
    second_fetcher, second_fake = build(
        clock, [ok_response()], policy(deadline=5.0), duration=3.0, gate=shared
    )
    outcomes = await clock.run(first_fetcher.fetch(REQUEST), second_fetcher.fetch(REQUEST))
    assert isinstance(outcomes[0], RawResponse)
    # It started at 4 s (after the limiter wait) with 1 s left. Its 3 s request is cut off at 5.
    assert second_fake.calls == [4.0]
    assert isinstance(outcomes[1], SourceDeadlineError)
    assert clock.now == 5.0
    assert second_fake.cancelled is True


async def test_a_limiter_wait_that_passes_the_deadline_after_a_failure_names_that_failure() -> None:
    clock = FakeClock()
    first = unavailable()
    fetcher, fake = build(
        clock,
        [first],
        policy(attempts=5, base=1.0, cap=8.0, deadline=8.0),
        draws=1.0,
        gate=limiter(clock, interval=5.0),
    )
    with pytest.raises(SourceDeadlineError) as caught:
        await clock.run_one(fetcher.fetch(REQUEST))
    # Attempts at 0 and 5. After the second failure the wait is 2 s (to 7), the limiter's next
    # turn would be at 10, beyond the deadline of 8: stop without a third request.
    assert fake.calls == [0.0, 5.0]
    assert isinstance(caught.value.__cause__, SourceUnavailableError)
    assert clock.now <= 8.0


async def test_the_limiter_place_is_held_only_while_a_request_runs_not_during_backoff() -> None:
    clock = FakeClock()
    shared = limiter(clock, interval=0.0, places=1)
    failing, failing_fake = build(
        clock, [unavailable(), ok_response()], policy(base=8.0, cap=8.0), draws=1.0, gate=shared
    )
    other, other_fake = build(clock, [ok_response()], gate=shared)
    await clock.run(failing.fetch(REQUEST), other.fetch(REQUEST))
    # The other fetch used the only place while the first one was waiting out its 8 s backoff.
    assert other_fake.calls == [0.0]
    assert failing_fake.calls == [0.0, 8.0]


async def test_each_source_has_its_own_spacing_inside_retrying_fetchers() -> None:
    clock = FakeClock()
    shared = RateLimiter(
        {
            Source.FLASHSCORE: RateLimitPolicy(min_interval_seconds=50.0, max_concurrent=1),
            Source.RUBISCORE: RateLimitPolicy(min_interval_seconds=1.0, max_concurrent=1),
        },
        clock,
    )
    flash_fake = FakeFetcher(clock, [ok_response()])
    rubi_fake = FakeFetcher(clock, [ok_response()])
    flash = RetryingFetcher(flash_fake, policy(deadline=1000.0), gate=shared, clock=clock)
    rubi = RetryingFetcher(rubi_fake, policy(deadline=1000.0), gate=shared, clock=clock)
    rubi_request = FetchRequest(source=Source.RUBISCORE, url="https://example.invalid/r")
    await clock.run(
        flash.fetch(REQUEST),
        flash.fetch(REQUEST),
        rubi.fetch(rubi_request),
    )
    assert flash_fake.calls == [0.0, 50.0]
    assert rubi_fake.calls == [0.0]


# ---- closing ---------------------------------------------------------------------------------


async def test_aclose_closes_the_inner_fetcher() -> None:
    clock = FakeClock()
    fetcher, fake = build(clock, [ok_response()])
    await fetcher.aclose()
    assert fake.closed is True
