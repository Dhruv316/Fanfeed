"""Circuit breaker (cool-down) for ONE source (A06a-2 part 1): standalone, in memory.

When a source blocks us again and again we slow down and stop for a while (D12). Nothing here
touches the network and nothing here is wired to a fetcher yet (that is part 2).

States (`BreakerState`):
- "closed": requests go through. Blocks are counted in a row; a success resets the count.
- "open": the source is cooling down. `check()` fails at once with `SourceCoolDownError` that says
  when the source will be tried again.
- "half_open": the cool-down is over. ONE test request (the probe) may go; while it runs every
  other caller fails fast. A success closes the breaker, a blocked probe opens it again with a
  cool-down twice as long (never longer than the maximum).

How a caller uses it: `permit = breaker.check()` before a request (raises while cooling down),
then exactly one of `record_success(permit)`, `record_block(permit)`, `record_failure(permit)` or
`abandon(permit)` (the request was cancelled). Only blocks count towards opening: HTTP 403, 429
and the suspected blocks of `block_detection`. Timeouts, 5xx and format changes are failures and
do NOT count, and they do not reset the count either (only a success does).

Decisions (docs/BUILD_LOG.md, build 15):
- A probe that ends in a NON-block failure, or is abandoned, gives the probe place back and the
  breaker stays half-open: the next caller may probe at once, the cool-down is not doubled and
  not restarted. It cannot get stuck. A probe whose result is never reported is given up after
  `probe_lease_seconds` (default 120), so a bug in the caller cannot block the source forever.
- A result from a request that was admitted BEFORE the state changed (its permit is out of date)
  is ignored, so a late straggler cannot close the breaker or extend a cool-down.
- Time: durations use the injected monotonic `Clock`; the UTC "try again at" value is the UTC
  clock now plus the monotonic time left, so a jump of the wall clock cannot shorten a cool-down.
- State is in memory only: a restart resets it. Keeping it in the source_health table comes later.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import structlog

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceCoolDownError
from fanfeed.sources.fetch.clock import Clock, SystemClock

_log = structlog.get_logger("fanfeed.sources.fetch")

BreakerState = Literal["closed", "open", "half_open"]

# PROPOSED defaults (docs/BUILD_LOG.md, build 15). The settings in `config/settings.py` repeat
# the same numbers; a test keeps the two in step.
DEFAULT_BLOCKS_TO_OPEN = 3
DEFAULT_FIRST_COOLDOWN_SECONDS = 300.0
DEFAULT_MAX_COOLDOWN_SECONDS = 3600.0
DEFAULT_PROBE_LEASE_SECONDS = 120.0


@dataclass(frozen=True)
class CoolDownPolicy:
    """Cool-down rules for one source."""

    blocks_to_open: int = DEFAULT_BLOCKS_TO_OPEN
    first_cooldown_seconds: float = DEFAULT_FIRST_COOLDOWN_SECONDS
    max_cooldown_seconds: float = DEFAULT_MAX_COOLDOWN_SECONDS

    def __post_init__(self) -> None:
        if self.blocks_to_open < 1:
            raise ValueError("blocks_to_open must be at least 1")
        for name in ("first_cooldown_seconds", "max_cooldown_seconds"):
            value = getattr(self, name)
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be a number above 0")
        if self.max_cooldown_seconds < self.first_cooldown_seconds:
            raise ValueError("max_cooldown_seconds must not be smaller than first_cooldown_seconds")


@dataclass(frozen=True)
class Permit:
    """What `check()` hands out. Give it back to the matching `record_*` call."""

    generation: int
    is_probe: bool
    probe_serial: int | None = None


@dataclass(frozen=True)
class BreakerStatus:
    """A plain copy of the breaker's state. `cooldown_ends_at` is UTC, set while open."""

    state: BreakerState
    consecutive_blocks: int
    cooldown_ends_at: datetime | None
    current_cooldown_seconds: float


def _utc_now() -> datetime:
    return datetime.now(UTC)


