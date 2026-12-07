"""Stop signals for the runner (A09a). Works on Linux and on Windows.

Windows has no asyncio signal handlers (`loop.add_signal_handler` raises NotImplementedError),
so the fallback is the plain `signal.signal` handler, which hands the stop request to the loop
with `call_soon_threadsafe` (the A04 lesson). On Windows the loop notices Ctrl+C at its next
wake-up, so the stop starts within one tick (2 s with the default setting).

`install_signal_handlers` returns a function that puts the old handlers back.
"""

import asyncio
import signal
from collections.abc import Callable
from typing import Any

SIGNAL_NAMES = ("SIGINT", "SIGTERM")

InstallSignals = Callable[[asyncio.AbstractEventLoop, Callable[[], None]], Callable[[], None]]


def install_signal_handlers(
    loop: asyncio.AbstractEventLoop, on_stop: Callable[[], None]
) -> Callable[[], None]:
    """Call `on_stop` on Ctrl+C and on SIGTERM. Each further signal calls it again."""
    previous: dict[int, Any] = {}
    on_loop: list[int] = []

    def from_signal(_number: int, _frame: object) -> None:
        loop.call_soon_threadsafe(on_stop)

    for name in SIGNAL_NAMES:
        number = getattr(signal, name, None)
        if number is None:
            continue
        try:
            loop.add_signal_handler(number, on_stop)
            on_loop.append(number)
        except (NotImplementedError, RuntimeError):
            try:
                previous[number] = signal.signal(number, from_signal)
            except (ValueError, OSError):
                continue  # not the main thread: the caller has no signal support

    def restore() -> None:
        for number in on_loop:
            loop.remove_signal_handler(number)
        for number, handler in previous.items():
            signal.signal(number, handler)

    return restore
