"""The `/health` route. Thin on purpose: the readings come from `fanfeed.monitoring`.

It does not touch the database itself: the status comes from an injected
`DatabaseHealthChecker` (see `fanfeed.monitoring.database_health`).

DECISION (A04): `/health` answers 200 for as long as the process is up, even when the database is
unavailable. The platform health check and the keep-alive pinger depend on it, and a database
outage must not make the host restart a perfectly healthy process. The database state is in the
body (`database.status`), where a person or a monitor that reads the body can see it.
"""

from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from fanfeed.monitoring import DatabaseHealth, DatabaseHealthChecker, ProcessStats


class HealthResponse(BaseModel):
    """Body of `/health`. A null reading means the platform could not provide it."""

    model_config = ConfigDict(frozen=True)

    status: Literal["ok"]
    environment: str
    uptime_seconds: float
    memory_mb: float | None
    cpu_seconds: float | None
    database: DatabaseHealth


def build_health_router(
    *,
    environment: str,
    started_at: float,
    clock: Callable[[], float],
    stats_reader: Callable[[], ProcessStats],
    database_checker: DatabaseHealthChecker | None = None,
) -> APIRouter:
    """Router with `/health`, answering GET and HEAD (keep-alive pingers may use either)."""
    router = APIRouter()
    checker = database_checker if database_checker is not None else DatabaseHealthChecker(None)

    async def health() -> HealthResponse:
        stats = stats_reader()
        database = await checker.check()
        return HealthResponse(
            status="ok",
            environment=environment,
            uptime_seconds=round(clock() - started_at, 1),
            memory_mb=stats.rss_mb,
            cpu_seconds=stats.cpu_seconds,
            database=database,
        )

    router.add_api_route(
        "/health",
        health,
        methods=["GET", "HEAD"],
        response_model=HealthResponse,
        name="health",
    )
    return router
