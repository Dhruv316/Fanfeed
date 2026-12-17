"""Fakes for the service wiring tests (A12a step 1). All data is MADE UP.

- `RecordingClock`: a clock whose sleep moves the time at once and records what was asked.
- `GatedClock`: a clock whose sleep waits until the test calls `release()`.
- `FakeRunner` and `ScriptedFactory`: a runner that crashes, returns, or runs until it is stopped.
- `FakeServiceDatabase`: stands in for the pool in the lifespan; records its events in order.
- `wait_until`: lets the loop run until a condition holds.

None of this proves anything about PostgreSQL or the network.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Literal

from fastapi import FastAPI
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fanfeed.config.settings import Settings
from fanfeed.domain.errors import DatabaseUnavailableError
from tests.fakes.runner_fakes import FakeClock

Behaviour = Literal["crash", "return", "block"]


class RecordingClock(FakeClock):
    """The made-up clock of A09a that also records every sleep it was asked for."""

    def __init__(self) -> None:
        super().__init__()
        self.requested: list[float] = []

    async def sleep(self, seconds: float) -> None:
        self.requested.append(seconds)
        await super().sleep(seconds)


class GatedClock(FakeClock):
    """A sleep that waits for `release()`. Records what was asked."""

    def __init__(self) -> None:
        super().__init__()
        self.requested: list[float] = []
        self._gates: list[asyncio.Event] = []

    async def sleep(self, seconds: float) -> None:
        self.requested.append(seconds)
        gate = asyncio.Event()
        self._gates.append(gate)
        await gate.wait()
        self.advance(seconds)

    def release(self) -> None:
        for gate in self._gates:
            gate.set()
        self._gates.clear()


class FakeRunner:
    """A runner that does what its script says. Implements `SupervisedRunner`."""

    def __init__(
        self,
        behaviour: Behaviour,
        events: list[str],
        *,
        error: Exception | None = None,
        ignore_stops: int = 0,
        run_seconds: float = 0.0,
        clock: FakeClock | None = None,
    ) -> None:
        self.behaviour = behaviour
        self.events = events
        self.error = error if error is not None else RuntimeError("made-up crash")
        self.ignore_stops = ignore_stops
        self.run_seconds = run_seconds
        self.clock = clock
        self.stop_calls = 0
        self.cancelled = False
        self.tick: datetime | None = None
        self._stop = asyncio.Event()

    @property
    def last_tick_at(self) -> datetime | None:
        return self.tick

    def request_stop(self) -> None:
        self.stop_calls += 1
        self.events.append("runner.stop_requested")
        if self.stop_calls > self.ignore_stops:
            self._stop.set()

    async def run(self) -> None:
        self.events.append("runner.run")
        if self.clock is not None and self.run_seconds:
            self.clock.advance(self.run_seconds)
        if self.behaviour == "crash":
            raise self.error
        if self.behaviour == "return":
            return
        try:
            await self._stop.wait()
        except asyncio.CancelledError:
            self.cancelled = True
            self.events.append("runner.cancelled")
            raise
        await asyncio.sleep(0)
        self.events.append("runner.fetchers_closed")


class ScriptedFactory:
    """Builds `FakeRunner`s one after the other. After the script, the last item repeats."""

    def __init__(self, events: list[str], *script: Behaviour, **options: Any) -> None:
        self.events = events
        self.script = list(script) or ["block"]
        self.options = options
        self.runners: list[FakeRunner] = []
        self.fail_with: Exception | None = None

    def __call__(self) -> FakeRunner:
        if self.fail_with is not None:
            raise self.fail_with
        index = min(len(self.runners), len(self.script) - 1)
        runner = FakeRunner(self.script[index], self.events, **self.options)
        self.runners.append(runner)
        self.events.append("factory.built")
        return runner


class FakeServiceDatabase:
    """Stands in for `fanfeed.db.pool.Database` in the lifespan tests."""

    events: list[str] = []

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.connection_calls = 0

    async def probe(self) -> None:
        return None

    @asynccontextmanager
    async def lifespan(self, app: FastAPI) -> AsyncIterator[None]:
        type(self).events.append("database.open")
        try:
            yield
        finally:
            type(self).events.append("database.close")

    def connection(self) -> Any:
        self.connection_calls += 1
        raise DatabaseUnavailableError("made-up: no database in this test")


async def wait_until(condition: Callable[[], bool], *, turns: int = 2000) -> None:
    """Let the event loop run until `condition()` is true. Fails after `turns` loop turns."""
    for _ in range(turns):
        if condition():
            return
        await asyncio.sleep(0)
    raise AssertionError("the condition did not become true")


async def asgi_get(app: ASGIApp, path: str = "/health") -> tuple[int, dict[str, Any]]:
    """One GET through the ASGI interface, in the running event loop. No socket, no network.

    (FastAPI's `TestClient` needs `httpx`, which is not in the lockfile, so the project's tests
    call the app directly, as `test_service_and_pool.py` does.)
    """
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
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
