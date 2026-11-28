"""Database status for `/health`: one trivial probe, a short time limit, a brief cache.

This module knows nothing about the database driver. It is given a `probe`: an async function
that runs the trivial query and raises when it fails. With no probe the status is
`not_configured`.

`/health` must never hang and never hammer the database, so:
- the probe has a hard time limit (default 3 s);
- the result is cached for a few seconds (default 10 s);
- concurrent requests share one probe (a lock), so a burst of pings means one query.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Literal

import structlog
from pydantic import BaseModel, ConfigDict

DatabaseState = Literal["ok", "unavailable", "not_configured"]

DEFAULT_TIMEOUT_SECONDS = 3.0
DEFAULT_CACHE_SECONDS = 10.0

_log = structlog.get_logger("fanfeed.health")


class DatabaseHealth(BaseModel):
    """The `database` object in the `/health` body."""

    model_config = ConfigDict(frozen=True)

    status: DatabaseState
    latency_ms: float | None


NOT_CONFIGURED = DatabaseHealth(status="not_configured", latency_ms=None)


class DatabaseHealthChecker:
    """Runs the probe at most once per cache period and turns the outcome into a status."""

    def __init__(
        self,
        probe: Callable[[], Awaitable[None]] | None,
        *,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        cache_seconds: float = DEFAULT_CACHE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._probe = probe
        self._timeout = timeout_seconds
        self._cache_seconds = cache_seconds
        self._clock = clock
        self._lock = asyncio.Lock()
        self._cached: DatabaseHealth | None = None
        self._cached_at = 0.0
        self._last_state: DatabaseState | None = None

    async def check(self) -> DatabaseHealth:
        """Current database status. Never raises."""
        if self._probe is None:
            return NOT_CONFIGURED
        async with self._lock:
            now = self._clock()
            if self._cached is not None and now - self._cached_at < self._cache_seconds:
                return self._cached
            result = await self._run_probe(self._probe)
            self._cached = result
            self._cached_at = self._clock()
            self._log_change(result)
            return result

    async def _run_probe(self, probe: Callable[[], Awaitable[None]]) -> DatabaseHealth:
        started = time.perf_counter()
        try:
            async with asyncio.timeout(self._timeout):
                await probe()
        except Exception:  # any failure means "unavailable"; the body must still be sent
            return DatabaseHealth(status="unavailable", latency_ms=None)
        return DatabaseHealth(
            status="ok", latency_ms=round((time.perf_counter() - started) * 1000, 1)
        )

    def _log_change(self, result: DatabaseHealth) -> None:
        # Log only when the state changes, so a long outage is one line, not one per ping.
        if result.status != self._last_state:
            self._last_state = result.status
            level = _log.info if result.status == "ok" else _log.warning
            level("database_health_changed", database_status=result.status)
