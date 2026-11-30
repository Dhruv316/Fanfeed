"""ResilientFetcher and its factory (A06a-2 part 2). Virtual clock, fake inner fetchers, fake
random source: nothing sleeps for real and nothing touches the network. All values are MADE UP."""

import asyncio
import heapq
import json
from collections.abc import AsyncIterator, Awaitable, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from fanfeed.config.settings import load_settings
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceCoolDownError,
    SourceFormatError,
    SourceHttpStatusError,
    SourceUnavailableError,
)
from fanfeed.sources.fetch import block_detection
from fanfeed.sources.fetch import factory as factory_module
from fanfeed.sources.fetch import resilient as resilient_module
from fanfeed.sources.fetch.circuit_breaker import CircuitBreaker, CoolDownPolicy, Permit
from fanfeed.sources.fetch.factory import build_resilient_fetchers
from fanfeed.sources.fetch.health import SourceHealth
from fanfeed.sources.fetch.models import Expect, FetchRequest, RawResponse
from fanfeed.sources.fetch.policy import SourcePolicy
from fanfeed.sources.fetch.rate_limiter import RateLimiter, RateLimitPolicy
from fanfeed.sources.fetch.resilient import ResilientFetcher
from fanfeed.sources.fetch.retry import RetryPolicy

SOURCE = Source.FLASHSCORE
START = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
JSON_BODY = json.dumps({"made": "up"}).encode()
HTML_BODY = b"<!DOCTYPE html><html><body>made-up page</body></html>"


# ---- test doubles ------------------------------------------------------------------------------


