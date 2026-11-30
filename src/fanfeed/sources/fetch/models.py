"""The two values that go in and out of a fetcher: the request and the raw response."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlsplit

from fanfeed.domain.enums import Source

# The ONLY response headers kept. Everything else (set-cookie above all) is dropped on purpose.
ALLOWED_RESPONSE_HEADERS: tuple[str, ...] = ("content-type", "retry-after", "etag", "last-modified")


@dataclass(frozen=True)
class FetchRequest:
    """One GET request. `headers` are the owner's request headers before cleaning."""

    # repr=False: a printed request must never show a URL with secret-looking query values or
    # header values.
    source: Source
    url: str = field(repr=False)
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        try:
            parts = urlsplit(self.url)
            _ = parts.port  # raises ValueError for a port that is not a number in range
        except ValueError as exc:
            raise ValueError("the request URL is not valid") from exc
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("the request URL must be http:// or https:// and have a host")


@dataclass(frozen=True)
class RawResponse:
    """What a source answered, before any parsing.

    `url` is the URL of the final answer (after same-host redirects). `headers` holds only the
    allowlisted response headers, with lower-case names. `body` is empty for a 204.
    `elapsed_ms` covers the whole fetch, redirects included.
    """

    # repr=False on url, headers and body: a printed response must not show a query with secret
    # values, nor a body of megabytes.
    source: Source
    url: str = field(repr=False)
    status: int
    headers: Mapping[str, str] = field(repr=False)
    body: bytes = field(repr=False)
    fetched_at: datetime
    elapsed_ms: int
    redirects: int = 0

    def __post_init__(self) -> None:
        if self.fetched_at.tzinfo is None or self.fetched_at.utcoffset() is None:
            raise ValueError("fetched_at must be timezone-aware (UTC)")
        if self.elapsed_ms < 0:
            raise ValueError("elapsed_ms cannot be negative")
