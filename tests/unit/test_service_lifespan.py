"""The scheduler inside the service lifespan (A12a step 1), through the real FastAPI app.

The pool, the runners and the clock are MADE UP. The app, `/health` and the lifespan are real.
Requests go through the ASGI interface in the same event loop (no socket, no network).
"""

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from fastapi import FastAPI
from structlog.testing import capture_logs

import fanfeed.service as service
from fanfeed.config.service import load_wiring_config
from fanfeed.config.settings import Settings, load_settings
from fanfeed.scheduler.service_status import SchedulerState, SchedulerStatusHolder
from fanfeed.scheduler.supervisor import restart_delays
from tests.fakes.service_fakes import (
    FakeServiceDatabase,
    GatedClock,
    RecordingClock,
    ScriptedFactory,
    asgi_get,
    wait_until,
)

URL = "postgresql://postgres:pw-made-up-1234@db.invalid:5432/postgres"
ON = {"FANFEED_SCHEDULER_ENABLED": "true"}


@pytest.fixture(autouse=True)
def _fake_database(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    FakeServiceDatabase.events = []
    monkeypatch.setattr(service, "Database", FakeServiceDatabase)
    return FakeServiceDatabase.events


def make_app(
    env: dict[str, str],
    factory: ScriptedFactory | None = None,
    clock: Any = None,
    *,
    database: bool = True,
) -> FastAPI:
    settings: Settings = load_settings({"DATABASE_URL": URL} if database else {})
    config = load_wiring_config(settings.environment, env)
    return service.build_app(settings, config, runner_factory=factory, clock=clock)


def status_of(app: FastAPI) -> SchedulerStatusHolder:
    holder = app.state.scheduler_status
    assert isinstance(holder, SchedulerStatusHolder)
    return holder


@asynccontextmanager
async def running(app: FastAPI) -> AsyncIterator[FastAPI]:
    async with app.router.lifespan_context(app):
        yield app


async def health(app: FastAPI) -> dict[str, Any]:
    status, body = await asgi_get(app)
    assert status == 200
    return body


# ---- disabled: the service is exactly as before ----------------------------------------------


async def test_disabled_creates_no_scheduler_objects(_fake_database: list[str]) -> None:
    events: list[str] = []
    factory = ScriptedFactory(events, "block")
    app = make_app({}, factory)
    assert status_of(app).read().state is SchedulerState.DISABLED
    async with running(app):
        body = await health(app)
    assert factory.runners == []
    assert events == []
    assert _fake_database == ["database.open", "database.close"]
    assert set(body) == {
        "status",
        "environment",
        "uptime_seconds",
        "memory_mb",
        "cpu_seconds",
        "scheduler",  # CHANGED in A12a step 2
        "database",
    }


async def test_disabled_without_a_database_has_no_lifespan_at_all() -> None:
    app = make_app({}, database=False)
    assert status_of(app).read().state is SchedulerState.DISABLED
    async with running(app):
        body = await health(app)
    assert body["database"]["status"] == "not_configured"


async def test_the_status_is_plain_data_that_others_cannot_change() -> None:
    app = make_app({})
    reading = status_of(app).read()
    with pytest.raises(AttributeError):
        reading.restarts = 5  # type: ignore[misc]
    assert reading.restarts == 0
    assert reading.last_tick_at is None


# ---- enabled: the delay, /health first -------------------------------------------------------


async def test_enabled_starts_the_runner_only_after_the_delay() -> None:
    events: list[str] = []
    factory = ScriptedFactory(events, "block")
    clock = GatedClock()
    app = make_app({**ON, "FANFEED_SCHEDULER_START_DELAY_SECONDS": "10"}, factory, clock)
    async with running(app):
        await wait_until(lambda: clock.requested == [10.0])
        for _ in range(30):
            body = await health(app)  # /health answers during the delay
        assert body["status"] == "ok"
        assert factory.runners == []
        assert status_of(app).read().state is SchedulerState.STARTING
        clock.release()
        await wait_until(lambda: len(factory.runners) == 1)
        assert status_of(app).read().state is SchedulerState.RUNNING
        assert (await health(app))["status"] == "ok"  # and while the runner is busy
    assert status_of(app).read().state is SchedulerState.STOPPING


async def test_the_default_delay_is_ten_seconds() -> None:
    clock = GatedClock()
    app = make_app(ON, ScriptedFactory([], "block"), clock)
    async with running(app):
        await wait_until(lambda: clock.requested == [10.0])


async def test_startup_does_not_wait_for_the_scheduler() -> None:
    clock = GatedClock()
    app = make_app(ON, ScriptedFactory([], "block"), clock)
    started = time.monotonic()
    async with running(app):
        assert (await health(app))["status"] == "ok"
        assert time.monotonic() - started < 2  # the 10 second delay is never waited for


# ---- enabled: supervision keeps /health up ---------------------------------------------------


async def test_a_crashing_runner_is_restarted_and_health_stays_200() -> None:
    events: list[str] = []
    factory = ScriptedFactory(events, "crash")
    clock = RecordingClock()
    app = make_app({**ON, "FANFEED_SCHEDULER_START_DELAY_SECONDS": "0"}, factory, clock)
    async with running(app):
        await wait_until(lambda: len(factory.runners) >= 10)
        for _ in range(5):
            assert (await health(app))["status"] == "ok"
        assert status_of(app).read().restarts >= 9
    assert clock.requested[1:10] == restart_delays(9)
    assert max(clock.requested) == 300.0


# ---- enabled but no DATABASE_URL -------------------------------------------------------------


async def test_enabled_without_a_database_url_is_not_configured_and_does_not_crash() -> None:
    events: list[str] = []
    factory = ScriptedFactory(events, "block")
    with capture_logs() as logs:
        app = make_app(ON, factory, GatedClock(), database=False)
        async with running(app):
            body = await health(app)
    assert status_of(app).read().state is SchedulerState.NOT_CONFIGURED
    assert body["database"]["status"] == "not_configured"
    assert factory.runners == []
    lines = [entry for entry in logs if entry["event"] == "scheduler_not_configured"]
    assert len(lines) == 1
    assert "DATABASE_URL" in lines[0]["reason"]


# ---- shutdown --------------------------------------------------------------------------------


async def test_shutdown_stops_the_runner_then_closes_the_pool_in_order(
    _fake_database: list[str],
) -> None:
    events = _fake_database  # one shared list shows the order of everything
    factory = ScriptedFactory(events, "block")
    app = make_app({**ON, "FANFEED_SCHEDULER_START_DELAY_SECONDS": "0"}, factory, RecordingClock())
    started = time.monotonic()
    async with running(app):
        await wait_until(lambda: "runner.run" in events)
    elapsed = time.monotonic() - started
    assert events == [
        "database.open",
        "factory.built",
        "runner.run",
        "runner.stop_requested",
        "runner.fetchers_closed",
        "database.close",
    ]
    assert elapsed < 2
    assert not factory.runners[0].cancelled
    assert status_of(app).read().state is SchedulerState.STOPPING


async def test_a_runner_that_hangs_is_cancelled_and_the_pool_still_closes(
    monkeypatch: pytest.MonkeyPatch, _fake_database: list[str]
) -> None:
    events = _fake_database
    factory = ScriptedFactory(events, "block", ignore_stops=99)
    settings = load_settings({"DATABASE_URL": URL})
    config = load_wiring_config(
        settings.environment,
        {**ON, "FANFEED_SCHEDULER_START_DELAY_SECONDS": "0", "FANFEED_SHUTDOWN_GRACE_SECONDS": "0"},
    )
    # Real waits are grace 0 + 5 s margin + 5 s: shorten them for the test only.
    monkeypatch.setattr("fanfeed.scheduler.supervisor.STOP_MARGIN_SECONDS", 0.05)
    monkeypatch.setattr("fanfeed.scheduler.supervisor.FORCE_WAIT_SECONDS", 0.05)
    app = service.build_app(settings, config, runner_factory=factory, clock=RecordingClock())
    async with running(app):
        await wait_until(lambda: "runner.run" in events)
    assert factory.runners[0].cancelled
    assert events[-1] == "database.close"
    assert "runner.cancelled" in events
