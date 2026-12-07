"""The clock and the sleep of the runner (A09a). Both are injected, so tests never sleep."""

import asyncio
from datetime import UTC, datetime
from typing import Protocol


class RunnerClock(Protocol):
    """What the runner needs from time: the current moment (aware, UTC) and a sleep."""

    def now(self) -> datetime: ...

    async def sleep(self, seconds: float) -> None: ...


class SystemClock:
    """The real clock. Read only by the runner, never by the pure planners."""

    def now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)
