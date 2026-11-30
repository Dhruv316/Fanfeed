"""Circuit breaker (A06a-2 part 1). A fake clock, no network, nothing sleeps. All made up."""

import pickle
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceBlockedError, SourceCoolDownError
from fanfeed.sources.fetch import circuit_breaker as breaker_module
from fanfeed.sources.fetch.circuit_breaker import CircuitBreaker, CoolDownPolicy, Permit
from fanfeed.sources.fetch.retry import retry_reason

SOURCE = Source.RUBISCORE
START = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0  # monotonic: only differences mean anything
        self.wall_jump = 0.0

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:  # never used: the breaker does not wait
        raise AssertionError("the breaker must never sleep")

    def utc_now(self) -> datetime:
        return START + timedelta(seconds=self.now - 1000.0 + self.wall_jump)

    def advance(self, seconds: float) -> None:
        self.now += seconds


class RecordingLog:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def warning(self, event: str, **fields: Any) -> None:
        self.events.append((event, fields))

    def info(self, event: str, **fields: Any) -> None:
        self.events.append((event, fields))

    def names(self) -> list[str]:
        return [name for name, _ in self.events]


def make(
    blocks: int = 3, first: float = 60.0, maximum: float = 300.0, lease: float = 120.0
) -> tuple[CircuitBreaker, FakeClock]:
    clock = FakeClock()
    breaker = CircuitBreaker(
        SOURCE,
        CoolDownPolicy(blocks, first, maximum),
        clock=clock,
        utc_now=clock.utc_now,
        probe_lease_seconds=lease,
    )
    return breaker, clock


def block(breaker: CircuitBreaker, times: int = 1) -> None:
    for _ in range(times):
        breaker.record_block(breaker.check())


def open_it(breaker: CircuitBreaker, blocks: int = 3) -> None:
    block(breaker, blocks)
    assert breaker.status().state == "open"


def refused(breaker: CircuitBreaker) -> SourceCoolDownError:
    with pytest.raises(SourceCoolDownError) as caught:
        breaker.check()
    return caught.value


# ---- the policy -------------------------------------------------------------------------------


def test_the_policy_defaults_are_the_proposals() -> None:
    policy = CoolDownPolicy()
    assert (policy.blocks_to_open, policy.first_cooldown_seconds, policy.max_cooldown_seconds) == (
        3,
        300.0,
        3600.0,
    )


