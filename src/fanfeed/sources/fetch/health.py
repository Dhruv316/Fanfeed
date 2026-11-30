"""Per-source health, kept in memory (A06a-2 part 1).

`SourceHealth` counts what happened to the requests of ONE source and `snapshot()` returns a
frozen copy of plain values (`HealthSnapshot`), with every timestamp in UTC, for later steps (the
`source_health` table, alerts, the API). No database, no route, no network. A restart starts
the counters from zero.

What the counters mean (the caller, `ResilientFetcher` in part 2, decides which one to call):
- ok: a request that ended with a good answer.
- blocked: a request that ended as a block (403, 429 or a suspected block).
- failed: a request that ended in any other error (timeout, 5xx, format change ...).
- retried: one more attempt after a failed one. A retry is NOT an extra request in `ok`,
  `blocked` or `failed`: those count whole fetches by their final outcome.
- consecutive_failures: blocked plus failed fetches in a row; a success sets it to 0.
- A request refused by the cool-down was never sent, so it is not counted anywhere.
The breaker state and the cool-down end come from the breaker given to the constructor; without
one they read "closed" and None.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.circuit_breaker import BreakerState, CircuitBreaker


@dataclass(frozen=True)
class HealthSnapshot:
    """A frozen copy of one source's health. All timestamps are timezone-aware (UTC)."""

    source: Source
    taken_at: datetime
    ok_count: int
    blocked_count: int
    failed_count: int
    retried_count: int
    consecutive_failures: int
    last_success_at: datetime | None
    breaker_state: BreakerState
    cooldown_ends_at: datetime | None


def _utc_now() -> datetime:
    return datetime.now(UTC)


class SourceHealth:
    """The health counters of one source."""

    def __init__(
        self,
        source: Source,
        *,
        breaker: CircuitBreaker | None = None,
        utc_now: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._source = source
        self._breaker = breaker
        self._utc_now = utc_now
        self._ok = 0
        self._blocked = 0
        self._failed = 0
        self._retried = 0
        self._consecutive_failures = 0
        self._last_success_at: datetime | None = None

    def record_ok(self) -> None:
        self._ok += 1
        self._consecutive_failures = 0
        self._last_success_at = self._utc_now()

    def record_blocked(self) -> None:
        self._blocked += 1
        self._consecutive_failures += 1

    def record_failed(self) -> None:
        self._failed += 1
        self._consecutive_failures += 1

    def record_retry(self) -> None:
        self._retried += 1

    def snapshot(self) -> HealthSnapshot:
        state: BreakerState = "closed"
        cooldown_ends_at: datetime | None = None
        if self._breaker is not None:
            status = self._breaker.status()
            state = status.state
            cooldown_ends_at = status.cooldown_ends_at
        return HealthSnapshot(
            source=self._source,
            taken_at=self._utc_now(),
            ok_count=self._ok,
            blocked_count=self._blocked,
            failed_count=self._failed,
            retried_count=self._retried,
            consecutive_failures=self._consecutive_failures,
            last_success_at=self._last_success_at,
            breaker_state=state,
            cooldown_ends_at=cooldown_ends_at,
        )
