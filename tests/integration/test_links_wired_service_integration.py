"""The WIRED service with the link job on a real PostgreSQL (A18b step 4).

Runs only when TEST_DATABASE_URL is set. The application is started with its lifespan, the
environment `local`, `SOURCES_FROM_SAMPLES`, `SCHEDULER_ENABLED` and `LINKS_ENABLED` on, on an
EMPTY migrated database: the fixtures refresh job loads the real Flashscore pages, then the
planner and the runner start the real link handler on the real 365Scores day lists. The only fake
is the clock (MADE UP: it starts on the morning of the first day list and moves ONLY when the test
moves it). The database is reached as a temporary role with a MADE UP password, so that password
can be searched for. No network is possible: the sources replay the real samples.
"""

import asyncio
import json
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Any

import pytest
import structlog

from fanfeed.config.service import load_wiring_config
from fanfeed.config.settings import Settings
from fanfeed.scheduler import service_wiring
from fanfeed.service import build_app
from tests.fakes.runner_fakes import FakeClock
from tests.fakes.service_fakes import asgi_get
from tests.flows.links_kit import (
    NOW,
    PASSWORD,
    ROLE,
    Conn,
    coverage_part,
    empty_the_tables,
    independent_coverage,
    links,
    role_url,
    rows_of,
    samples_unchanged,  # noqa: F401
    scalar,
    skip_without_real_samples,
)

pytestmark = pytest.mark.usefixtures("samples_unchanged")
# Past the longest step: six hours plus up to 10 percent.
ONE_INTERVAL = 6 * 3600 * 1.1 + 1
PAST_THE_START_DELAY = 61


@pytest.fixture(scope="module", autouse=True)
def clean_up_after_module(test_database_url: str) -> Iterator[None]:
    yield
    empty_the_tables(test_database_url)


@pytest.fixture
def secret_url(migrated_twice: Conn, test_database_url: str) -> Iterator[str]:
    skip_without_real_samples()
    yield from role_url(migrated_twice, test_database_url)


class HeldClock(FakeClock):
    """Time moves only by `advance`. A sleep just yields, so the runner keeps ticking."""

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(0.01)


def wired(url: str, monkeypatch: pytest.MonkeyPatch, links_enabled: bool) -> Any:
    clock = HeldClock(NOW)
    monkeypatch.setattr(service_wiring, "SystemClock", lambda: clock)
    settings = Settings(environment="local", database_url=url)
    config = load_wiring_config(
        "local",
        {
            "FANFEED_SCHEDULER_ENABLED": "true",
            "FANFEED_SCHEDULER_START_DELAY_SECONDS": "0",
            "FANFEED_SOURCES_FROM_SAMPLES": "true",
            "FANFEED_LINKS_ENABLED": "true" if links_enabled else "false",
        },
    )
    assert config.links is not None and config.links.links_enabled is links_enabled
    return settings, config, clock


