"""Clean the request headers before they reach curl_cffi. A pure function.

Browser impersonation sets the browser-managed headers itself (docs/BUILD_LOG.md, A05 finding 3c),
so a copy of them from a captured request would only fight it. Cookies, set-cookie and
authorization are never stored in config; sending one is a mistake, so it is refused.
"""

from collections.abc import Mapping

DROPPED_HEADERS: frozenset[str] = frozenset(
    {
        "host",
        "content-length",
        "connection",
        "accept-encoding",
        "user-agent",
    }
)
DROPPED_PREFIXES: tuple[str, ...] = ("sec-",)
REFUSED_HEADERS: frozenset[str] = frozenset({"cookie", "set-cookie", "authorization"})


class ForbiddenHeaderError(ValueError):
    """A request header that must never be configured was given. The message has the NAME only."""


def clean_request_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """Return the headers to send: lower-case names, browser-managed ones removed.

    Raises `ForbiddenHeaderError` (name only, never the value) for cookie, set-cookie and
    authorization. HTTP/2 pseudo-headers (names starting with ":") are dropped. A name that
    appears twice (different case) keeps the last value.
    """
    cleaned: dict[str, str] = {}
    for name, value in headers.items():
        lowered = name.strip().lower()
        if lowered in REFUSED_HEADERS:
            raise ForbiddenHeaderError(
                f"the request header {lowered!r} is not allowed: cookies and credentials must "
                "never be stored in config or sent by the fetch client"
            )
        if not lowered or lowered.startswith(":"):
            continue
        if lowered in DROPPED_HEADERS or lowered.startswith(DROPPED_PREFIXES):
            continue
        cleaned[lowered] = value
    return cleaned
