"""Connection pool management for Supabase Postgres (psycopg 3 async plus `psycopg_pool`).

Rules this module follows:
- Building a `Database` connects to nothing. `open()` returns at once; the pool connects in
  the background and keeps retrying, so a database that is down at start never stops the
  service from starting (it logs a warning and `/health` says "unavailable").
- Server-side prepared statements are OFF (`prepare_threshold=None`). They do not work through
  a transaction-mode pooler and cost little here, so one setting is safe in every mode.
- Every wait is bounded: connecting, getting a pooled connection, running a call, closing.
- Nothing here ever prints or logs the connection URL.
"""

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import structlog
from fastapi import FastAPI
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool, PoolClosed

from fanfeed.config.settings import Settings
from fanfeed.db.errors import translating_errors
from fanfeed.domain.errors import DatabaseError
from fanfeed.shared.redact import secret_parts

# Longest a single database call (waiting for a pooled connection plus running) may take.
OPERATION_TIMEOUT_SECONDS = 10.0
# Longest the health probe may take. /health must never hang.
PROBE_TIMEOUT_SECONDS = 3.0
# Longest the pool gets to close its connections on shutdown.
CLOSE_TIMEOUT_SECONDS = 5.0
# How long the background watcher waits between "still not connected" warnings.
WATCH_INTERVAL_SECONDS = 30.0

_log = structlog.get_logger("fanfeed.db")


def build_connection_kwargs(connect_timeout_seconds: int) -> dict[str, Any]:
    """Keyword arguments for every new connection. Kept separate so a test can read them."""
    return {"connect_timeout": connect_timeout_seconds, "prepare_threshold": None}


class Database:
    """Owns the pool. One instance per process, created at start and closed at shutdown."""

    def __init__(self, settings: Settings) -> None:
        if settings.database_url is None:
            raise ValueError("Database needs settings.database_url")
        url = settings.database_url.get_secret_value()
        self._secrets = secret_parts(url)
        self._connect_timeout = settings.db_connect_timeout_seconds
        # open=False: nothing connects until `open()`. min_size=1 keeps one connection warm
        # without holding more of the pooler's limited client connections than needed.
        self._pool: AsyncConnectionPool[AsyncConnection[Any]] = AsyncConnectionPool(
            url,
            min_size=1,
            max_size=settings.db_pool_size,
            open=False,
            timeout=float(settings.db_connect_timeout_seconds),
            kwargs=build_connection_kwargs(settings.db_connect_timeout_seconds),
            check=AsyncConnectionPool.check_connection,
            name="fanfeed",
        )
        self._watcher: asyncio.Task[None] | None = None
        self._opened = False

    async def open(self) -> None:
        """Start connecting in the background and return immediately."""
        if self._opened:
            return
        await self._pool.open(wait=False)
        self._opened = True
        self._watcher = asyncio.create_task(self._watch_until_ready(), name="db-ready-watcher")

    async def close(self) -> None:
        """Stop the watcher and close the pool, waiting a bounded time."""
        if self._watcher is not None:
            self._watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._watcher
            self._watcher = None
        if self._opened:
            self._opened = False
            with contextlib.suppress(DatabaseError), translating_errors(self._secrets):
                await self._pool.close(timeout=CLOSE_TIMEOUT_SECONDS)

    @asynccontextmanager
    async def lifespan(self, app: FastAPI) -> AsyncIterator[None]:
        """FastAPI lifespan: open the pool at startup, close it at shutdown."""
        await self.open()
        try:
            yield
        finally:
            await self.close()

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[AsyncConnection[Any]]:
        """A pooled connection inside one transaction, with a time limit on the whole block.

        The transaction commits when the block ends normally and rolls back on any error.
        Errors leave as typed `DatabaseError`s.
        """
        with translating_errors(self._secrets):
            async with (
                asyncio.timeout(OPERATION_TIMEOUT_SECONDS),
                self._pool.connection(timeout=float(self._connect_timeout)) as conn,
            ):
                yield conn

    async def probe(self) -> None:
        """The trivial query behind `/health`. Raises a typed error when it fails."""
        with translating_errors(self._secrets):
            async with (
                asyncio.timeout(PROBE_TIMEOUT_SECONDS),
                self._pool.connection(timeout=PROBE_TIMEOUT_SECONDS) as conn,
            ):
                await conn.execute("SELECT 1")

    async def _watch_until_ready(self) -> None:
        """Log a warning while the pool cannot connect, and one line when it finally does.

        The pool itself retries with backoff in the background; this only reports.
        """
        started = time.monotonic()
        warned = False
        while True:
            try:
                await self._pool.wait(timeout=WATCH_INTERVAL_SECONDS)
            except PoolClosed:
                return
            except Exception:
                warned = True
                _log.warning(
                    "database_unavailable",
                    detail="cannot connect yet, the pool keeps retrying",
                    seconds_waiting=round(time.monotonic() - started),
                )
                continue
            _log.info(
                "database_connected",
                after_failures=warned,
                seconds=round(time.monotonic() - started, 1),
            )
            return
