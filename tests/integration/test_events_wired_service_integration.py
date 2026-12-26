"""The WIRED service with the events poll on a real PostgreSQL (A14d step 4).

Runs only when TEST_DATABASE_URL is set. The application is started with its lifespan, the
environment `local`, `SOURCES_FROM_SAMPLES`, `SCHEDULER_ENABLED` and `EVENTS_ENABLED` on, so the
planner, the runner, the real handler registry and the dev sample switch are all the real ones.
The only fakes: the clock (MADE UP: it starts five minutes after the real match finished and moves
one made-up second per 10 ms) and, as test setup, the state of the real match row (finished 5-6;
EXTERNAL HINT for the score), set by a direct statement because the fixtures page holds only the
plan of the match. No network is possible: the sources replay the real samples.
"""

import asyncio
import json
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import pytest

from fanfeed.config.service import load_wiring_config
from fanfeed.config.settings import Settings
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.scheduler import service_wiring
from fanfeed.service import build_app
from tests.fakes.runner_fakes import FakeClock
from tests.fakes.service_fakes import asgi_get
from tests.flows.db_kit import Conn, RealMatch, table, valid_goals
from tests.flows.events_handler_kit import (
    REAL_GOALS,
    REAL_KINDS,
    kinds_of,
    load_real_finished,
    parse_real_events,
    row_count,
    samples_stay_unchanged,  # noqa: F401
    set_state,
)
from tests.flows.kit import FLASHSCORE_MATCH_ID


class SteadyClock(FakeClock):
    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds / 100)
        self.advance(seconds)


def events_job(body: dict[str, Any]) -> dict[str, Any]:
    job: dict[str, Any] = body["scheduler"]["jobs"]["events_poll"]
    return job


async def body_when(app: Any, condition: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    """Read `/health` until `condition` holds. Every answer must be a 200."""
    async with asyncio.timeout(60):
        while True:
            code, body = await asgi_get(app)
            assert code == 200
            if condition(body):
                return dict(body)
            await asyncio.sleep(0.05)


def finished_near_the_clock(conn: Conn, url: str) -> tuple[RealMatch, datetime]:
    """The real match set to finished 5-6, five minutes before the made-up clock's start. The
    planner reads only matches near their kickoff, so the clock starts two hours after the real
    kickoff (MADE UP: a plausible full time). Returns the match and the clock's start."""
    real = load_real_finished(conn, url)
    row = conn.execute("SELECT kickoff FROM public.matches WHERE id = %s", (real.match_id,))
    kickoff = row.fetchone()
    assert kickoff is not None
    start = kickoff[0] + timedelta(hours=2)
    set_state(
        conn,
        real.match_id,
        status=MatchStatus.FINISHED,
        score=REAL_GOALS,
        updated_at=start - timedelta(minutes=5),
    )
    return real, start


def wired(
    url: str, monkeypatch: pytest.MonkeyPatch, events_enabled: bool, start: datetime
) -> tuple[Any, Any, SteadyClock]:
    """Settings and wiring config (environment `local`, samples, scheduler on) and the clock."""
    clock = SteadyClock(start)
    monkeypatch.setattr(service_wiring, "SystemClock", lambda: clock)
    settings = Settings(environment="local", database_url=url)
    config = load_wiring_config(
        "local",
        {
            "FANFEED_SCHEDULER_ENABLED": "true",
            "FANFEED_SCHEDULER_START_DELAY_SECONDS": "0",
            "FANFEED_SOURCES_FROM_SAMPLES": "true",
            "FANFEED_EVENTS_ENABLED": "true" if events_enabled else "false",
        },
    )
    return settings, config, clock


def pool_is_closed(conn: Conn) -> bool:
    """Only this connection is left. A closed connection's server process takes a moment to
    leave `pg_stat_activity` (A18b step 4: the check failed now and then), so wait a little."""
    deadline = time.monotonic() + 5
    while True:
        row = conn.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
        ).fetchone()
        if row is not None and row[0] == 1:
            return True
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)


