"""`CurlFetcher`: the shared fetch client on curl_cffi's async session.

One fetcher per source. It keeps one session for reuse (connections and cookies stay in memory
only; this module never reads, logs or saves cookies). Only GET is supported.

What it does NOT do (A06a): rate limiting, retries, backoff, block-page detection, cool-down.
It never bypasses a block (docs/05, D12): no proxy, no user-agent rotation, no tricks.

curl_cffi is loaded with `importlib` and treated as untyped, like the sampler does. What was
checked in the official docs, and what was not, is in docs/BUILD_LOG.md (build 13).
"""

import asyncio
import contextlib
import importlib
import time
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from types import TracebackType
from typing import Any, Protocol, Self

import structlog

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    SourceError,
    SourceFormatError,
    SourceHttpStatusError,
    SourceTimeoutError,
    SourceUnavailableError,
)
from fanfeed.sources.fetch.config import FetchConfig
from fanfeed.sources.fetch.impersonation import (
    installed_impersonation_names,
    pick_impersonation_target,
)
from fanfeed.sources.fetch.models import ALLOWED_RESPONSE_HEADERS, FetchRequest, RawResponse
from fanfeed.sources.fetch.request_headers import clean_request_headers
from fanfeed.sources.fetch.status_mapping import error_for_status
from fanfeed.sources.fetch.transport_errors import classify_transport_error
from fanfeed.sources.fetch.urls import REDIRECT_STATUSES, redirect_target, safe_url_parts, same_host

_log = structlog.get_logger("fanfeed.sources.fetch")

_MAX_HEADER_VALUE_LENGTH = 1000
_MAX_CLIENTS = 2


class _Session(Protocol):
    """The two things this module uses from curl_cffi's `AsyncSession` (fakes have them too)."""

    async def request(self, method: str, url: str, **kwargs: Any) -> Any: ...

    async def close(self) -> None: ...


SessionFactory = Callable[[], _Session]
Clock = Callable[[], datetime]


def _curl_session_factory() -> _Session:
    module = importlib.import_module("curl_cffi.requests")
    # max_clients (documented, default 10) is the number of curl handles the session may use.
    # One fetcher makes one request at a time, so two is plenty and keeps the host's RAM low.
    session: _Session = module.AsyncSession(max_clients=_MAX_CLIENTS)
    return session


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _header(response: Any, name: str) -> str | None:
    value = response.headers.get(name)
    return None if value is None else str(value)


