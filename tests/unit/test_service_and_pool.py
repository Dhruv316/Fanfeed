"""Wiring of the service and the pool's offline behaviour (no database server is needed).

The "database" below is port 1 on the local machine: connections are refused at once. The URL
and password are MADE UP for a test.
"""

import asyncio
import json
import sys
import time

import pytest
from fastapi import FastAPI
from starlette.types import ASGIApp, Message, Receive, Scope, Send

import fanfeed.service as service
from fanfeed.api.server import build_uvicorn_config, loop_factory
from fanfeed.config.settings import Settings, load_settings
from fanfeed.db.pool import Database, build_connection_kwargs
from fanfeed.domain.errors import DatabaseTimeoutError, DatabaseUnavailableError

PASSWORD = "pw-made-up-4321"
REFUSED_URL = f"postgresql://postgres:{PASSWORD}@127.0.0.1:1/postgres"


async def get_health(app: ASGIApp) -> tuple[int, dict[str, object]]:
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/health",
        "raw_path": b"/health",
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"testserver")],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }
    sent: list[Message] = []
    delivered = False

    async def receive() -> Message:
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": b"", "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        sent.append(message)

    receive_fn: Receive = receive
    send_fn: Send = send
    await app(scope, receive_fn, send_fn)
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return int(start["status"]), json.loads(body)


def capture_served_app(monkeypatch: pytest.MonkeyPatch) -> list[FastAPI]:
    served: list[FastAPI] = []

    def fake_serve(settings: Settings, app: FastAPI | None = None) -> None:
        assert app is not None
        served.append(app)

    monkeypatch.setattr(service, "serve_app", fake_serve)
    return served


async def test_service_without_database_url_runs_without_a_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    served = capture_served_app(monkeypatch)
    service.serve(load_settings({}))
    status, body = await get_health(served[0])
    assert status == 200
    assert body["database"] == {"status": "not_configured", "latency_ms": None}


async def test_service_with_database_url_builds_the_pool_without_connecting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    served = capture_served_app(monkeypatch)
    started = time.monotonic()
    service.serve(load_settings({"DATABASE_URL": REFUSED_URL}))
    assert time.monotonic() - started < 2
    # The pool is only opened by the lifespan, which this direct call does not run. The route
    # still answers 200 and reports the database as unavailable.
    status, body = await get_health(served[0])
    assert status == 200
    assert body["database"] == {"status": "unavailable", "latency_ms": None}
    assert PASSWORD not in json.dumps(body)


def test_connection_kwargs_turn_prepared_statements_off() -> None:
    kwargs = build_connection_kwargs(7)
    assert kwargs["prepare_threshold"] is None
    assert kwargs["connect_timeout"] == 7


def test_database_needs_a_url() -> None:
    with pytest.raises(ValueError, match="database_url"):
        Database(Settings())


def test_loop_factory_is_the_selector_loop_on_windows_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    assert loop_factory() is asyncio.SelectorEventLoop
    monkeypatch.setattr(sys, "platform", "linux")
    assert loop_factory() is None


def test_uvicorn_config_accepts_a_prebuilt_app() -> None:
    app = FastAPI()
    assert build_uvicorn_config(Settings(), app).app is app


def test_pool_start_does_not_block_and_a_refused_database_is_reported_cleanly() -> None:
    async def scenario() -> None:
        database = Database(Settings(database_url=REFUSED_URL, db_connect_timeout_seconds=2))
        started = time.monotonic()
        await database.open()
        assert time.monotonic() - started < 1.5, "open() must return without waiting"
        try:
            probe_started = time.monotonic()
            # Which error appears depends on the OS: a refused connection fails fast on Linux
            # (unavailable) but can take about as long as the 2 s connect timeout on Windows.
            with pytest.raises((DatabaseUnavailableError, DatabaseTimeoutError)) as info:
                await database.probe()
            assert time.monotonic() - probe_started < 6, "the probe must be bounded"
            assert PASSWORD not in str(info.value)
            assert REFUSED_URL not in str(info.value)
        finally:
            closing = time.monotonic()
            await database.close()
            assert time.monotonic() - closing < 8

    # Selector loop on every platform: the async driver does not run on the Windows default.
    asyncio.run(scenario(), loop_factory=asyncio.SelectorEventLoop)
