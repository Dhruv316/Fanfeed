"""Retry with exponential backoff and jitter (A06a-1): `RetryingFetcher`.

It wraps any `Fetcher`. What it retries, and what it never does:

- Retried, with backoff: `SourceTimeoutError` and `SourceUnavailableError` with `retryable=True`
  (connect, DNS, TLS and 5xx failures).
- 429: a `SourceBlockedError` with status 429 AND a usable `retry_after_seconds` is retried after
  exactly that wait, but only when the wait fits inside the deadline. A 429 without Retry-After,
  or with a wait that does not fit, goes up at once. The client never asks sooner than the source
  said, and never waits past the deadline to do it.
- Never retried: 403 and every other blocked error (part 2 sends them to the cool-down), a
  non-retryable `SourceUnavailableError`, `SourceHttpStatusError`, `SourceFormatError`,
  `SourceDeadlineError`, and anything that is not a `SourceError` (a bug must not be hidden).
- No retry beyond the deadline. `RetryPolicy.deadline_seconds` covers the WHOLE fetch: waiting
  for the rate limiter, every attempt and every backoff wait. An attempt that is still running
  when the deadline arrives is cancelled and raises `SourceDeadlineError`. A backoff wait that
  would not leave time for another attempt is not started: the last error is raised instead.

Backoff: before retry number n (1 for the first retry) the ceiling is
min(cap, base * 2 ** (n - 1)), and the wait is "equal jitter": half the ceiling plus a random
share of the other half, so it is always between ceiling / 2 and the ceiling. The random source
is injected (a function returning a float from 0 up to, not including, 1).

Every retry is logged with the source, the attempt number and the wait. Logs never hold a URL,
headers or a body.
"""

import math
import random
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Literal, Protocol

import structlog

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceDeadlineError,
    SourceError,
    SourceTimeoutError,
    SourceUnavailableError,
)
from fanfeed.sources.fetch.clock import Clock, SystemClock, TimeLimitReached, run_within
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.fetch.protocol import Fetcher

_log = structlog.get_logger("fanfeed.sources.fetch")

RetryReason = Literal["timeout", "unavailable", "rate_limited"]


@dataclass(frozen=True)
class RetryPolicy:
    """Retry rules for one source. `max_attempts` counts the first try (1 means no retry)."""

    max_attempts: int
    backoff_base_seconds: float
    backoff_cap_seconds: float
    deadline_seconds: float

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        for name in ("backoff_base_seconds", "backoff_cap_seconds", "deadline_seconds"):
            value = getattr(self, name)
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be a number above 0")
        if self.backoff_cap_seconds < self.backoff_base_seconds:
            raise ValueError("backoff_cap_seconds must not be smaller than backoff_base_seconds")


class AttemptGate(Protocol):
    """Where every attempt waits its turn. `RateLimiter` has exactly this shape."""

    def slot(
        self, source: Source, *, deadline_at: float | None = None
    ) -> AbstractAsyncContextManager[None]: ...


def backoff_ceiling(policy: RetryPolicy, retry_number: int) -> float:
    """The longest wait before retry `retry_number` (1 = the first retry)."""
    if retry_number < 1:
        raise ValueError("retry_number starts at 1")
    exponent = min(retry_number - 1, 64)  # keeps the power small; the cap decides long before
    return min(policy.backoff_cap_seconds, policy.backoff_base_seconds * 2.0**exponent)


def backoff_delay(policy: RetryPolicy, retry_number: int, unit_random: float) -> float:
    """Wait before retry `retry_number`: between half the ceiling and the ceiling."""
    if not 0.0 <= unit_random <= 1.0:
        raise ValueError("unit_random must be between 0 and 1")
    ceiling = backoff_ceiling(policy, retry_number)
    return ceiling / 2.0 + unit_random * ceiling / 2.0