async def body_when(app: Any, condition: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    """Read `/health` until `condition` holds. Every answer must be a 200."""
    async with asyncio.timeout(60):
        while True:
            code, body = await asgi_get(app)
            assert code == 200
            if condition(body):
                return dict(body)
            await asyncio.sleep(0.05)


def ok_runs(body: dict[str, Any], kind: str) -> int:
    jobs = body["scheduler"]["jobs"] or {}
    return int(jobs.get(kind, {}).get("ok", 0))


def pool_is_closed(conn: Conn) -> bool:
    """Only this connection is left. A server process takes a moment to go, so wait a little."""
    deadline = time.monotonic() + 5
    query = "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
    while scalar(conn, query) != 1:
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


def assert_nothing_private(conn: Conn, url: str, text: str) -> None:
    """No URL, secret, team name or match id in a text."""
    private = [url, PASSWORD, ROLE, "postgresql://", "http"]
    private += [row[0] for row in rows_of(conn, "SELECT name FROM public.teams")]
    private += [row[0] for row in rows_of(conn, "SELECT alias FROM public.team_aliases")]
    private += [row[0] for row in rows_of(conn, "SELECT id FROM public.matches")]
    assert len(private) > 300
    for secret in private:
        assert secret not in text


def test_the_service_links_after_the_start_delay_then_writes_nothing_and_reports_it(
    migrated_twice: Conn,
    secret_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings, config, clock = wired(secret_url, monkeypatch, True)
    seen: dict[str, Any] = {}

    async def scenario() -> None:
        app = build_app(settings, config, clock=clock)
        async with app.router.lifespan_context(app):
            loaded = await body_when(app, lambda b: ok_runs(b, "fixtures_refresh") >= 1)
            # Before the start delay has passed, the link job has not started.
            await asyncio.sleep(0.2)
            _, early = await asgi_get(app)
            assert early["scheduler"]["jobs"]["links_refresh"]["started"] == 0
            seen["matches"] = scalar(migrated_twice, "SELECT count(*) FROM public.matches")

            clock.advance(PAST_THE_START_DELAY)
            seen["first_at"] = clock.now()
            seen["first"] = await body_when(app, lambda b: ok_runs(b, "links_refresh") >= 1)
            seen["links"] = links(migrated_twice)
            seen["expected_first"] = independent_coverage(migrated_twice, seen["first_at"])

            clock.advance(ONE_INTERVAL)
            seen["second_at"] = clock.now()
            seen["second"] = await body_when(app, lambda b: ok_runs(b, "links_refresh") >= 2)
            seen["links_after"] = links(migrated_twice)
            seen["expected_second"] = independent_coverage(migrated_twice, seen["second_at"])
            seen["loaded"] = loaded
        seen["state"] = app.state.scheduler_status.read().state.value

    with structlog.testing.capture_logs() as logged:
        asyncio.run(scenario(), loop_factory=asyncio.SelectorEventLoop)

    assert seen["matches"] == 230
    assert len(seen["links"]) == 7
    assert seen["links_after"] == seen["links"]  # the same rows with the same xmin
    first = seen["first"]["scheduler"]["jobs"]["links_refresh"]
    second = seen["second"]["scheduler"]["jobs"]["links_refresh"]
    for job in (first, second):
        assert job["failed"] == 0 and job["last_outcome"] == "ok"
        assert isinstance(datetime.fromisoformat(job["last_run_at"]), datetime)
    assert first["summary"]["total.games_read"] == 7
    assert first["summary"]["total.linked_new"] == 7
    assert second["summary"]["total.linked_new"] == 0
    assert second["summary"]["total.already_linked"] == 7
    assert coverage_part(first["summary"]) == seen["expected_first"]
    assert coverage_part(second["summary"]) == seen["expected_second"]
    assert seen["second"]["scheduler"]["sources"]["scores365"]["last_error"] is None

    captured = capsys.readouterr()
    logs = f"{logged!r} {captured.out} {captured.err}"
    assert "job_finished" in logs
    payload = json.dumps([seen["loaded"], seen["first"], seen["second"]])
    assert_nothing_private(migrated_twice, secret_url, payload)
    for secret in (secret_url, PASSWORD, ROLE, "postgresql://"):
        assert secret not in logs

    assert seen["state"] == "stopping"
    assert pool_is_closed(migrated_twice)
    print(f"WIRED SERVICE: links_refresh health entry {json.dumps(second, sort_keys=True)}")


def test_with_links_switched_off_the_job_never_runs(
    migrated_twice: Conn, secret_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, config, clock = wired(secret_url, monkeypatch, False)
    seen: dict[str, Any] = {}

    async def scenario() -> None:
        app = build_app(settings, config, clock=clock)
        async with app.router.lifespan_context(app):
            await body_when(app, lambda b: ok_runs(b, "fixtures_refresh") >= 1)
            clock.advance(PAST_THE_START_DELAY)
            await asyncio.sleep(0.3)
            clock.advance(ONE_INTERVAL)
            # The scheduler has ticked at the new time, so anything due by now has been planned.
            moved = clock.now()
            seen["body"] = await body_when(
                app, lambda b: datetime.fromisoformat(b["scheduler"]["last_tick_at"]) >= moved
            )

    asyncio.run(scenario(), loop_factory=asyncio.SelectorEventLoop)
    assert "links_refresh" not in seen["body"]["scheduler"]["jobs"]
    assert links(migrated_twice) == []
    assert pool_is_closed(migrated_twice)
