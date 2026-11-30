"""`ResilientFetcher` (A06a-2 part 2): the pieces of A06a put together for ONE source.

It wraps any `Fetcher` and is a `Fetcher` itself. For every `fetch` it does these things, in
this order, and the order is tested with a recording fake:

1. Breaker check (`CircuitBreaker.check`). While the source is cooling down this raises
   `SourceCoolDownError` at once. Nothing else runs: no rate limit wait, no network, no health
   count (a request that was never sent is not counted anywhere).
2. Rate limit. The shared `RateLimiter` is the gate of the retry layer, so EVERY attempt, a retry
   included, waits its turn.
3. Fetch with retries and the overall deadline (`RetryingFetcher`, A06a-1).
4. Block detection on the response with the request's `expect` (`check_response`, part 1).
5. Health updates (`SourceHealth`) and the matching breaker report.

What counts for the breaker (D12: when a source blocks us we slow down and stop for a while):
- A block: HTTP 403, 429 (after the retry layer is done with it) and a suspected block found by
  block detection (for example an HTML page where JSON was expected). `record_block`.
- A success resets the count of blocks in a row. `record_success`.
- Everything else (timeout, deadline, 5xx, 404, format change, a bug) is an ordinary failure:
  `record_failure`. It never opens the breaker. Only a probe is given its place back.
- A cancelled fetch calls `abandon`, so a cancelled probe cannot block the source.
- A 429 that was retried after Retry-After and then succeeded is a success, not a block.

Nothing here bypasses a block: no proxy, no user-agent change, no retry of a 403.

Logging: breaker transitions are logged here with the source, the cool-down length and the UTC
moment it ends, never a URL, header or body. The breaker also writes its own, shorter lines
(`breaker_*`); the lines of this module (`source_*`) add the times.

State is in memory only (breaker, health): a restart resets it. Persisting it comes with the
`source_health` table.
"""

import asyncio
import random
from collections.abc import Callable
from datetime import UTC, datetime

import structlog

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceBlockedError, SourceCoolDownError
from fanfeed.sources.fetch import block_detection
from fanfeed.sources.fetch.circuit_breaker import (
    DEFAULT_PROBE_LEASE_SECONDS,
    BreakerStatus,
    CircuitBreaker,
    Permit,
)
from fanfeed.sources.fetch.clock import Clock, SystemClock
from fanfeed.sources.fetch.health import HealthSnapshot, SourceHealth
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.fetch.policy import SourcePolicy
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.fetch.retry import AttemptGate, RetryingFetcher

_log = structlog.get_logger("fanfeed.sources.fetch")

# The probe place is kept at least this long beyond one whole fetch (deadline), so a slow but
# honest probe is never given up while it still runs.
PROBE_LEASE_MARGIN_SECONDS = 30.0


def _utc_now() -> datetime:
    return datetime.now(UTC)


class ResilientFetcher:
    """One source's `Fetcher` with breaker, rate limit, retry, block detection and health."""

    def __init__(
        self,
        source: Source,
        inner: Fetcher,
        policy: SourcePolicy,
        *,
        limiter: AttemptGate | None = None,
        clock: Clock | None = None,
        random_source: Callable[[], float] = random.random,
        utc_now: Callable[[], datetime] = _utc_now,
        breaker: CircuitBreaker | None = None,
        health: SourceHealth | None = None,
    ) -> None:
        """`breaker` and `health` are for tests; by default each is built from `policy` and the
        health reads its breaker state from THIS breaker."""
        used_clock: Clock = clock if clock is not None else SystemClock()
        self._source = source
        self._inner = inner
        self._breaker = (
            breaker
            if breaker is not None
            else CircuitBreaker(
                source,
                policy.cool_down,
                clock=used_clock,
                utc_now=utc_now,
                probe_lease_seconds=max(
                    DEFAULT_PROBE_LEASE_SECONDS,
                    policy.retry.deadline_seconds + PROBE_LEASE_MARGIN_SECONDS,
                ),
            )
        )
        self._health = (
            health
            if health is not None
            else SourceHealth(source, breaker=self._breaker, utc_now=utc_now)
        )
        self._retrying = RetryingFetcher(
            inner,
            policy.retry,
            gate=limiter,
            clock=used_clock,
            random_source=random_source,
            on_retry=self._health.record_retry,
        )

    @property
    def source(self) -> Source:
        return self._source

    def snapshot(self) -> HealthSnapshot:
        """A frozen copy of this source's health (counters, breaker state, cool-down end)."""
        return self._health.snapshot()

    async def fetch(self, request: FetchRequest) -> RawResponse:
        if request.source is not self._source:
            raise ValueError(
                f"this fetcher is for {self._source.value}, not {request.source.value}"
            )
        permit = self._breaker.check()  # 1. raises while cooling down; nothing else has run
        if permit.is_probe:
            _log.info("source_probe_started", source=self._source.value)
        try:
            response = await self._retrying.fetch(request)  # 2. rate limit, 3. fetch and retry
        except asyncio.CancelledError:
            self._breaker.abandon(permit)
            raise
        except SourceCoolDownError:
            # An inner fetcher that cools down itself never sent anything: no outcome here.
            self._breaker.abandon(permit)
            raise
        except SourceBlockedError:
            self._report_block(permit)
            raise
        except Exception:
            self._report_failure(permit)
            raise
        problem = block_detection.check_response(response, request.expect)  # 4. block detection
        if problem is not None:
            if isinstance(problem, SourceBlockedError):
                self._report_block(permit)
            else:
                self._report_failure(permit)
            raise problem
        self._report_success(permit)  # 5. health
        return response

    async def aclose(self) -> None:
        """Close the inner fetcher."""
        await self._inner.aclose()

    # ---- reporting: health first, then the breaker, then the log ----------------------------

    def _report_success(self, permit: Permit) -> None:
        self._health.record_ok()
        self._breaker.record_success(permit)
        if permit.is_probe and self._breaker.status().state == "closed":
            _log.info("source_cool_down_closed", source=self._source.value)

    def _report_block(self, permit: Permit) -> None:
        self._health.record_blocked()
        before = self._breaker.status()
        self._breaker.record_block(permit)
        after = self._breaker.status()
        if before.state != "open" and after.state == "open":
            if permit.is_probe:
                self._log_doubled(before, after)
            else:
                _log.warning(
                    "source_cool_down_opened",
                    source=self._source.value,
                    cooldown_seconds=after.current_cooldown_seconds,
                    cooldown_ends_at=_iso(after),
                )

    def _report_failure(self, permit: Permit) -> None:
        self._health.record_failed()
        self._breaker.record_failure(permit)

    def _log_doubled(self, before: BreakerStatus, after: BreakerStatus) -> None:
        _log.warning(
            "source_cool_down_doubled",
            source=self._source.value,
            previous_cooldown_seconds=before.current_cooldown_seconds,
            cooldown_seconds=after.current_cooldown_seconds,
            at_maximum=after.current_cooldown_seconds == before.current_cooldown_seconds,
            cooldown_ends_at=_iso(after),
        )


def _iso(status: BreakerStatus) -> str | None:
    return status.cooldown_ends_at.isoformat() if status.cooldown_ends_at else None