def retry_reason(error: SourceError) -> RetryReason | None:
    """Why this error may be retried, or None when it must never be."""
    if isinstance(error, SourceDeadlineError):
        return None
    if isinstance(error, SourceTimeoutError):
        return "timeout"
    if isinstance(error, SourceUnavailableError):
        return "unavailable" if error.retryable else None
    if (
        isinstance(error, SourceBlockedError)
        and error.status == 429
        and error.retry_after_seconds is not None
    ):
        return "rate_limited"
    return None


class RetryingFetcher:
    """A `Fetcher` that retries the inner fetcher by the rules in the module text."""

    def __init__(
        self,
        inner: Fetcher,
        policy: RetryPolicy,
        *,
        gate: AttemptGate | None = None,
        clock: Clock | None = None,
        random_source: Callable[[], float] = random.random,
        on_retry: Callable[[], None] | None = None,
    ) -> None:
        self._inner = inner
        self._policy = policy
        self._gate = gate
        self._clock: Clock = clock if clock is not None else SystemClock()
        self._random = random_source
        # Called once per retry that really starts (after its wait), so a caller can count
        # retries (A06a-2 part 2: the health snapshot). It gets no data: nothing to leak.
        self._on_retry = on_retry

    async def fetch(self, request: FetchRequest) -> RawResponse:
        deadline_at = self._clock.monotonic() + self._policy.deadline_seconds
        attempt = 0
        last_error: SourceError | None = None
        while True:
            attempt += 1
            try:
                return await self._attempt(request, deadline_at)
            except SourceDeadlineError as error:
                # The deadline ran out. If an earlier attempt failed, keep it as the cause.
                if last_error is not None:
                    raise error from last_error
                raise
            except SourceError as error:
                last_error = error
                wait = self._wait_before_retry(request.source, error, attempt, deadline_at)
                if wait is None:
                    raise
                await self._clock.sleep(wait)
                if self._on_retry is not None:
                    self._on_retry()

    async def aclose(self) -> None:
        await self._inner.aclose()

    async def _attempt(self, request: FetchRequest, deadline_at: float) -> RawResponse:
        if self._gate is None:
            return await self._run(request, deadline_at)
        async with self._gate.slot(request.source, deadline_at=deadline_at):
            return await self._run(request, deadline_at)

    async def _run(self, request: FetchRequest, deadline_at: float) -> RawResponse:
        remaining = deadline_at - self._clock.monotonic()
        if remaining <= 0:
            raise SourceDeadlineError(
                request.source, "the fetch deadline ran out before the attempt could start"
            )
        try:
            return await run_within(self._clock, remaining, self._inner.fetch(request))
        except TimeLimitReached:
            raise SourceDeadlineError(
                request.source, "the fetch deadline ran out during the attempt"
            ) from None

    def _wait_before_retry(
        self, source: Source, error: SourceError, attempt: int, deadline_at: float
    ) -> float | None:
        """Seconds to wait before the next attempt, or None to give up and raise `error`."""
        reason = retry_reason(error)
        if reason is None:
            return None
        if attempt >= self._policy.max_attempts:
            self._log_stopped(source, error, attempt, "attempts")
            return None
        if reason == "rate_limited":
            # retry_reason guarantees a blocked error with a Retry-After here.
            asked = error.retry_after_seconds if isinstance(error, SourceBlockedError) else None
            wait = asked if asked is not None else 0.0
        else:
            wait = backoff_delay(self._policy, attempt, self._random())
        remaining = deadline_at - self._clock.monotonic()
        # The wait must leave time for the next attempt, so it has to end before the deadline.
        if wait >= remaining:
            self._log_stopped(source, error, attempt, "deadline")
            return None
        _log.warning(
            "fetch_retry",
            source=source.value,
            attempt=attempt,
            next_attempt=attempt + 1,
            max_attempts=self._policy.max_attempts,
            wait_seconds=round(wait, 3),
            reason=reason,
            error=type(error).__name__,
            status=getattr(error, "status", None),
        )
        return wait

    @staticmethod
    def _log_stopped(source: Source, error: SourceError, attempt: int, why: str) -> None:
        _log.info(
            "fetch_retry_stopped",
            source=source.value,
            attempt=attempt,
            why=why,
            error=type(error).__name__,
        )
