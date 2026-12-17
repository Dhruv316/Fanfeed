"""`/health` tests. They call the ASGI app directly (no network, no database, no extra package).

Starlette's TestClient would need `httpx`, which is not in the lockfile and cannot be added
without internet. See docs/BUILD_LOG.md, build 5.
"""

import json
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fanfeed.api import create_app
from fanfeed.api.health import build_health_router
from fanfeed.config.settings import Settings
from fanfeed.monitoring import ProcessStats

# CHANGED in A04: `database` was added to the body. The older keys are still required.
# CHANGED in A12a step 2: `scheduler` was added to the body.
EXPECTED_KEYS = {"status", "environment", "uptime_seconds", "memory_mb", "cpu_seconds", "database"}
EXPECTED_KEYS |= {"scheduler"}


async def call(app: ASGIApp, method: str, path: str) -> tuple[int, dict[str, str], bytes]:
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"testserver")],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }
    sent: list[Message] = []
    request_delivered = False

    async def receive() -> Message:
        nonlocal request_delivered
        if not request_delivered:
            request_delivered = True
            return {"type": "http.request", "body": b"", "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        sent.append(message)

    receive_fn: Receive = receive
    send_fn: Send = send
    await app(scope, receive_fn, send_fn)
    start = next(m for m in sent if m["type"] == "http.response.start")
    headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in start["headers"]}
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return int(start["status"]), headers, body


def fixed_stats(rss: float | None, cpu: float | None) -> ProcessStats:
    return ProcessStats(rss_mb=rss, cpu_seconds=cpu)


async def test_get_health_returns_200_and_the_expected_json() -> None:
    app = create_app(Settings(environment="test"))
    status, headers, body = await call(app, "GET", "/health")
    assert status == 200
    assert headers["content-type"].startswith("application/json")
    data = json.loads(body)
    assert set(data) == EXPECTED_KEYS
    assert data["status"] == "ok"
    assert data["environment"] == "test"
    assert isinstance(data["uptime_seconds"], int | float)
    assert data["uptime_seconds"] >= 0
    assert data["memory_mb"] is None or data["memory_mb"] > 0
    assert data["cpu_seconds"] is None or data["cpu_seconds"] >= 0


async def test_head_health_returns_200() -> None:
    app = create_app(Settings(environment="test"))
    status, _headers, _body = await call(app, "HEAD", "/health")
    assert status == 200


async def test_values_come_from_the_clock_and_the_stats_reader() -> None:
    times = iter([100.0, 107.54])
    app = create_app(
        Settings(environment="staging"),
        clock=lambda: next(times),
        stats_reader=lambda: fixed_stats(61.3, 2.5),
    )
    _status, _headers, body = await call(app, "GET", "/health")
    data = json.loads(body)
    assert data.pop("scheduler")["state"] == "disabled"  # CHANGED in A12a step 2
    assert data == {
        "status": "ok",
        "environment": "staging",
        "uptime_seconds": 7.5,
        "memory_mb": 61.3,
        "cpu_seconds": 2.5,
        # CHANGED in A04: the body now also carries the database status (none configured here).
        "database": {"status": "not_configured", "latency_ms": None},
    }


async def test_unavailable_readings_are_null_and_the_route_still_answers_200() -> None:
    app = create_app(Settings(), stats_reader=lambda: fixed_stats(None, None))
    status, _headers, body = await call(app, "GET", "/health")
    assert status == 200
    data = json.loads(body)
    assert data["memory_mb"] is None
    assert data["cpu_seconds"] is None


def test_health_router_has_one_route_that_allows_get_and_head() -> None:
    # Newer FastAPI keeps included routers lazy (`app.routes` holds an `_IncludedRouter`), so the
    # route itself is checked on the router. That no other path exists is checked by the 404 tests.
    router = build_health_router(
        environment="test",
        started_at=0.0,
        clock=lambda: 0.0,
        stats_reader=lambda: fixed_stats(None, None),
    )
    routes = [route for route in router.routes if isinstance(route, APIRoute)]
    assert len(routes) == len(router.routes) == 1
    assert routes[0].path == "/health"
    assert routes[0].methods == {"GET", "HEAD"}


@pytest.mark.parametrize("path", ["/", "/docs", "/redoc", "/openapi.json", "/health/extra"])
async def test_other_paths_do_not_exist(path: str) -> None:
    app = create_app(Settings())
    status, _headers, _body = await call(app, "GET", path)
    assert status == 404


async def test_post_to_health_is_rejected() -> None:
    app = create_app(Settings())
    status, _headers, _body = await call(app, "POST", "/health")
    assert status == 405


def test_api_and_monitoring_code_do_not_touch_a_database() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "fanfeed"
    for package in ("api", "monitoring"):
        for path in (root / package).glob("*.py"):
            text = path.read_text(encoding="utf-8")
            assert "psycopg" not in text, path
            assert "fanfeed.db" not in text, path
