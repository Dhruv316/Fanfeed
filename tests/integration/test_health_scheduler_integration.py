"""The service with its scheduler on a real PostgreSQL, sources from the REAL samples (A12a).

Runs only when TEST_DATABASE_URL is set. The clock is MADE UP (it starts at the live time of the
A12 tests and moves 1 made-up second per 10 ms). No network.
"""

import asyncio
import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest

from fanfeed.config.service import load_wiring_config
from fanfeed.config.settings import Settings
from fanfeed.scheduler import service_wiring
from fanfeed.service import build_app
from tests.fakes.runner_fakes import FakeClock
from tests.fakes.service_fakes import asgi_get
from tests.integration.test_live_save_integration import (  # noqa: F401
    LIVE_AT,
    Conn,
    clean_up_after_module,
    files_unchanged,
    rows,
    skip_without_real_files,
)


class SteadyClock(FakeClock):
    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds / 100)
        self.advance(seconds)


def match_rows(conn: Conn) -> dict[str, tuple[Any, ...]]:
    return rows(conn, [row[0] for row in conn.execute("SELECT id FROM public.matches").fetchall()])


async def body_when(app: Any, condition: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    async with asyncio.timeout(40):
        while True:
            _code, body = await asgi_get(app)
            if condition(body["scheduler"]):
                return body
            await asyncio.sleep(0.05)


def test_service_loads_updates_once_and_reports(
    migrated: Conn, test_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    skip_without_real_files()
    clock = SteadyClock(LIVE_AT - timedelta(seconds=1))
    monkeypatch.setattr(service_wiring, "SystemClock", lambda: clock)
    settings = Settings(environment="local", database_url=test_database_url)
    config = load_wiring_config(
        "local",
        {
            "FANFEED_SCHEDULER_ENABLED": "true",
            "FANFEED_SCHEDULER_START_DELAY_SECONDS": "0",
            "FANFEED_SOURCES_FROM_SAMPLES": "true",
        },
    )

    async def scenario() -> None:
        app = build_app(settings, config, clock=clock)
        async with app.router.lifespan_context(app):
            first = await body_when(app, lambda s: s["jobs"]["live_poll"]["ok"] >= 1)
            after_first = match_rows(migrated)
            last = await body_when(app, lambda s: s["jobs"]["live_poll"]["ok"] >= 3)
            assert match_rows(migrated) == after_first  # xmin and updated_at included
        scheduler = last["scheduler"]
        refresh = scheduler["jobs"]["fixtures_refresh"]
        live = scheduler["jobs"]["live_poll"]
        assert last["database"]["status"] == "ok"
        assert scheduler["state"] == "running"
        assert refresh["ok"] >= 1
        written = first["scheduler"]["jobs"]["live_poll"]["summary"]["updated"]
        assert written > 0
        assert live["failed"] == 0 and live["summary"]["updated"] == 0
        assert live["summary"]["mapped"] > 0
        assert len(after_first) == 230
        assert test_database_url not in json.dumps([first, last])
        counts = live["summary"]
        size = len(json.dumps(last, separators=(",", ":")))
        print(f"\nfirst_updated={written} mapped={counts['mapped']} bytes={size}")
        print(f"unmapped={counts['unmapped']}")
        status = app.state.scheduler_status.read()
        assert status.state.value == "stopping"

    asyncio.run(scenario(), loop_factory=asyncio.SelectorEventLoop)
    state = migrated.execute(
        "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
    ).fetchone()
    assert state is not None and state[0] == 1  # the pool is closed: only this connection
