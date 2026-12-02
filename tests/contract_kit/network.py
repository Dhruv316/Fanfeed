"""The network guard of the contract test kit (A06b-2b part 1).

A parser takes ONE saved response and returns records. It has no fetcher, so the only ways it
could touch the network are (a) a fetcher it was smuggled in a closure, or (b) Python's own socket
functions. While a guard is on, both fail at once, and every attempt is written down so a parser
that catches the error and carries on is still found.

WHAT IS BLOCKED (and put back when the guard ends, also after an error)
- `fetch` of every fetcher class the project has: `CurlFetcher`, `ResilientFetcher` and
  `ReplayFetcher`. The call itself fails, before any coroutine is made. A parser must not fetch,
  not even from a saved file.
- `socket.create_connection`, `socket.getaddrinfo`, `socket.gethostbyname`,
  `socket.gethostbyname_ex`, `socket.socket.connect` and `socket.socket.connect_ex`. Every
  pure-Python client (`urllib`, `http.client`, `asyncio` streams, `ssl`) ends in one of them.

WHAT IS NOT BLOCKED: code that opens a connection in C without Python's `socket` module. The
only such code in this project is curl_cffi, which is reached only through `CurlFetcher`, so it
is covered through the `fetch` block above. A new network library would need an entry here.

The guard is process-wide while it is on (that is how patching works). The kit uses it only
around one synchronous parser call at a time, in a test, so nothing else runs meanwhile.
"""

import socket
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from typing import Any
from unittest import mock

from fanfeed.sources.fetch.curl_fetcher import CurlFetcher
from fanfeed.sources.fetch.resilient import ResilientFetcher
from fanfeed.sources.replay import ReplayFetcher


class NetworkAccessError(RuntimeError):
    """Raised inside a guarded parser call when it tries to use the network or a fetcher.

    It is deliberately not a `SourceError`, and not an `OSError`, so no part of the fetch layers
    mistakes it for a failure of a source.
    """


@dataclass
class NetworkGuard:
    """What the guard saw. `attempts` holds one label per blocked call, in order."""

    attempts: list[str] = field(default_factory=list)

    @property
    def was_used(self) -> bool:
        return bool(self.attempts)


def _blocked_function(guard: NetworkGuard, label: str) -> Callable[..., Any]:
    def blocked(*args: Any, **kwargs: Any) -> Any:
        guard.attempts.append(label)
        raise NetworkAccessError(f"network use is blocked while a parser runs ({label})")

    return blocked


@contextmanager
def network_blocked() -> Iterator[NetworkGuard]:
    """Block the network and every fetcher inside the `with` block. Guards can be nested: each
    one sees only the attempts made while it is the innermost one."""
    guard = NetworkGuard()
    targets: tuple[tuple[Any, str, str], ...] = (
        (CurlFetcher, "fetch", "CurlFetcher.fetch"),
        (ResilientFetcher, "fetch", "ResilientFetcher.fetch"),
        (ReplayFetcher, "fetch", "ReplayFetcher.fetch"),
        (socket, "create_connection", "socket.create_connection"),
        (socket, "getaddrinfo", "socket.getaddrinfo"),
        (socket, "gethostbyname", "socket.gethostbyname"),
        (socket, "gethostbyname_ex", "socket.gethostbyname_ex"),
        (socket.socket, "connect", "socket.socket.connect"),
        (socket.socket, "connect_ex", "socket.socket.connect_ex"),
    )
    with ExitStack() as stack:
        for owner, name, label in targets:
            blocked = _blocked_function(guard, label)
            stack.enter_context(mock.patch.object(owner, name, new=blocked))
        yield guard