def test_the_service_polls_the_events_of_the_finished_match_and_reports_them(
    migrated_twice: Conn, test_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, start = finished_near_the_clock(migrated_twice, test_database_url)
    settings, config, clock = wired(test_database_url, monkeypatch, True, start)
    assert config.events is not None and config.events.events_enabled
    seen: dict[str, Any] = {}

    async def scenario() -> None:
        app = build_app(settings, config, clock=clock)
        async with app.router.lifespan_context(app):
            first = await body_when(app, lambda b: events_job(b)["ok"] >= 1)
            seen["after_first"] = table(migrated_twice)
            seen["first"] = first
            last = await body_when(app, lambda b: events_job(b)["ok"] >= 3)
            seen["last"] = last
            seen["after_last"] = table(migrated_twice)
        seen["state"] = app.state.scheduler_status.read().state.value

    asyncio.run(scenario(), loop_factory=asyncio.SelectorEventLoop)

    # The real events landed: exactly the real events of the finished match, nothing else.
    stored = seen["after_first"]
    assert len(stored) == 22 and {key[0] for key in stored} == {real.match_id}
    assert kinds_of(migrated_twice, real.match_id) == REAL_KINDS
    assert valid_goals(migrated_twice, Source.FLASHSCORE, real) == (*REAL_GOALS, 0)
    # A second (and third) cycle wrote nothing: every column, `xmin` and `updated_at` as before.
    assert seen["after_last"] == stored
    last = seen["last"]
    job = events_job(last)
    summary = job["summary"]
    assert job["ok"] >= 3 and job["failed"] == 0 and job["last_outcome"] == "ok"
    assert summary["inserted"] == 0 and summary["write_transactions"] == 0
    assert summary["no_change"] == 22 and summary["polled"] == 1
    # The other live matches of the live-tab sample have no events sample: the dev switch answers
    # with the typed empty-result error, which is isolated per match and counted.
    assert summary["errors_empty"] == summary["requests"] - summary["polled"]
    for code in ("blocked", "timeout", "changed_format", "cooldown", "other"):
        assert summary[f"errors_{code}"] == 0
    assert summary["mismatch_in_problem"] == 0
    assert last["scheduler"]["state"] == "running"
    assert last["database"]["status"] == "ok"
    # The first cycle is the one that wrote (the table was complete when it was first read).
    assert events_job(seen["first"])["ok"] >= 1

    # The payload holds no name, no URL and no secret.
    text = json.dumps([seen["first"], last])
    password = urlsplit(test_database_url).password
    assert test_database_url not in text and password is not None and password not in text
    assert "http" not in text and FLASHSCORE_MATCH_ID not in text and real.match_id not in text
    names = parse_real_events(Source.FLASHSCORE)
    forbidden = {names.home_name, names.away_name}
    for record in names.records:
        forbidden.update(
            name
            for name in (
                getattr(record, "player_name", None),
                getattr(record, "assist_player_name", None),
                getattr(record, "player_on_name", None),
                getattr(record, "player_off_name", None),
            )
            if name
        )
    assert all(name not in text for name in forbidden)

    # The shutdown is clean and the pool is closed.
    assert seen["state"] == "stopping"
    assert pool_is_closed(migrated_twice)
    print(f"WIRED SERVICE: events_poll health entry {json.dumps(job, sort_keys=True)}")


def test_with_events_switched_off_the_service_registers_no_events_job_and_stores_nothing(
    migrated_twice: Conn, test_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _real, start = finished_near_the_clock(migrated_twice, test_database_url)
    settings, config, clock = wired(test_database_url, monkeypatch, False, start)
    seen: dict[str, Any] = {}

    async def scenario() -> None:
        app = build_app(settings, config, clock=clock)
        async with app.router.lifespan_context(app):
            seen["body"] = await body_when(
                app, lambda b: b["scheduler"]["jobs"]["live_poll"]["ok"] >= 3
            )

    asyncio.run(scenario(), loop_factory=asyncio.SelectorEventLoop)
    assert "events_poll" not in seen["body"]["scheduler"]["jobs"]
    assert row_count(migrated_twice) == 0
    assert pool_is_closed(migrated_twice)