@pytest.mark.parametrize(
    "bad",
    [
        {"blocks_to_open": 0},
        {"first_cooldown_seconds": 0.0},
        {"first_cooldown_seconds": -1.0},
        {"first_cooldown_seconds": float("nan")},
        {"max_cooldown_seconds": float("inf")},
        {"max_cooldown_seconds": 0.0},
        {"first_cooldown_seconds": 100.0, "max_cooldown_seconds": 99.0},
    ],
)
def test_the_policy_refuses_bad_numbers(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        CoolDownPolicy(**bad)


def test_a_max_equal_to_the_first_is_allowed() -> None:
    assert CoolDownPolicy(1, 5.0, 5.0).max_cooldown_seconds == 5.0


def test_a_bad_probe_lease_is_refused() -> None:
    with pytest.raises(ValueError):
        CircuitBreaker(SOURCE, CoolDownPolicy(), probe_lease_seconds=0)


# ---- closed -----------------------------------------------------------------------------------


def test_a_new_breaker_is_closed_and_lets_requests_through() -> None:
    breaker, _ = make()
    status = breaker.status()
    assert status.state == "closed"
    assert status.consecutive_blocks == 0
    assert status.cooldown_ends_at is None
    assert breaker.check().is_probe is False


def test_fewer_blocks_than_the_limit_do_not_open_it() -> None:
    breaker, _ = make(blocks=3)
    block(breaker, 2)
    assert breaker.status().state == "closed"
    assert breaker.status().consecutive_blocks == 2
    breaker.check()  # still allowed


def test_the_breaker_opens_after_exactly_n_blocks_in_a_row() -> None:
    breaker, _ = make(blocks=3)
    block(breaker, 3)
    assert breaker.status().state == "open"


def test_one_block_opens_it_when_the_limit_is_one() -> None:
    breaker, _ = make(blocks=1)
    block(breaker)
    assert breaker.status().state == "open"


def test_a_success_resets_the_block_count() -> None:
    breaker, _ = make(blocks=3)
    block(breaker, 2)
    breaker.record_success(breaker.check())
    assert breaker.status().consecutive_blocks == 0
    block(breaker, 2)
    assert breaker.status().state == "closed"  # 2 + 2 is not 3 in a row
    block(breaker)
    assert breaker.status().state == "open"


def test_ordinary_failures_neither_count_nor_open_nor_reset() -> None:
    breaker, _ = make(blocks=3)
    for _ in range(10):
        breaker.record_failure(breaker.check())
    assert breaker.status().state == "closed"
    assert breaker.status().consecutive_blocks == 0
    block(breaker, 2)
    breaker.record_failure(breaker.check())  # a timeout between blocks changes nothing
    assert breaker.status().consecutive_blocks == 2
    block(breaker)
    assert breaker.status().state == "open"


def test_several_requests_in_flight_can_open_it_together() -> None:
    breaker, _ = make(blocks=2)
    first, second = breaker.check(), breaker.check()
    breaker.record_block(first)
    breaker.record_block(second)
    assert breaker.status().state == "open"


# ---- open: failing fast -----------------------------------------------------------------------


def test_while_cooling_down_check_fails_at_once_with_the_try_again_time() -> None:
    breaker, clock = make(first=60.0)
    open_it(breaker)
    error = refused(breaker)
    assert isinstance(error, SourceBlockedError)
    assert error.source is SOURCE
    assert error.retry_at == START + timedelta(seconds=60)
    assert error.retry_after_seconds == 60.0
    assert error.probe_in_flight is False
    assert error.status is None
    assert error.retry_at.isoformat() in str(error)
    clock.advance(25)
    again = refused(breaker)
    assert again.retry_at == START + timedelta(seconds=60)  # the same moment, not 25 s later
    assert again.retry_after_seconds == 35.0


def test_the_cooldown_error_is_never_retried_by_the_retry_layer() -> None:
    breaker, _ = make()
    open_it(breaker)
    assert retry_reason(refused(breaker)) is None


def test_the_open_status_shows_the_end_of_the_cooldown() -> None:
    breaker, clock = make(first=60.0)
    open_it(breaker)
    clock.advance(10)
    status = breaker.status()
    assert status.state == "open"
    assert status.cooldown_ends_at == START + timedelta(seconds=60)
    assert status.current_cooldown_seconds == 60.0


def test_a_jump_of_the_wall_clock_does_not_shorten_the_cooldown() -> None:
    breaker, clock = make(first=60.0)
    open_it(breaker)
    clock.wall_jump = 3600.0  # someone set the system time forward
    assert breaker.status().state == "open"  # decided by the monotonic clock
    assert refused(breaker).retry_after_seconds == 60.0


def test_blocks_reported_while_open_by_older_requests_change_nothing() -> None:
    breaker, clock = make(blocks=2, first=60.0)
    old, other = breaker.check(), breaker.check()
    breaker.record_block(breaker.check())
    breaker.record_block(breaker.check())
    assert breaker.status().state == "open"
    breaker.record_block(old)  # a straggler from before the cool-down
    breaker.record_success(other)
    assert breaker.status().state == "open"  # a late success does not close it either
    clock.advance(60)
    assert breaker.status().current_cooldown_seconds == 60.0


# ---- probe ------------------------------------------------------------------------------------


def test_after_the_cooldown_exactly_one_probe_is_allowed() -> None:
    breaker, clock = make(first=60.0)
    open_it(breaker)
    clock.advance(59.9)
    refused(breaker)
    clock.advance(0.1)  # exactly at the end
    assert breaker.status().state == "half_open"
    probe = breaker.check()
    assert probe.is_probe is True


def test_a_second_caller_fails_fast_while_the_probe_is_in_flight() -> None:
    breaker, clock = make(first=60.0)
    open_it(breaker)
    clock.advance(60)
    breaker.check()
    for _ in range(3):
        error = refused(breaker)
        assert error.probe_in_flight is True
        assert error.retry_after_seconds == 0.0
        assert error.retry_at == clock.utc_now()
    assert breaker.status().state == "half_open"


def test_a_good_probe_closes_the_breaker_and_resets_everything() -> None:
    breaker, clock = make(first=60.0)
    open_it(breaker)
    clock.advance(60)
    breaker.record_success(breaker.check())
    status = breaker.status()
    assert status.state == "closed"
    assert status.consecutive_blocks == 0
    assert status.cooldown_ends_at is None
    assert breaker.check().is_probe is False
    assert breaker.check().is_probe is False  # open to everyone again


def test_a_blocked_probe_doubles_the_cooldown() -> None:
    breaker, clock = make(first=60.0, maximum=1000.0)
    open_it(breaker)
    clock.advance(60)
    breaker.record_block(breaker.check())
    assert breaker.status().state == "open"
    assert breaker.status().current_cooldown_seconds == 120.0
    error = refused(breaker)
    assert error.retry_after_seconds == 120.0
    assert error.retry_at == clock.utc_now() + timedelta(seconds=120)
    clock.advance(120)
    breaker.record_block(breaker.check())
    assert breaker.status().current_cooldown_seconds == 240.0


def test_the_cooldown_never_exceeds_the_maximum() -> None:
    breaker, clock = make(first=60.0, maximum=200.0)
    open_it(breaker)
    seen = []
    for _ in range(5):
        clock.advance(10_000)
        breaker.record_block(breaker.check())
        seen.append(breaker.status().current_cooldown_seconds)
    assert seen == [120.0, 200.0, 200.0, 200.0, 200.0]
    assert refused(breaker).retry_after_seconds == 200.0


def test_after_closing_the_next_cooldown_starts_from_the_first_length_again() -> None:
    breaker, clock = make(first=60.0, maximum=1000.0)
    open_it(breaker)
    clock.advance(60)
    breaker.record_block(breaker.check())  # now 120
    clock.advance(120)
    breaker.record_success(breaker.check())  # closed
    open_it(breaker)
    assert breaker.status().current_cooldown_seconds == 60.0


def test_after_a_blocked_probe_a_new_probe_needs_the_new_cooldown_and_is_single_again() -> None:
    breaker, clock = make(first=60.0)
    open_it(breaker)
    clock.advance(60)
    breaker.record_block(breaker.check())
    clock.advance(119)
    refused(breaker)
    clock.advance(1)
    assert breaker.check().is_probe is True
    assert refused(breaker).probe_in_flight is True


# ---- a probe that ends without a block: never stuck -------------------------------------------


def test_a_probe_that_fails_without_a_block_gives_the_place_back() -> None:
    breaker, clock = make(first=60.0)
    open_it(breaker)
    clock.advance(60)
    breaker.record_failure(breaker.check())  # a timeout, say
    status = breaker.status()
    assert status.state == "half_open"  # not stuck, not closed, not doubled
    assert status.current_cooldown_seconds == 60.0
    assert breaker.check().is_probe is True  # the next caller may probe at once


def test_an_abandoned_probe_gives_the_place_back() -> None:
    breaker, clock = make(first=60.0)
    open_it(breaker)
    clock.advance(60)
    breaker.abandon(breaker.check())
    assert breaker.check().is_probe is True


def test_a_probe_whose_result_is_never_reported_is_given_up_after_the_lease() -> None:
    breaker, clock = make(first=60.0, lease=120.0)
    open_it(breaker)
    clock.advance(60)
    lost = breaker.check()
    clock.advance(119)
    assert refused(breaker).probe_in_flight is True
    clock.advance(1)
    fresh = breaker.check()  # the lease ran out: a new probe may go
    assert fresh.is_probe is True
    breaker.record_success(lost)  # the lost one finally reports: ignored
    assert breaker.status().state == "half_open"
    breaker.record_success(fresh)
    assert breaker.status().state == "closed"


def test_reports_with_an_old_permit_after_the_breaker_closed_are_ignored() -> None:
    breaker, clock = make(blocks=2, first=60.0)
    straggler = breaker.check()
    block(breaker, 2)
    clock.advance(60)
    breaker.record_success(breaker.check())  # closed again
    breaker.record_block(straggler)  # from before: must not count
    assert breaker.status().consecutive_blocks == 0
    assert breaker.status().state == "closed"


def test_a_forged_probe_permit_is_ignored() -> None:
    breaker, clock = make(first=60.0)
    open_it(breaker)
    clock.advance(60)
    real = breaker.check()
    breaker.record_success(Permit(real.generation, is_probe=True, probe_serial=999))
    assert breaker.status().state == "half_open"
    breaker.record_success(Permit(real.generation, is_probe=True, probe_serial=None))
    assert breaker.status().state == "half_open"


# ---- two sources do not share state, the error is a plain value -------------------------------


def test_each_breaker_has_its_own_state() -> None:
    first, _ = make(blocks=1)
    clock = FakeClock()
    other = CircuitBreaker(
        Source.FLASHSCORE, CoolDownPolicy(1, 60, 300), clock=clock, utc_now=clock.utc_now
    )
    block(first)
    assert first.status().state == "open"
    assert other.status().state == "closed"


def test_the_cooldown_error_survives_pickle_and_copy() -> None:
    breaker, _ = make()
    open_it(breaker)
    error = refused(breaker)
    copy = pickle.loads(pickle.dumps(error))
    assert isinstance(copy, SourceCoolDownError)
    assert (copy.source, copy.message, copy.retry_at) == (
        error.source,
        error.message,
        error.retry_at,
    )
    assert copy.retry_after_seconds == error.retry_after_seconds
    assert copy.probe_in_flight is False


def test_the_cooldown_error_needs_a_timezone_and_a_message() -> None:
    with pytest.raises(ValueError):
        SourceCoolDownError(SOURCE, "x", datetime(2026, 1, 1), 1.0)
    with pytest.raises(ValueError):
        SourceCoolDownError(SOURCE, " ", START, 1.0)
    with pytest.raises(ValueError):
        SourceCoolDownError(SOURCE, "x", START, -1.0)


# ---- logging ----------------------------------------------------------------------------------


def test_state_changes_are_logged_without_any_url_or_body(monkeypatch: pytest.MonkeyPatch) -> None:
    log = RecordingLog()
    monkeypatch.setattr(breaker_module, "_log", log)
    breaker, clock = make(first=60.0)
    open_it(breaker)
    clock.advance(60)
    breaker.record_block(breaker.check())
    clock.advance(120)
    breaker.record_success(breaker.check())
    assert log.names() == [
        "breaker_opened",
        "breaker_probe_started",
        "breaker_opened",
        "breaker_probe_started",
        "breaker_closed",
    ]
    for _, fields in log.events:
        assert set(fields) <= {"source", "reason", "cooldown_seconds"}
        assert fields["source"] == "rubiscore"
