"""`/health` database status: checker behaviour and the route. No real database is used.

The ASGI helper is a copy of the one in test_api_health.py (test modules do not import each
other here). The secret in these tests is MADE UP.
"""

import asyncio
import json

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fanfeed.api import create_app
from fanfeed.config.settings import Settings
from fanfeed.monitoring import DatabaseHealthChecker

SECRET = "pw-made-up-5678"


async def call(app: ASGIApp, method: str, path: str) -> tuple[int, bytes]:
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
    return int(start["status"]), body


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def test_no_probe_means_not_configured() -> None:
    health = await DatabaseHealthChecker(None).check()
    assert health.status == "not_configured"
    assert health.latency_ms is None


async def test_successful_probe_is_ok_with_a_latency() -> None:
    async def probe() -> None:
        await asyncio.sleep(0)

    health = await DatabaseHealthChecker(probe).check()
    assert health.status == "ok"
    assert health.latency_ms is not None
    assert health.latency_ms >= 0


async def test_failing_probe_is_unavailable_without_a_latency() -> None:
    async def probe() -> None:
        raise ConnectionError(f"cannot reach postgresql://u:{SECRET}@h/d")

    health = await DatabaseHealthChecker(probe).check()
    assert health.status == "unavailable"
    assert health.latency_ms is None


async def test_hanging_probe_is_cut_by_the_timeout() -> None:
    async def probe() -> None:
        await asyncio.sleep(30)

    started = asyncio.get_running_loop().time()
    health = await DatabaseHealthChecker(probe, timeout_seconds=0.05).check()
    assert health.status == "unavailable"
    assert asyncio.get_running_loop().time() - started < 5


async def test_result_is_cached_then_refreshed() -> None:
    clock = FakeClock()
    calls = 0

    async def probe() -> None:
        nonlocal calls
        calls += 1

    checker = DatabaseHealthChecker(probe, cache_seconds=10.0, clock=clock)
    await checker.check()
    clock.now += 9.0
    await checker.check()
    assert calls == 1
    clock.now += 2.0
    await checker.check()
    assert calls == 2


async def test_a_failure_is_cached_too() -> None:
    clock = FakeClock()
    calls = 0

    async def probe() -> None:
        nonlocal calls
        calls += 1
        raise ConnectionError("down")

    checker = DatabaseHealthChecker(probe, cache_seconds=10.0, clock=clock)
    for _ in range(5):
        assert (await checker.check()).status == "unavailable"
    assert calls == 1


async def test_concurrent_checks_share_one_probe() -> None:
    calls = 0

    async def probe() -> None:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)

    checker = DatabaseHealthChecker(probe)
    results = await asyncio.gather(*(checker.check() for _ in range(10)))
    assert calls == 1
    assert {r.status for r in results} == {"ok"}


async def test_recovery_is_seen_after_the_cache_expires() -> None:
    clock = FakeClock()
    healthy = False

    async def probe() -> None:
        if not healthy:
            raise ConnectionError("down")

    checker = DatabaseHealthChecker(probe, cache_seconds=10.0, clock=clock)
    assert (await checker.check()).status == "unavailable"
    healthy = True
    clock.now += 11.0
    assert (await checker.check()).status == "ok"


async def test_health_without_a_database_says_not_configured_and_returns_200() -> None:
    status, body = await call(create_app(Settings()), "GET", "/health")
    assert status == 200
    assert json.loads(body)["database"] == {"status": "not_configured", "latency_ms": None}


async def test_health_with_a_working_database_says_ok() -> None:
    async def probe() -> None:
        return None

    status, body = await call(create_app(Settings(), database_probe=probe), "GET", "/health")
    assert status == 200
    database = json.loads(body)["database"]
    assert database["status"] == "ok"
    assert isinstance(database["latency_ms"], int | float)


async def test_health_with_an_unavailable_database_is_still_200() -> None:
    async def probe() -> None:
        raise ConnectionError(f"cannot reach postgresql://u:{SECRET}@h/d")

    app = create_app(Settings(), database_probe=probe)
    for method in ("GET", "HEAD"):
        status, body = await call(app, method, "/health")
        assert status == 200
        if method == "GET":
            data = json.loads(body)
            assert data["status"] == "ok"
            assert data["database"] == {"status": "unavailable", "latency_ms": None}
            assert SECRET not in body.decode()


async def test_health_keeps_every_earlier_field() -> None:
    _status, body = await call(create_app(Settings()), "GET", "/health")
    keys = set(json.loads(body))
    assert {"status", "environment", "uptime_seconds", "memory_mb", "cpu_seconds"} <= keys
