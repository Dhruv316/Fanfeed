"""FastAPI application factory."""

import time
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager

from fastapi import FastAPI

from fanfeed.api.health import build_health_router
from fanfeed.config.settings import Settings
from fanfeed.monitoring import DatabaseHealthChecker, ProcessStats, read_process_stats
from fanfeed.monitoring.scheduler_report import SchedulerReport


def create_app(
    settings: Settings,
    *,
    clock: Callable[[], float] = time.monotonic,
    stats_reader: Callable[[], ProcessStats] = read_process_stats,
    database_probe: Callable[[], Awaitable[None]] | None = None,
    lifespan: Callable[[FastAPI], AbstractAsyncContextManager[None]] | None = None,
    scheduler_reader: Callable[[], SchedulerReport] | None = None,
) -> FastAPI:
    """Build the app. `clock` and `stats_reader` are injectable so tests are deterministic.

    `database_probe` is the trivial database query behind `/health` (None: no database, the
    status is "not_configured"). `lifespan` opens and closes whatever the probe needs. Both come
    from the caller (`fanfeed.service`), so this package never imports the database layer.

    The automatic docs pages are switched off: A03 serves `/health` and nothing else.
    """
    app = FastAPI(
        title="FanFeed", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )
    app.include_router(
        build_health_router(
            environment=settings.environment,
            started_at=clock(),
            clock=clock,
            stats_reader=stats_reader,
            database_checker=DatabaseHealthChecker(database_probe),
            scheduler_reader=scheduler_reader,
        )
    )
    return app
