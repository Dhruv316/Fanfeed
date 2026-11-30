"""Per-source health snapshot (A06a-2 part 1). Fake clock, made-up data."""

from dataclasses import FrozenInstanceError, fields
from datetime import UTC, datetime, timedelta

import pytest

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.circuit_breaker import CircuitBreaker, CoolDownPolicy
from fanfeed.sources.fetch.health import HealthSnapshot, SourceHealth

SOURCE = Source.FLASHSCORE
START = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self) -> None:
        self.now = 500.0

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        raise AssertionError("not used")

    def utc_now(self) -> datetime:
        return START + timedelta(seconds=self.now - 500.0)


def make(with_breaker: bool = True) -> tuple[SourceHealth, CircuitBreaker, FakeClock]:
    clock = FakeClock()
    breaker = CircuitBreaker(
        SOURCE, CoolDownPolicy(2, 60.0, 600.0), clock=clock, utc_now=clock.utc_now
    )
    health = SourceHealth(SOURCE, breaker=breaker if with_breaker else None, utc_now=clock.utc_now)
    return health, breaker, clock


def test_a_new_source_has_empty_counters_and_a_closed_breaker() -> None:
    health, _, clock = make()
    snap = health.snapshot()
    assert snap == HealthSnapshot(
        source=SOURCE,
        taken_at=clock.utc_now(),
        ok_count=0,
        blocked_count=0,
        failed_count=0,
        retried_count=0,
        consecutive_failures=0,
        last_success_at=None,
        breaker_state="closed",
        cooldown_ends_at=None,
    )


def test_the_four_counters_count_separately() -> None:
    health, _, _ = make()
    for _ in range(3):
        health.record_ok()
    for _ in range(2):
        health.record_blocked()
    health.record_failed()
    for _ in range(4):
        health.record_retry()
    snap = health.snapshot()
    assert (snap.ok_count, snap.blocked_count, snap.failed_count, snap.retried_count) == (
        3,
        2,
        1,
        4,
    )


def test_consecutive_failures_count_blocks_and_failures_and_a_success_resets_them() -> None:
    health, _, _ = make()
    health.record_failed()
    health.record_blocked()
    health.record_failed()
    assert health.snapshot().consecutive_failures == 3
    health.record_retry()  # a retry says nothing about the outcome
    assert health.snapshot().consecutive_failures == 3
    health.record_ok()
    assert health.snapshot().consecutive_failures == 0
    health.record_blocked()
    assert health.snapshot().consecutive_failures == 1


def test_last_success_is_the_utc_time_of_the_latest_success_only() -> None:
    health, _, clock = make()
    clock.now += 10
    health.record_ok()
    first = health.snapshot().last_success_at
    assert first == START + timedelta(seconds=10)
    clock.now += 20
    health.record_failed()
    health.record_blocked()
    assert health.snapshot().last_success_at == first
    health.record_ok()
    assert health.snapshot().last_success_at == START + timedelta(seconds=30)


def test_every_timestamp_is_timezone_aware_utc() -> None:
    health, breaker, _ = make()
    health.record_ok()
    breaker.record_block(breaker.check())
    breaker.record_block(breaker.check())
    snap = health.snapshot()
    for name in ("taken_at", "last_success_at", "cooldown_ends_at"):
        value = getattr(snap, name)
        assert value is not None
        assert value.utcoffset() == timedelta(0)


def test_the_snapshot_shows_the_breaker_state_and_the_cooldown_end() -> None:
    health, breaker, clock = make()
    breaker.record_block(breaker.check())
    breaker.record_block(breaker.check())
    snap = health.snapshot()
    assert snap.breaker_state == "open"
    assert snap.cooldown_ends_at == START + timedelta(seconds=60)
    clock.now += 60
    assert health.snapshot().breaker_state == "half_open"
    breaker.record_success(breaker.check())
    after = health.snapshot()
    assert after.breaker_state == "closed"
    assert after.cooldown_ends_at is None


def test_without_a_breaker_the_state_reads_closed() -> None:
    health, _, _ = make(with_breaker=False)
    snap = health.snapshot()
    assert snap.breaker_state == "closed"
    assert snap.cooldown_ends_at is None


def test_a_snapshot_is_a_frozen_copy_of_plain_values() -> None:
    health, _, _ = make()
    health.record_ok()
    snap = health.snapshot()
    health.record_ok()
    assert snap.ok_count == 1  # later events do not change an earlier snapshot
    assert health.snapshot().ok_count == 2
    with pytest.raises(FrozenInstanceError):
        snap.ok_count = 5  # type: ignore[misc]
    plain = (int, str, datetime, type(None), Source)
    for field in fields(snap):
        assert isinstance(getattr(snap, field.name), plain), field.name


def test_two_sources_do_not_share_counters() -> None:
    clock = FakeClock()
    one = SourceHealth(Source.FLASHSCORE, utc_now=clock.utc_now)
    two = SourceHealth(Source.SCORES365, utc_now=clock.utc_now)
    one.record_blocked()
    assert one.snapshot().blocked_count == 1
    assert two.snapshot().blocked_count == 0
    assert two.snapshot().source is Source.SCORES365