class CircuitBreaker:
    """The breaker of one source. Synchronous and free of awaits, so one event loop cannot
    interleave two calls in the middle of a decision."""

    def __init__(
        self,
        source: Source,
        policy: CoolDownPolicy,
        *,
        clock: Clock | None = None,
        utc_now: Callable[[], datetime] = _utc_now,
        probe_lease_seconds: float = DEFAULT_PROBE_LEASE_SECONDS,
    ) -> None:
        if not math.isfinite(probe_lease_seconds) or probe_lease_seconds <= 0:
            raise ValueError("probe_lease_seconds must be a number above 0")
        self._source = source
        self._policy = policy
        self._clock: Clock = clock if clock is not None else SystemClock()
        self._utc_now = utc_now
        self._lease = probe_lease_seconds
        self._generation = 0
        self._consecutive_blocks = 0
        self._open_until: float | None = None  # monotonic; not None means open or half-open
        self._cooldown = policy.first_cooldown_seconds
        self._probe_serial: int | None = None  # the probe now in flight, if any
        self._probe_lease_until = 0.0
        self._serial_counter = 0

    # ---- reading ---------------------------------------------------------------------------

    def status(self) -> BreakerStatus:
        now = self._clock.monotonic()
        return BreakerStatus(
            state=self._state(now),
            consecutive_blocks=self._consecutive_blocks,
            cooldown_ends_at=self._utc_at(self._open_until, now),
            current_cooldown_seconds=self._cooldown,
        )

    # ---- asking ----------------------------------------------------------------------------

    def check(self) -> Permit:
        """Let a request through (a `Permit`) or raise `SourceCoolDownError` without any network."""
        now = self._clock.monotonic()
        if self._open_until is None:
            return Permit(self._generation, is_probe=False)
        if now < self._open_until:
            raise self._cooling_down(now)
        self._expire_lost_probe(now)
        if self._probe_serial is not None:
            raise SourceCoolDownError(
                self._source,
                "the source is being tested after a cool-down; try again when the test "
                "request has finished",
                retry_at=self._utc_now(),
                retry_after_seconds=0.0,
                probe_in_flight=True,
            )
        self._serial_counter += 1
        self._probe_serial = self._serial_counter
        self._probe_lease_until = now + self._lease
        _log.info("breaker_probe_started", source=self._source.value)
        return Permit(self._generation, is_probe=True, probe_serial=self._probe_serial)

    # ---- reporting -------------------------------------------------------------------------

    def record_success(self, permit: Permit) -> None:
        """The request worked. Resets the block count; a good probe closes the breaker."""
        if not self._valid(permit):
            return
        self._consecutive_blocks = 0
        if permit.is_probe:
            self._close()

    def record_block(self, permit: Permit) -> None:
        """The request was blocked (403, 429 or a suspected block)."""
        if not self._valid(permit):
            return
        now = self._clock.monotonic()
        if permit.is_probe:
            self._cooldown = min(self._cooldown * 2.0, self._policy.max_cooldown_seconds)
            self._open(now, reason="probe_blocked")
            return
        self._consecutive_blocks += 1
        if self._consecutive_blocks >= self._policy.blocks_to_open:
            self._open(now, reason="blocks_in_a_row")

    def record_failure(self, permit: Permit) -> None:
        """An ordinary failure (timeout, 5xx, format change). It never counts as a block."""
        if self._valid(permit) and permit.is_probe:
            self._probe_serial = None

    def abandon(self, permit: Permit) -> None:
        """The request was cancelled before it had an outcome. Frees a probe place."""
        if self._valid(permit) and permit.is_probe:
            self._probe_serial = None

    # ---- inside ----------------------------------------------------------------------------

    def _state(self, now: float) -> BreakerState:
        if self._open_until is None:
            return "closed"
        return "open" if now < self._open_until else "half_open"

    def _valid(self, permit: Permit) -> bool:
        if permit.generation != self._generation:
            return False
        if permit.is_probe:
            return permit.probe_serial is not None and permit.probe_serial == self._probe_serial
        return True

    def _expire_lost_probe(self, now: float) -> None:
        if self._probe_serial is not None and now >= self._probe_lease_until:
            _log.warning("breaker_probe_lost", source=self._source.value)
            self._probe_serial = None

    def _open(self, now: float, *, reason: str) -> None:
        self._generation += 1
        self._open_until = now + self._cooldown
        self._probe_serial = None
        self._consecutive_blocks = 0
        _log.warning(
            "breaker_opened",
            source=self._source.value,
            reason=reason,
            cooldown_seconds=self._cooldown,
        )

    def _close(self) -> None:
        self._generation += 1
        self._open_until = None
        self._probe_serial = None
        self._cooldown = self._policy.first_cooldown_seconds
        _log.info("breaker_closed", source=self._source.value)

    def _utc_at(self, monotonic_at: float | None, now: float) -> datetime | None:
        if monotonic_at is None:
            return None
        return self._utc_now() + timedelta(seconds=monotonic_at - now)

    def _cooling_down(self, now: float) -> SourceCoolDownError:
        assert self._open_until is not None
        left = self._open_until - now
        retry_at = self._utc_now() + timedelta(seconds=left)
        return SourceCoolDownError(
            self._source,
            "the source is cooling down after repeated blocks; "
            f"not asked again until {retry_at.isoformat()}",
            retry_at=retry_at,
            retry_after_seconds=left,
        )
