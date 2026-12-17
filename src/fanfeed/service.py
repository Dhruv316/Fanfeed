"""Composition root: builds the database (when configured) and the app, then runs the service.

This is the only place that joins the API to the database layer and to the scheduler.
`fanfeed.api` and `fanfeed.monitoring` stay free of database and scheduler code.
"""

from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from fanfeed.api.app import create_app
from fanfeed.api.server import serve as serve_app
from fanfeed.config.service import WiringConfig, load_wiring_config
from fanfeed.config.settings import Settings
from fanfeed.db.pool import Database
from fanfeed.pipeline.load_fixtures_command import DEFAULT_SAMPLES_DIR
from fanfeed.scheduler.clock import RunnerClock
from fanfeed.scheduler.service_wiring import (
    SchedulerService,
    build_scheduler_service,
    build_source_side,
)
from fanfeed.scheduler.supervisor import RunnerFactory


def build_app(
    settings: Settings,
    config: WiringConfig,
    *,
    runner_factory: RunnerFactory | None = None,
    clock: RunnerClock | None = None,
) -> FastAPI:
    """The app with its lifespan. With the scheduler off this is exactly the A04 app.

    The lifespan order: the pool opens first; the scheduler starts after it (its supervisor waits
    the start delay inside its own task, so startup never waits for it). At shutdown it unwinds
    the other way: the scheduler stops first (jobs, fetchers), then the pool closes.
    """
    database = Database(settings) if settings.database_url is not None else None
    scheduler = build_scheduler_service(
        settings, config, database, runner_factory=runner_factory, clock=clock
    )
    app = create_app(
        settings,
        database_probe=None if database is None else database.probe,
        lifespan=_lifespan(database, scheduler),
        scheduler_reader=scheduler.report,
    )
    app.state.scheduler_status = scheduler.status
    return app


def _lifespan(
    database: Database | None, scheduler: SchedulerService
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]] | None:
    if scheduler.supervisor is None:
        return None if database is None else database.lifespan

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            if database is not None:
                await stack.enter_async_context(database.lifespan(app))
            scheduler.start()
            stack.push_async_callback(scheduler.stop)
            yield

    return lifespan


def check_samples_available(
    settings: Settings, config: WiringConfig, samples_dir: Path = DEFAULT_SAMPLES_DIR
) -> None:
    """Refuse to start when the sample switch is on and the samples cannot be found.

    Raises `CommandError` (a clear text). Builds the replay side once and drops it: a replay
    fetcher holds no resource.
    """
    if config.service.sources_from_samples:
        build_source_side(settings, from_samples=True, samples_dir=samples_dir)


def serve(settings: Settings, environ: Mapping[str, str] | None = None) -> None:
    """Run the service. With no DATABASE_URL it runs without a database.

    The pool is opened by the app's lifespan, in the background: a database that is down at
    start does not stop the service from starting. The scheduler (FANFEED_SCHEDULER_ENABLED) is
    off unless the owner switches it on.
    """
    config = load_wiring_config(settings.environment, environ)
    check_samples_available(settings, config)
    serve_app(settings, build_app(settings, config))