class FakeClock:
    """Virtual time. `run` moves time to the next timer whenever every task is idle."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []
        self._timers: list[tuple[float, int, asyncio.Future[None]]] = []
        self._counter = 0

    def monotonic(self) -> float:
        return self.now

    def utc_now(self) -> datetime:
        return START + timedelta(seconds=self.now - 1000.0)

    def advance(self, seconds: float) -> None:
        self.now += seconds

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
            if future.done():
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


def response(
    *,
    status: int = 200,
    body: bytes = JSON_BODY,
    content_type: str | None = "application/json",
    source: Source = SOURCE,
) -> RawResponse:
    headers = {} if content_type is None else {"content-type": content_type}
    return RawResponse(
        source=source,
        url="https://example.invalid/made-up",
        status=status,
        headers=headers,
        body=body,
        fetched_at=START,
        elapsed_ms=1,
    )


def blocked(status: int = 403, retry_after: float | None = None) -> SourceBlockedError:
    return SourceBlockedError(
        SOURCE, "made-up block", status=status, retry_after_seconds=retry_after
    )


def unavailable() -> SourceUnavailableError:
    return SourceUnavailableError(SOURCE, "made-up server error", True, 503)


Outcome = RawResponse | BaseException


class FakeInner:
    """Answers from a script (the last outcome repeats). Never touches a network."""

    def __init__(
        self,
        clock: FakeClock,
        script: list[Outcome],
        *,
        duration: float = 0.0,
        events: list[str] | None = None,
    ) -> None:
        self._clock = clock
        self._script = script
        self._duration = duration
        self._events = events
        self.calls = 0
        self.closed = False

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        if self._events is not None:
            self._events.append("fetch")
        outcome = self._script[min(self.calls, len(self._script)) - 1]
        if self._duration:
            await self._clock.sleep(self._duration)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    async def aclose(self) -> None:
        self.closed = True


class RecordingLog:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def warning(self, event: str, **fields: Any) -> None:
        self.events.append((event, fields))

    def info(self, event: str, **fields: Any) -> None:
        self.events.append((event, fields))

    def names(self) -> list[str]:
        return [name for name, _ in self.events]

    def fields(self, event: str) -> list[dict[str, Any]]:
        return [fields for name, fields in self.events if name == event]


@pytest.fixture
def log(monkeypatch: pytest.MonkeyPatch) -> RecordingLog:
    recorder = RecordingLog()
    monkeypatch.setattr(resilient_module, "_log", recorder)
    return recorder


def request(expect: Expect = "json", source: Source = SOURCE) -> FetchRequest:
    return FetchRequest(source=source, url="https://example.invalid/made-up", expect=expect)


def policy(
    *,
    attempts: int = 3,
    blocks: int = 3,
    first: float = 60.0,
    maximum: float = 300.0,
    interval: float = 0.0,
    deadline: float = 20.0,
) -> SourcePolicy:
    return SourcePolicy(
        rate_limit=RateLimitPolicy(min_interval_seconds=interval, max_concurrent=1),
        retry=RetryPolicy(
            max_attempts=attempts,
            backoff_base_seconds=1.0,
            backoff_cap_seconds=8.0,
            deadline_seconds=deadline,
        ),
        cool_down=CoolDownPolicy(blocks, first, maximum),
    )


def build(
    clock: FakeClock,
    script: list[Outcome],
    source_policy: SourcePolicy | None = None,
    *,
    duration: float = 0.0,
) -> tuple[ResilientFetcher, FakeInner]:
    used = source_policy or policy()
    inner = FakeInner(clock, script, duration=duration)
    limiter = RateLimiter({SOURCE: used.rate_limit}, clock)
    fetcher = ResilientFetcher(
        SOURCE,
        inner,
        used,
        limiter=limiter,
        clock=clock,
        random_source=lambda: 0.0,
        utc_now=clock.utc_now,
    )
    return fetcher, inner


# ---- the ORDER of operations ------------------------------------------------------------------


class RecordingBreaker(CircuitBreaker):
    def __init__(self, events: list[str], *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._events = events

    def check(self) -> Permit:
        self._events.append("breaker.check")
        return super().check()

    def record_success(self, permit: Permit) -> None:
        self._events.append("breaker.success")
        super().record_success(permit)

    def record_block(self, permit: Permit) -> None:
        self._events.append("breaker.block")
        super().record_block(permit)

    def record_failure(self, permit: Permit) -> None:
        self._events.append("breaker.failure")
        super().record_failure(permit)


class RecordingHealth(SourceHealth):
    def __init__(self, events: list[str], *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._events = events

    def record_ok(self) -> None:
        self._events.append("health.ok")
        super().record_ok()

    def record_blocked(self) -> None:
        self._events.append("health.blocked")
        super().record_blocked()

    def record_failed(self) -> None:
        self._events.append("health.failed")
        super().record_failed()

    def record_retry(self) -> None:
        self._events.append("health.retry")
        super().record_retry()


class RecordingGate:
    def __init__(self, events: list[str]) -> None:
        self._events = events

    @asynccontextmanager
    async def slot(
        self, source: Source, *, deadline_at: float | None = None
    ) -> AsyncIterator[None]:
        self._events.append("limiter")
        yield


def recording_build(
    clock: FakeClock, script: list[Outcome], monkeypatch: pytest.MonkeyPatch
) -> tuple[ResilientFetcher, list[str]]:
    events: list[str] = []
    used = policy()
    breaker = RecordingBreaker(events, SOURCE, used.cool_down, clock=clock, utc_now=clock.utc_now)
    health = RecordingHealth(events, SOURCE, breaker=breaker, utc_now=clock.utc_now)
    real_check = block_detection.check_response

    def recording_check(res: RawResponse, expect: Expect) -> Any:
        events.append("detect")
        return real_check(res, expect)

    monkeypatch.setattr(block_detection, "check_response", recording_check)
    fetcher = ResilientFetcher(
        SOURCE,
        FakeInner(clock, script, events=events),
        used,
        limiter=RecordingGate(events),
        clock=clock,
        random_source=lambda: 0.0,
        utc_now=clock.utc_now,
        breaker=breaker,
        health=health,
    )
    return fetcher, events


async def test_order_on_success_is_breaker_limiter_fetch_detection_health(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FakeClock()
    fetcher, events = recording_build(clock, [response()], monkeypatch)
    await clock.run_one(fetcher.fetch(request()))
    assert events == ["breaker.check", "limiter", "fetch", "detect", "health.ok", "breaker.success"]


async def test_order_with_a_retry_puts_the_limiter_before_every_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FakeClock()
    fetcher, events = recording_build(clock, [unavailable(), response()], monkeypatch)
    await clock.run_one(fetcher.fetch(request()))
    assert events == [
        "breaker.check",
        "limiter",
        "fetch",
        "health.retry",
        "limiter",
        "fetch",
        "detect",
        "health.ok",
        "breaker.success",
    ]


async def test_order_on_a_status_block_skips_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = FakeClock()
    fetcher, events = recording_build(clock, [blocked(403)], monkeypatch)
    with pytest.raises(SourceBlockedError):
        await clock.run_one(fetcher.fetch(request()))
    assert events == ["breaker.check", "limiter", "fetch", "health.blocked", "breaker.block"]


async def test_order_on_a_suspected_block_runs_detection_before_health(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FakeClock()
    html = response(body=HTML_BODY, content_type="text/html")
    fetcher, events = recording_build(clock, [html], monkeypatch)
    with pytest.raises(SourceBlockedError):
        await clock.run_one(fetcher.fetch(request("json")))
    assert events == [
        "breaker.check",
        "limiter",
        "fetch",
        "detect",
        "health.blocked",
        "breaker.block",
    ]


async def test_order_on_an_ordinary_failure_does_not_touch_the_block_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FakeClock()
    error = SourceHttpStatusError(SOURCE, "made-up not found", 404)
    fetcher, events = recording_build(clock, [error], monkeypatch)
    with pytest.raises(SourceHttpStatusError):
        await clock.run_one(fetcher.fetch(request()))
    assert events == ["breaker.check", "limiter", "fetch", "health.failed", "breaker.failure"]


# ---- fail fast while cooling down --------------------------------------------------------------


async def test_while_cooling_down_nothing_runs_and_nothing_is_counted() -> None:
    clock = FakeClock()
    events: list[str] = []
    used = policy(blocks=2)
    inner = FakeInner(clock, [blocked(403)], events=events)
    breaker = CircuitBreaker(SOURCE, used.cool_down, clock=clock, utc_now=clock.utc_now)
    health = SourceHealth(SOURCE, breaker=breaker, utc_now=clock.utc_now)
    fetcher = ResilientFetcher(
        SOURCE,
        inner,
        used,
        limiter=RecordingGate(events),
        clock=clock,
        utc_now=clock.utc_now,
        breaker=breaker,
        health=health,
    )
    for _ in range(2):
        with pytest.raises(SourceBlockedError):
            await clock.run_one(fetcher.fetch(request()))
    assert fetcher.snapshot().breaker_state == "open"
    calls, slept, seen = inner.calls, list(clock.slept), list(events)
    before = fetcher.snapshot()

    for _ in range(5):
        with pytest.raises(SourceCoolDownError) as caught:
            await clock.run_one(fetcher.fetch(request()))
        assert caught.value.retry_after_seconds == pytest.approx(60.0)
        assert caught.value.retry_at == START + timedelta(seconds=60)

    assert inner.calls == calls == 2  # zero inner calls while cooling down
    assert events == seen  # the limiter was never reached
    assert clock.slept == slept  # nothing waited
    after = fetcher.snapshot()
    assert (after.ok_count, after.blocked_count, after.failed_count) == (
        before.ok_count,
        before.blocked_count,
        before.failed_count,
    )
    assert after.retried_count == before.retried_count


# ---- what opens the breaker, what does not -----------------------------------------------------


async def test_ordinary_failures_never_open_the_breaker() -> None:
    clock = FakeClock()
    errors: list[Outcome] = [
        unavailable(),
        SourceHttpStatusError(SOURCE, "made-up not found", 404),
        SourceFormatError(SOURCE, "made-up format change"),
    ]
    fetcher, inner = build(clock, errors, policy(attempts=1, blocks=2))
    for _ in range(12):
        with pytest.raises(Exception) as caught:  # noqa: B017 - any of the three above
            await clock.run_one(fetcher.fetch(request()))
        assert not isinstance(caught.value, SourceBlockedError)
    snapshot = fetcher.snapshot()
    assert snapshot.breaker_state == "closed"
    assert (snapshot.failed_count, snapshot.blocked_count) == (12, 0)
    assert snapshot.consecutive_failures == 12
    assert inner.calls == 12


async def test_403_and_429_open_it_and_a_success_resets_the_count() -> None:
    clock = FakeClock()
    script: list[Outcome] = [blocked(403), blocked(429), response(), blocked(403), blocked(429)]
    fetcher, _ = build(clock, script, policy(blocks=3))
    for _ in range(2):
        with pytest.raises(SourceBlockedError):
            await clock.run_one(fetcher.fetch(request()))
    await clock.run_one(fetcher.fetch(request()))  # the success: the count of two starts over
    for _ in range(2):
        with pytest.raises(SourceBlockedError):
            await clock.run_one(fetcher.fetch(request()))
    assert fetcher.snapshot().breaker_state == "closed"  # 2 + 2 blocks, but never 3 in a row
    with pytest.raises(SourceBlockedError):
        await clock.run_one(fetcher.fetch(request()))
    assert fetcher.snapshot().breaker_state == "open"


async def test_a_failure_between_blocks_does_not_reset_the_count() -> None:
    clock = FakeClock()
    script: list[Outcome] = [blocked(403), unavailable(), blocked(403), blocked(403)]
    fetcher, _ = build(clock, script, policy(attempts=1, blocks=3))
    for _ in range(4):
        with pytest.raises(Exception):  # noqa: B017 - the type is not the point here
            await clock.run_one(fetcher.fetch(request()))
    assert fetcher.snapshot().breaker_state == "open"


async def test_a_403_is_never_retried_and_goes_through_once() -> None:
    clock = FakeClock()
    fetcher, inner = build(clock, [blocked(403)], policy(attempts=5))
    with pytest.raises(SourceBlockedError):
        await clock.run_one(fetcher.fetch(request()))
    assert inner.calls == 1
    assert fetcher.snapshot().retried_count == 0


async def test_a_429_retried_after_retry_after_then_good_is_a_success_not_a_block() -> None:
    clock = FakeClock()
    fetcher, inner = build(clock, [blocked(429, retry_after=3.0), response()], policy(blocks=1))
    result = await clock.run_one(fetcher.fetch(request()))
    assert result.status == 200
    snapshot = fetcher.snapshot()
    assert (snapshot.ok_count, snapshot.blocked_count, snapshot.retried_count) == (1, 0, 1)
    assert snapshot.breaker_state == "closed"
    assert inner.calls == 2
    assert 3.0 in clock.slept


async def test_a_429_that_stays_a_429_after_the_retries_counts_as_one_block() -> None:
    clock = FakeClock()
    fetcher, inner = build(clock, [blocked(429, retry_after=1.0)], policy(attempts=3, blocks=1))
    with pytest.raises(SourceBlockedError):
        await clock.run_one(fetcher.fetch(request()))
    snapshot = fetcher.snapshot()
    assert inner.calls == 3
    assert (snapshot.blocked_count, snapshot.retried_count) == (1, 2)  # one fetch, two retries
    assert snapshot.breaker_state == "open"  # blocks_to_open=1: that single block opened it


async def test_retries_are_counted_in_the_health_snapshot() -> None:
    clock = FakeClock()
    fetcher, inner = build(clock, [unavailable(), unavailable(), response()], policy(attempts=3))
    await clock.run_one(fetcher.fetch(request()))
    snapshot = fetcher.snapshot()
    assert inner.calls == 3
    assert (snapshot.ok_count, snapshot.retried_count, snapshot.failed_count) == (1, 2, 0)


# ---- block detection ---------------------------------------------------------------------------


async def test_html_where_json_was_expected_counts_as_a_block() -> None:
    clock = FakeClock()
    page = response(body=HTML_BODY, content_type="text/html; charset=utf-8")
    fetcher, inner = build(clock, [page], policy(blocks=3))
    for expected_blocks in (1, 2):
        with pytest.raises(SourceBlockedError) as caught:
            await clock.run_one(fetcher.fetch(request("json")))
        assert not isinstance(caught.value, SourceCoolDownError)
        assert caught.value.status is None  # a suspected block: the HTTP status was 200
        assert fetcher.snapshot().blocked_count == expected_blocks
        assert fetcher.snapshot().breaker_state == "closed"
    with pytest.raises(SourceBlockedError):
        await clock.run_one(fetcher.fetch(request("json")))
    snapshot = fetcher.snapshot()
    assert snapshot.breaker_state == "open"
    assert (snapshot.ok_count, snapshot.blocked_count) == (0, 3)
    with pytest.raises(SourceCoolDownError):
        await clock.run_one(fetcher.fetch(request("json")))
    assert inner.calls == 3


async def test_the_same_page_is_fine_when_a_page_or_anything_was_expected() -> None:
    clock = FakeClock()
    page = response(body=HTML_BODY, content_type="text/html")
    fetcher, _ = build(clock, [page])
    assert (await clock.run_one(fetcher.fetch(request("html")))).status == 200
    assert (await clock.run_one(fetcher.fetch(request("any")))).status == 200
    snapshot = fetcher.snapshot()
    assert (snapshot.ok_count, snapshot.blocked_count) == (2, 0)


async def test_a_format_change_is_a_failure_and_not_a_block() -> None:
    clock = FakeClock()
    wrong = response(body=b"made-up", content_type="application/pdf")
    fetcher, _ = build(clock, [wrong], policy(blocks=1))
    with pytest.raises(SourceFormatError):
        await clock.run_one(fetcher.fetch(request("json")))
    snapshot = fetcher.snapshot()
    assert (snapshot.failed_count, snapshot.blocked_count) == (1, 0)
    assert snapshot.breaker_state == "closed"


async def test_a_204_passes_detection() -> None:
    clock = FakeClock()
    fetcher, _ = build(clock, [response(status=204, body=b"", content_type=None)])
    assert (await clock.run_one(fetcher.fetch(request("json")))).status == 204
    assert fetcher.snapshot().ok_count == 1


# ---- small contracts ---------------------------------------------------------------------------


async def test_closing_closes_the_inner_fetcher() -> None:
    clock = FakeClock()
    fetcher, inner = build(clock, [response()])
    await fetcher.aclose()
    assert inner.closed


async def test_a_request_for_another_source_is_refused_before_anything_runs() -> None:
    clock = FakeClock()
    fetcher, inner = build(clock, [response()])
    with pytest.raises(ValueError, match="rubiscore"):
        await fetcher.fetch(request(source=Source.RUBISCORE))
    assert inner.calls == 0
    assert fetcher.snapshot().breaker_state == "closed"


async def test_a_cancelled_probe_gives_its_place_back() -> None:
    clock = FakeClock()
    fetcher, inner = build(clock, [blocked(403), response()], policy(blocks=1), duration=5.0)
    with pytest.raises(SourceBlockedError):
        await clock.run_one(fetcher.fetch(request()))  # blocks_to_open=1: open now
    clock.advance(60)
    task = asyncio.ensure_future(fetcher.fetch(request()))
    await clock.settle()  # the probe is running (waiting for its 5 virtual seconds)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()
    assert fetcher.snapshot().breaker_state == "half_open"
    result = await clock.run_one(fetcher.fetch(request()))  # the next caller may probe at once
    assert result.status == 200
    assert fetcher.snapshot().breaker_state == "closed"


async def test_a_bug_in_the_inner_fetcher_is_not_hidden_and_does_not_open_the_breaker() -> None:
    clock = FakeClock()
    fetcher, _ = build(clock, [RuntimeError("made-up bug")], policy(blocks=1))
    with pytest.raises(RuntimeError, match="made-up bug"):
        await clock.run_one(fetcher.fetch(request()))
    snapshot = fetcher.snapshot()
    assert (snapshot.failed_count, snapshot.blocked_count) == (1, 0)
    assert snapshot.breaker_state == "closed"


def test_the_probe_lease_is_never_shorter_than_one_whole_fetch() -> None:
    clock = FakeClock()
    long_policy = policy(deadline=600.0)
    inner = FakeInner(clock, [response()])
    fetcher = ResilientFetcher(SOURCE, inner, long_policy, clock=clock, utc_now=clock.utc_now)
    breaker = fetcher._breaker
    assert breaker._lease >= 600.0 + resilient_module.PROBE_LEASE_MARGIN_SECONDS


# ---- the full recovery run ---------------------------------------------------------------------


async def test_full_run_block_cool_down_probe_blocked_doubled_probe_ok_recovered(
    log: RecordingLog,
) -> None:
    clock = FakeClock()
    script: list[Outcome] = [
        response(),  # 1 good answer
        blocked(403),  # 2, 3, 4: the source starts blocking
        blocked(403),
        blocked(403),
        blocked(403),  # 5: the first probe is blocked too
        response(),  # 6: the second probe works
        response(),  # 7: normal life again
    ]
    fetcher, inner = build(clock, script, policy(blocks=3, first=60.0, maximum=300.0), duration=1.0)

    # Step 1: a good answer.
    await clock.run_one(fetcher.fetch(request()))
    snap = fetcher.snapshot()
    assert (snap.ok_count, snap.blocked_count, snap.consecutive_failures) == (1, 0, 0)
    assert snap.breaker_state == "closed" and snap.cooldown_ends_at is None
    assert snap.last_success_at is not None
    assert snap.taken_at.utcoffset() == timedelta(0)

    # Step 2: the source starts blocking. Two blocks do not open it; the third does.
    for number in (1, 2):
        with pytest.raises(SourceBlockedError):
            await clock.run_one(fetcher.fetch(request()))
        snap = fetcher.snapshot()
        assert (snap.blocked_count, snap.consecutive_failures) == (number, number)
        assert snap.breaker_state == "closed"
    with pytest.raises(SourceBlockedError):
        await clock.run_one(fetcher.fetch(request()))
    opened_at = clock.utc_now()
    opened_mono = clock.now
    snap = fetcher.snapshot()
    assert snap.breaker_state == "open"
    assert (snap.ok_count, snap.blocked_count, snap.consecutive_failures) == (1, 3, 3)
    assert snap.cooldown_ends_at == opened_at + timedelta(seconds=60)
    assert inner.calls == 4
    assert log.fields("source_cool_down_opened") == [
        {
            "source": "flashscore",
            "cooldown_seconds": 60.0,
            "cooldown_ends_at": (opened_at + timedelta(seconds=60)).isoformat(),
        }
    ]

    # Step 3: fetches fail fast. No inner call, no count, until the cool-down is over.
    for waited in (0, 30, 29):
        clock.advance(waited)
        with pytest.raises(SourceCoolDownError) as caught:
            await clock.run_one(fetcher.fetch(request()))
        assert caught.value.retry_after_seconds == pytest.approx(60.0 - (clock.now - opened_mono))
    assert inner.calls == 4
    snap = fetcher.snapshot()
    assert (snap.ok_count, snap.blocked_count, snap.failed_count) == (1, 3, 0)
    assert snap.breaker_state == "open"

    # Step 4: the cool-down ends. Two callers arrive together: ONE probe goes out, the other
    # fails fast. The probe is blocked, so the cool-down doubles.
    clock.advance(1)
    assert fetcher.snapshot().breaker_state == "half_open"
    first, second = await clock.run(fetcher.fetch(request()), fetcher.fetch(request()))
    assert isinstance(first, SourceBlockedError) and not isinstance(first, SourceCoolDownError)
    assert isinstance(second, SourceCoolDownError) and second.probe_in_flight
    assert inner.calls == 5  # exactly one more request went out
    reopened_at = clock.utc_now()
    snap = fetcher.snapshot()
    assert snap.breaker_state == "open"
    assert (snap.ok_count, snap.blocked_count, snap.consecutive_failures) == (1, 4, 4)
    assert snap.cooldown_ends_at == reopened_at + timedelta(seconds=120)
    assert log.fields("source_probe_started") == [{"source": "flashscore"}]
    assert log.fields("source_cool_down_doubled") == [
        {
            "source": "flashscore",
            "previous_cooldown_seconds": 60.0,
            "cooldown_seconds": 120.0,
            "at_maximum": False,
            "cooldown_ends_at": (reopened_at + timedelta(seconds=120)).isoformat(),
        }
    ]

    # Step 5: the longer cool-down also fails fast, and 60 seconds are not enough any more.
    clock.advance(60)
    with pytest.raises(SourceCoolDownError):
        await clock.run_one(fetcher.fetch(request()))
    assert inner.calls == 5

    # Step 6: after 120 seconds the next probe works and everything recovers.
    clock.advance(60)
    assert fetcher.snapshot().breaker_state == "half_open"
    result = await clock.run_one(fetcher.fetch(request()))
    assert result.status == 200
    assert inner.calls == 6
    snap = fetcher.snapshot()
    assert snap.breaker_state == "closed" and snap.cooldown_ends_at is None
    assert (snap.ok_count, snap.blocked_count, snap.consecutive_failures) == (2, 4, 0)
    assert snap.last_success_at == clock.utc_now()
    assert log.fields("source_cool_down_closed") == [{"source": "flashscore"}]

    # Step 7: normal life, with no probe and no cool-down.
    await clock.run_one(fetcher.fetch(request()))
    snap = fetcher.snapshot()
    assert (snap.ok_count, snap.breaker_state, inner.calls) == (3, "closed", 7)
    assert len(log.fields("source_probe_started")) == 2


async def test_the_log_lines_carry_no_url_header_or_body(log: RecordingLog) -> None:
    clock = FakeClock()
    secret_url = "https://example.invalid/made-up?token=SECRET-VALUE"
    req = FetchRequest(
        source=SOURCE, url=secret_url, headers={"x-made-up": "SECRET-HEADER"}, expect="json"
    )
    page = response(body=b"SECRET-BODY <html>", content_type="text/html")
    fetcher, _ = build(clock, [page, blocked(403), blocked(403)], policy(blocks=1, first=10.0))
    with pytest.raises(SourceBlockedError):
        await clock.run_one(fetcher.fetch(req))
    clock.advance(10)
    with pytest.raises(SourceBlockedError):
        await clock.run_one(fetcher.fetch(req))
    assert log.names() == [
        "source_cool_down_opened",
        "source_probe_started",
        "source_cool_down_doubled",
    ]
    text = repr(log.events)
    for secret in ("SECRET-VALUE", "SECRET-HEADER", "SECRET-BODY", "example.invalid"):
        assert secret not in text
    for _, fields in log.events:
        assert set(fields) <= {
            "source",
            "cooldown_seconds",
            "cooldown_ends_at",
            "previous_cooldown_seconds",
            "at_maximum",
        }


async def test_a_doubling_that_is_capped_says_so(log: RecordingLog) -> None:
    clock = FakeClock()
    fetcher, _ = build(clock, [blocked(403)], policy(blocks=1, first=100.0, maximum=100.0))
    with pytest.raises(SourceBlockedError):
        await clock.run_one(fetcher.fetch(request()))
    clock.advance(100)
    with pytest.raises(SourceBlockedError):
        await clock.run_one(fetcher.fetch(request()))
    (doubled,) = log.fields("source_cool_down_doubled")
    assert doubled["at_maximum"] is True and doubled["cooldown_seconds"] == 100.0


# ---- the factory -------------------------------------------------------------------------------


def inner_fetchers(
    clock: FakeClock, scripts: Mapping[Source, list[Outcome]]
) -> dict[Source, FakeInner]:
    return {
        source: FakeInner(clock, scripts.get(source, [response(source=source)]))
        for source in Source
    }


def test_the_factory_builds_one_fetcher_per_source() -> None:
    clock = FakeClock()
    inners = inner_fetchers(clock, {})
    built = build_resilient_fetchers(load_settings({}), inners, clock=clock)
    assert set(built) == set(Source) and len(built) == 3
    assert [built[source].source for source in Source] == list(Source)
    assert len({id(fetcher) for fetcher in built.values()}) == 3
    for source in Source:
        assert built[source].snapshot().source is source
        assert built[source].snapshot().breaker_state == "closed"


async def test_the_three_fetchers_share_one_limiter_built_from_the_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FakeClock()
    made: list[Any] = []
    slots: list[Source] = []

    class RecordingLimiter(RateLimiter):
        def __init__(self, policies: Mapping[Source, RateLimitPolicy], clock: Any = None) -> None:
            super().__init__(policies, clock)
            self.policies = dict(policies)
            made.append(self)

        @asynccontextmanager
        async def slot(
            self, source: Source, *, deadline_at: float | None = None
        ) -> AsyncIterator[None]:
            slots.append(source)
            async with super().slot(source, deadline_at=deadline_at):
                yield

    monkeypatch.setattr(factory_module, "RateLimiter", RecordingLimiter)
    settings = load_settings(
        {"FANFEED_SCORES365_MIN_INTERVAL_SECONDS": "7", "FANFEED_FLASHSCORE_MAX_CONCURRENT": "2"}
    )
    built = build_resilient_fetchers(settings, inner_fetchers(clock, {}), clock=clock)
    assert len(made) == 1  # ONE limiter
    assert made[0].policies[Source.SCORES365].min_interval_seconds == 7.0
    assert made[0].policies[Source.FLASHSCORE].max_concurrent == 2
    for source in Source:
        await clock.run_one(built[source].fetch(request(source=source)))
    assert slots == list(Source)  # every fetcher went through that one limiter, for its own source


async def test_the_factory_applies_each_sources_own_settings() -> None:
    clock = FakeClock()
    settings = load_settings(
        {
            "FANFEED_FLASHSCORE_MAX_ATTEMPTS": "2",
            "FANFEED_RUBISCORE_COOLDOWN_AFTER_BLOCKS": "1",
            "FANFEED_SCORES365_MIN_INTERVAL_SECONDS": "7",
        }
    )
    scripts: dict[Source, list[Outcome]] = {
        Source.FLASHSCORE: [unavailable()],
        Source.RUBISCORE: [blocked(403)],
        Source.SCORES365: [response(source=Source.SCORES365)],
    }
    inners = inner_fetchers(clock, scripts)
    built = build_resilient_fetchers(settings, inners, clock=clock, random_source=lambda: 0.0)

    with pytest.raises(SourceUnavailableError):
        await clock.run_one(built[Source.FLASHSCORE].fetch(request(source=Source.FLASHSCORE)))
    assert inners[Source.FLASHSCORE].calls == 2  # its own max attempts

    with pytest.raises(SourceBlockedError):
        await clock.run_one(built[Source.RUBISCORE].fetch(request(source=Source.RUBISCORE)))
    assert built[Source.RUBISCORE].snapshot().breaker_state == "open"  # its own block count
    assert built[Source.FLASHSCORE].snapshot().breaker_state == "closed"  # others unaffected
    with pytest.raises(SourceCoolDownError):
        await clock.run_one(built[Source.RUBISCORE].fetch(request(source=Source.RUBISCORE)))

    slept_before = len(clock.slept)
    for _ in range(2):
        await clock.run_one(built[Source.SCORES365].fetch(request(source=Source.SCORES365)))
    assert 7.0 in clock.slept[slept_before:]  # its own spacing between two starts


async def test_a_cool_down_of_one_source_does_not_stop_the_others() -> None:
    clock = FakeClock()
    scripts: dict[Source, list[Outcome]] = {Source.FLASHSCORE: [blocked(403)]}
    built = build_resilient_fetchers(
        load_settings({"FANFEED_FLASHSCORE_COOLDOWN_AFTER_BLOCKS": "1"}),
        inner_fetchers(clock, scripts),
        clock=clock,
    )
    with pytest.raises(SourceBlockedError):
        await clock.run_one(built[Source.FLASHSCORE].fetch(request(source=Source.FLASHSCORE)))
    assert built[Source.FLASHSCORE].snapshot().breaker_state == "open"
    for source in (Source.RUBISCORE, Source.SCORES365):
        assert (await clock.run_one(built[source].fetch(request(source=source)))).status == 200


async def test_closing_each_built_fetcher_closes_its_own_inner_fetcher() -> None:
    clock = FakeClock()
    inners = inner_fetchers(clock, {})
    built = build_resilient_fetchers(load_settings({}), inners, clock=clock)
    await built[Source.RUBISCORE].aclose()
    assert [inners[source].closed for source in Source] == [False, True, False]
    for fetcher in built.values():
        await fetcher.aclose()
    assert all(inner.closed for inner in inners.values())


def test_the_factory_refuses_a_missing_or_unknown_inner_fetcher() -> None:
    clock = FakeClock()
    inners = inner_fetchers(clock, {})
    missing: dict[Source, FakeInner] = {
        source: inner for source, inner in inners.items() if source is not Source.SCORES365
    }
    with pytest.raises(ValueError, match="scores365"):
        build_resilient_fetchers(load_settings({}), missing, clock=clock)
    with pytest.raises(ValueError, match="unknown"):
        build_resilient_fetchers(
            load_settings({}),
            {**inners, "made-up": inners[Source.FLASHSCORE]},  # type: ignore[dict-item]
            clock=clock,
        )