class CurlFetcher:
    """Implements `Fetcher`. Create it once per source; close it with `aclose()` or `async with`."""

    def __init__(
        self,
        source: Source,
        config: FetchConfig | None = None,
        *,
        target_names: Collection[str] | None = None,
        session_factory: SessionFactory | None = None,
        clock: Clock = _utc_now,
    ) -> None:
        """Building a fetcher connects to nothing.

        `target_names` is the list of impersonation names to choose from; the default is the list
        of the installed curl_cffi. `session_factory` and `clock` exist for tests.
        """
        self._source = source
        self._config = config if config is not None else FetchConfig()
        names = target_names if target_names is not None else installed_impersonation_names()
        self._target = pick_impersonation_target(names, self._config.impersonate)
        self._session_factory = session_factory or _curl_session_factory
        self._clock = clock
        self._session: _Session | None = None
        self._session_lock = asyncio.Lock()
        self._closed = False

    @property
    def source(self) -> Source:
        return self._source

    @property
    def impersonation_target(self) -> str:
        return self._target

    @property
    def closed(self) -> bool:
        return self._closed

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the session (and with it the connections and the in-memory cookies). Safe twice."""
        if self._closed:
            return
        self._closed = True
        session, self._session = self._session, None
        if session is not None:
            await session.close()

    async def fetch(self, request: FetchRequest) -> RawResponse:
        """GET `request.url`. Returns a `RawResponse` for 2xx (204 has an empty body).

        Raises `ForbiddenHeaderError` (a ValueError) before any network use when a cookie or
        credential header is given, and a `SourceError` subclass for every failure of the fetch.
        """
        if self._closed:
            raise RuntimeError("this fetcher is closed")
        if request.source is not self._source:
            raise ValueError(
                f"this fetcher is for {self._source.value}, not {request.source.value}"
            )
        headers = clean_request_headers(request.headers)
        session = await self._get_session()
        started = time.monotonic()
        try:
            try:
                async with asyncio.timeout(self._config.timeout_seconds):
                    response = await self._fetch_following_redirects(
                        session, request.url, headers, started
                    )
            except TimeoutError:
                # Only the overall deadline above can end here: transport timeouts are mapped
                # inside. The deadline covers the whole fetch, redirects and body included.
                raise SourceTimeoutError(
                    self._source,
                    f"the fetch did not finish within {self._config.timeout_seconds:g} seconds",
                ) from None
        except SourceError as exc:
            self._log_failure(request.url, exc, started)
            raise
        self._log_success(request.url, response)
        return response

    async def _get_session(self) -> _Session:
        async with self._session_lock:
            if self._closed:
                raise RuntimeError("this fetcher is closed")
            if self._session is None:
                self._session = self._session_factory()
            return self._session

    async def _fetch_following_redirects(
        self, session: _Session, url: str, headers: dict[str, str], started: float
    ) -> RawResponse:
        current = url
        redirects = 0
        while True:
            response = await self._send(session, current, headers)
            try:
                status = int(response.status_code)
                if status in REDIRECT_STATUSES:
                    current = self._next_url(current, response, status, redirects)
                    redirects += 1
                    continue
                error = error_for_status(
                    self._source, status, _header(response, "retry-after"), self._clock()
                )
                if error is not None:
                    raise error
                body = b"" if status == 204 else await self._read_body(response)
                return self._build_response(current, status, response, body, started, redirects)
            finally:
                await self._close_response(response)

    async def _send(self, session: _Session, url: str, headers: dict[str, str]) -> Any:
        config = self._config
        try:
            return await session.request(
                "GET",
                url,
                headers=headers,
                impersonate=self._target,
                timeout=(config.connect_timeout_seconds, config.timeout_seconds),
                allow_redirects=False,
                stream=True,
            )
        except Exception as exc:
            # The library's own message may hold the URL, so only the class name is kept.
            kind = classify_transport_error(exc)
            if kind == "timeout":
                raise SourceTimeoutError(
                    self._source, f"the request timed out ({type(exc).__name__})"
                ) from None
            if kind == "unreachable":
                raise SourceUnavailableError(
                    self._source,
                    f"could not reach the source: connection, DNS or TLS problem "
                    f"({type(exc).__name__})",
                    True,
                ) from None
            raise

    def _next_url(self, current: str, response: Any, status: int, redirects: int) -> str:
        target = redirect_target(current, _header(response, "location"))
        if target is None:
            raise SourceHttpStatusError(
                self._source, f"redirect (HTTP {status}) without a usable Location", status
            )
        if not same_host(current, target):
            raise SourceHttpStatusError(
                self._source, f"redirect (HTTP {status}) to another host refused", status
            )
        if current.lower().startswith("https:") and target.lower().startswith("http:"):
            raise SourceHttpStatusError(
                self._source, f"redirect (HTTP {status}) from https to http refused", status
            )
        if redirects >= self._config.max_redirects:
            raise SourceHttpStatusError(
                self._source,
                f"more than {self._config.max_redirects} redirects (HTTP {status})",
                status,
            )
        return target

    async def _read_body(self, response: Any) -> bytes:
        limit = self._config.max_response_bytes
        declared = _header(response, "content-length")
        encoding = (_header(response, "content-encoding") or "identity").strip().lower()
        # A declared size is only trusted without a content encoding: with gzip and the like the
        # declared size is the compressed one. The streaming count below always applies.
        declared_size = _declared_size(declared)
        if declared_size is not None and encoding == "identity" and declared_size > limit:
            raise self._too_large(limit)
        buffer = bytearray()
        async for chunk in response.aiter_content():
            if len(buffer) + len(chunk) > limit:
                raise self._too_large(limit)  # the chunk is dropped, never stored
            buffer.extend(chunk)
        return bytes(buffer)

    def _too_large(self, limit: int) -> SourceFormatError:
        return SourceFormatError(
            self._source, f"the response body is larger than the limit of {limit} bytes"
        )

    def _build_response(
        self, url: str, status: int, response: Any, body: bytes, started: float, redirects: int
    ) -> RawResponse:
        kept: dict[str, str] = {}
        for name in ALLOWED_RESPONSE_HEADERS:
            value = _header(response, name)
            if value is not None:
                kept[name] = value[:_MAX_HEADER_VALUE_LENGTH]
        return RawResponse(
            source=self._source,
            url=url,
            status=status,
            headers=kept,
            body=body,
            fetched_at=self._clock(),
            elapsed_ms=_elapsed_ms(started),
            redirects=redirects,
        )

    @staticmethod
    async def _close_response(response: Any) -> None:
        # Closing is cleanup. A failure here must not hide the real result or error.
        with contextlib.suppress(Exception):
            await response.aclose()

    def _log_success(self, url: str, response: RawResponse) -> None:
        safe = safe_url_parts(url)
        _log.info(
            "fetch",
            source=self._source.value,
            host=safe.host,
            path=safe.path,
            query_keys=list(safe.query_keys),
            status=response.status,
            elapsed_ms=response.elapsed_ms,
            bytes=len(response.body),
            redirects=response.redirects,
            outcome="ok",
        )

    def _log_failure(self, url: str, error: SourceError, started: float) -> None:
        safe = safe_url_parts(url)
        _log.warning(
            "fetch_failed",
            source=self._source.value,
            host=safe.host,
            path=safe.path,
            query_keys=list(safe.query_keys),
            status=getattr(error, "status", None),
            elapsed_ms=_elapsed_ms(started),
            outcome=type(error).__name__,
        )


def _declared_size(value: str | None) -> int | None:
    text = (value or "").strip()
    return int(text) if text.isascii() and text.isdigit() else None


def _elapsed_ms(started: float) -> int:
    return max(0, round((time.monotonic() - started) * 1000))
