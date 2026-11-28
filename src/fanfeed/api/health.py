"""The `/health` route. Thin on purpose: the readings come from `fanfeed.monitoring`.

It touches no database. A04 adds the database status.
"""

from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from fanfeed.monitoring import ProcessStats


class HealthResponse(BaseModel):
    """Body of `/health`. A null reading means the platform could not provide it."""

    model_config = ConfigDict(frozen=True)

    status: Literal["ok"]
    environment: str
    uptime_seconds: float
    memory_mb: float | None
    cpu_seconds: float | None


def build_health_router(
    *,
    environment: str,
    started_at: float,
    clock: Callable[[], float],
    stats_reader: Callable[[], ProcessStats],
) -> APIRouter:
    """Router with `/health`, answering GET and HEAD (keep-alive pingers may use either)."""
    router = APIRouter()

    async def health() -> HealthResponse:
        stats = stats_reader()
        return HealthResponse(
            status="ok",
            environment=environment,
            uptime_seconds=round(clock() - started_at, 1),
            memory_mb=stats.rss_mb,
            cpu_seconds=stats.cpu_seconds,
        )

    router.add_api_route(
        "/health",
        health,
        methods=["GET", "HEAD"],
        response_model=HealthResponse,
        name="health",
    )
    return router
