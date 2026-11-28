"""FastAPI application factory."""

import time
from collections.abc import Callable

from fastapi import FastAPI

from fanfeed.api.health import build_health_router
from fanfeed.config.settings import Settings
from fanfeed.monitoring import ProcessStats, read_process_stats


def create_app(
    settings: Settings,
    *,
    clock: Callable[[], float] = time.monotonic,
    stats_reader: Callable[[], ProcessStats] = read_process_stats,
) -> FastAPI:
    """Build the app. `clock` and `stats_reader` are injectable so tests are deterministic.

    The automatic docs pages are switched off: A03 serves `/health` and nothing else.
    """
    app = FastAPI(title="FanFeed", docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(
        build_health_router(
            environment=settings.environment,
            started_at=clock(),
            clock=clock,
            stats_reader=stats_reader,
        )
    )
    return app
