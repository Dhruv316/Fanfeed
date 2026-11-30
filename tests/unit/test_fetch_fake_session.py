"""`CurlFetcher` with an injected fake session: status mapping, redirects, size cap, closing, logs.

No network and no curl_cffi. Everything is MADE UP (hosts end in .invalid). The same behaviors are
also tried against the real curl_cffi and a local server in test_fetch_local_server.py.
"""

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator, Coroutine
from datetime import UTC, datetime
from typing import Any

import pytest
from structlog.testing import capture_logs

from fanfeed.domain import (
    Source,
    SourceBlockedError,
    SourceFormatError,
    SourceHttpStatusError,
    SourceTimeoutError,
    SourceUnavailableError,
)
from fanfeed.sources.fetch import (
    CurlFetcher,
    FetchConfig,
    Fetcher,
    FetchRequest,
    ForbiddenHeaderError,
    ImpersonationError,
)

URL = "https://api.example.invalid/v1/live?token=SECRETVALUE123&league=demo"
NAMES = {"chrome99", "chrome146", "safari260"}
CLOCK_TIME = datetime(2026, 11, 30, 12, 0, 0, tzinfo=UTC)


def run[T](coroutine: Coroutine[Any, Any, T]) -> T:
    """Run on a selector loop, the same on Windows and Linux (docs/BUILD_LOG.md, build 8)."""
    return asyncio.run(coroutine, loop_factory=asyncio.SelectorEventLoop)


class FakeResponse:
    def __init__(
        self,
        status: int = 200,
        headers: dict[str, str] | None = None,
        chunks: list[bytes] | None = None,
        slow_body: bool = False,
    ) -> None:
        self.status_code = status
        self.headers = {key.lower(): value for key, value in (headers or {}).items()}
        self._chunks = [b"{}"] if chunks is None else chunks
        self._slow = slow_body
        self.closed = False
        self.chunks_read = 0

    async def aiter_content(self) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            if self._slow:
                await asyncio.sleep(30)
            self.chunks_read += 1
            yield chunk

    async def aclose(self) -> None:
        self.closed = True


class Hang:
    """A step that never answers (until the fetcher's deadline cancels it)."""


class Redirect(FakeResponse):
    def __init__(self, location: str | None, status: int = 302) -> None:
        super().__init__(status, {"Location": location} if location is not None else {}, [])


class ReadTimeout(Exception):
    """Named like a library timeout; the sorter looks at the name."""


class CurlError(Exception):
    """Pretends to come from curl_cffi (the sorter looks at the module name)."""

    def __init__(self, message: str = "failed", code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


CurlError.__module__ = "curl_cffi.requests.exceptions"

Step = FakeResponse | Hang | Exception


class FakeSession:
    def __init__(self, steps: list[Step]) -> None:
        self.steps = list(steps)
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.responses: list[FakeResponse] = []
        self.close_count = 0

    async def request(self, method: str, url: str, **kwargs: Any) -> Any:
        self.calls.append((method, url, kwargs))
        step = self.steps.pop(0) if self.steps else FakeResponse()
        if isinstance(step, Hang):
            await asyncio.sleep(30)
        if isinstance(step, Exception):
            raise step
        assert isinstance(step, FakeResponse)
        self.responses.append(step)
        return step

    async def close(self) -> None:
        self.close_count += 1


class Rig:
    def __init__(self, steps: list[Step], config: FetchConfig | None = None) -> None:
        self.session = FakeSession(steps)
        self.factory_calls = 0
        self.fetcher = CurlFetcher(
            Source.RUBISCORE,
            config or FetchConfig(),
            target_names=NAMES,
            session_factory=self._factory,
            clock=lambda: CLOCK_TIME,
        )

    def _factory(self) -> FakeSession:
        self.factory_calls += 1
        return self.session

    def get(self, url: str = URL, headers: dict[str, str] | None = None) -> Any:
        return self.fetcher.fetch(FetchRequest(Source.RUBISCORE, url, headers or {}))


def fail_with(
    steps: list[Step], config: FetchConfig | None = None, url: str = URL
) -> tuple[Rig, Exception]:
    rig = Rig(steps, config)

    async def scenario() -> Exception:
        try:
            await rig.get(url)
        except Exception as exc:
            return exc
        finally:
            await rig.fetcher.aclose()
        raise AssertionError("the fetch should have failed")

    return rig, run(scenario())


# ---- success ---------------------------------------------------------------------------------


def test_200_returns_the_exact_bytes_and_only_allowlisted_headers() -> None:
    body_parts = [b'{"team":"Z\xc3\xbcrich"', b"}\r\n\x00\xff"]
    response = FakeResponse(
        200,
        {
            "Content-Type": "application/json; charset=utf-8",
            "Retry-After": "5",
            "ETag": '"abc"',
            "Last-Modified": "Mon, 30 Nov 2026 11:00:00 GMT",
            "Set-Cookie": "sid=SECRETCOOKIE000",
            "Server": "made-up",
            "X-Secret": "SECRETHEADER456",
        },
        body_parts,
    )
    rig = Rig([response])
    result = run(_fetch_and_close(rig))
    assert result.body == b"".join(body_parts)
    assert result.status == 200
    assert result.source is Source.RUBISCORE
    assert result.url == URL
    assert dict(result.headers) == {
        "content-type": "application/json; charset=utf-8",
        "retry-after": "5",
        "etag": '"abc"',
        "last-modified": "Mon, 30 Nov 2026 11:00:00 GMT",
    }
    assert result.fetched_at == CLOCK_TIME and result.fetched_at.tzinfo is not None
    assert isinstance(result.elapsed_ms, int) and result.elapsed_ms >= 0
    assert result.redirects == 0
    assert response.closed


async def _fetch_and_close(rig: Rig) -> Any:
    try:
        return await rig.get()
    finally:
        await rig.fetcher.aclose()


def test_the_request_to_the_library_is_a_stream_get_without_library_redirects() -> None:
    config = FetchConfig(timeout_seconds=12.0, connect_timeout_seconds=3.0)
    rig = Rig([FakeResponse()], config)

    async def scenario() -> None:
        try:
            await rig.get(
                headers={"Accept": "application/json", "User-Agent": "x", "Sec-Fetch-Mode": "cors"}
            )
        finally:
            await rig.fetcher.aclose()

    run(scenario())
    [(method, url, kwargs)] = rig.session.calls
    assert method == "GET" and url == URL
    assert kwargs["headers"] == {"accept": "application/json"}
    assert kwargs["impersonate"] == "chrome146" == rig.fetcher.impersonation_target
    assert kwargs["allow_redirects"] is False
    assert kwargs["stream"] is True
    assert kwargs["timeout"] == (3.0, 12.0)


def test_204_with_an_empty_body_is_a_success() -> None:
    rig = Rig([FakeResponse(204, {}, [])])
    result = run(_fetch_and_close(rig))
    assert result.status == 204 and result.body == b"" and dict(result.headers) == {}


def test_a_204_body_is_never_read() -> None:
    response = FakeResponse(204, {}, [b"should not be read"])
    run(_fetch_and_close(Rig([response])))
    assert response.chunks_read == 0 and response.closed


def test_an_empty_200_body_is_a_success_too() -> None:
    result = run(_fetch_and_close(Rig([FakeResponse(200, {}, [])])))
    assert result.status == 200 and result.body == b""


# ---- status mapping --------------------------------------------------------------------------


def test_403_is_a_block_and_the_response_is_closed() -> None:
    rig, error = fail_with([FakeResponse(403, {}, [b"<html>blocked</html>"])])
    assert isinstance(error, SourceBlockedError)
    assert error.status == 403 and error.retry_after_seconds is None
    assert error.source is Source.RUBISCORE
    assert rig.session.responses[0].closed
    assert rig.session.responses[0].chunks_read == 0


def test_429_is_a_block_and_carries_retry_after() -> None:
    _, error = fail_with([FakeResponse(429, {"Retry-After": "90"})])
    assert isinstance(error, SourceBlockedError)
    assert error.status == 429 and error.retry_after_seconds == 90.0


@pytest.mark.parametrize("status", [500, 502, 503])
def test_5xx_is_unavailable_and_retryable(status: int) -> None:
    _, error = fail_with([FakeResponse(status)])
    assert isinstance(error, SourceUnavailableError)
    assert error.retryable is True and error.status == status


@pytest.mark.parametrize("status", [400, 401, 404, 410, 304, 300])
def test_other_statuses_are_http_status_errors(status: int) -> None:
    _, error = fail_with([FakeResponse(status)])
    assert isinstance(error, SourceHttpStatusError)
    assert error.status == status


def test_errors_never_hold_headers_cookies_body_or_the_url() -> None:
    secrets = ["SECRETCOOKIE000", "SECRETHEADER456", "SECRETBODY789", "SECRETVALUE123"]
    for status in (403, 429, 500, 404):
        response = FakeResponse(
            status,
            {"Set-Cookie": "sid=SECRETCOOKIE000", "X-Secret": "SECRETHEADER456", "Location": "/x"},
            [b'{"secret":"SECRETBODY789"}'],
        )
        _, error = fail_with([response])
        text = f"{error!s} {error!r} {getattr(error, 'args', '')}"
        assert not any(secret in text for secret in secrets), status


# ---- timeouts and connection problems --------------------------------------------------------


def test_the_overall_deadline_turns_a_hanging_request_into_a_timeout_error() -> None:
    config = FetchConfig(timeout_seconds=0.2, connect_timeout_seconds=0.1)
    _, error = fail_with([Hang()], config)
    assert isinstance(error, SourceTimeoutError)
    assert "0.2" in error.message


def test_the_deadline_also_covers_a_slow_body_and_the_response_is_closed() -> None:
    config = FetchConfig(timeout_seconds=0.2, connect_timeout_seconds=0.1)
    slow = FakeResponse(200, {}, [b"late"], slow_body=True)
    rig, error = fail_with([slow], config)
    assert isinstance(error, SourceTimeoutError)
    assert slow.closed and rig.session.close_count == 1


@pytest.mark.parametrize("exc", [ReadTimeout("slow"), CurlError("t", code=28), TimeoutError()])
def test_a_timeout_from_the_library_is_a_timeout_error(exc: Exception) -> None:
    _, error = fail_with([exc])
    assert isinstance(error, SourceTimeoutError)


@pytest.mark.parametrize(
    "exc",
    [
        CurlError("Could not resolve host: api.example.invalid", code=6),
        CurlError("Failed to connect", code=7),
        CurlError("SSL connect error", code=35),
        ConnectionRefusedError("refused"),
    ],
)
def test_connection_dns_and_tls_failures_are_unavailable_and_retryable(exc: Exception) -> None:
    _, error = fail_with([exc])
    assert isinstance(error, SourceUnavailableError)
    assert error.retryable is True and error.status is None
    assert "api.example.invalid" not in str(error)  # the library's text is not copied


def test_an_unknown_exception_is_not_swallowed() -> None:
    _, error = fail_with([RuntimeError("a bug, not a network problem")])
    assert type(error) is RuntimeError


# ---- redirects -------------------------------------------------------------------------------


def test_a_same_host_redirect_is_followed() -> None:
    first = Redirect("/v1/final?x=1")
    second = FakeResponse(200, {"Content-Type": "text/plain"}, [b"final"])
    rig = Rig([first, second])
    result = run(_fetch_and_close(rig))
    assert result.body == b"final" and result.redirects == 1
    assert result.url == "https://api.example.invalid/v1/final?x=1"
    assert [call[1] for call in rig.session.calls] == [URL, result.url]
    assert first.closed and second.closed


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_every_redirect_status_is_followed(status: int) -> None:
    rig = Rig([Redirect("https://API.example.invalid/next", status), FakeResponse()])
    assert run(_fetch_and_close(rig)).status == 200


def test_a_redirect_to_another_host_is_an_error_and_is_not_followed() -> None:
    rig, error = fail_with([Redirect("https://other.example.invalid/x?token=SECRET2"), Hang()])
    assert isinstance(error, SourceHttpStatusError)
    assert error.status == 302 and "another host" in error.message
    assert "other.example.invalid" not in str(error) and "SECRET2" not in str(error)
    assert len(rig.session.calls) == 1
    assert rig.session.responses[0].closed


def test_a_host_that_only_starts_like_ours_is_another_host() -> None:
    _, error = fail_with([Redirect("https://api.example.invalid.evil.invalid/x")])
    assert isinstance(error, SourceHttpStatusError) and "another host" in error.message


def test_three_redirects_are_allowed_and_a_fourth_is_too_many() -> None:
    allowed: list[Step] = [Redirect(f"/hop{n}") for n in range(3)]
    allowed.append(FakeResponse())
    result = run(_fetch_and_close(Rig(allowed)))
    assert result.redirects == 3
    rig, error = fail_with([Redirect(f"/hop{n}") for n in range(10)])
    assert isinstance(error, SourceHttpStatusError)
    assert "more than 3 redirects" in error.message and error.status == 302
    assert len(rig.session.calls) == 4
    assert all(response.closed for response in rig.session.responses)


def test_the_redirect_limit_is_a_setting() -> None:
    none_allowed = FetchConfig(max_redirects=0)
    _, error = fail_with([Redirect("/x")], none_allowed)
    assert isinstance(error, SourceHttpStatusError) and "more than 0 redirects" in error.message
    five = FetchConfig(max_redirects=5)
    steps: list[Step] = [Redirect(f"/hop{n}") for n in range(5)]
    steps.append(FakeResponse())
    assert run(_fetch_and_close(Rig(steps, five))).redirects == 5


def test_a_redirect_without_a_usable_location_is_an_error() -> None:
    for location in (None, "", "javascript:alert(1)"):
        _, error = fail_with([Redirect(location)])
        assert isinstance(error, SourceHttpStatusError)
        assert "without a usable Location" in error.message


def test_a_downgrade_from_https_to_http_is_refused() -> None:
    _, error = fail_with([Redirect("http://api.example.invalid/x")])
    assert isinstance(error, SourceHttpStatusError) and "https to http" in error.message


# ---- response size ---------------------------------------------------------------------------


def test_a_body_over_the_limit_is_aborted_and_later_chunks_are_never_read() -> None:
    config = FetchConfig(max_response_bytes=1000)
    big = FakeResponse(200, {}, [b"a" * 600, b"b" * 600, b"c" * 600])
    rig, error = fail_with([big], config)
    assert isinstance(error, SourceFormatError)
    assert "1000 bytes" in error.message
    assert big.chunks_read == 2 and big.closed  # the second chunk was read, then dropped
    assert rig.session.close_count == 1


def test_a_declared_size_over_the_limit_aborts_before_reading_anything() -> None:
    config = FetchConfig(max_response_bytes=1000)
    big = FakeResponse(200, {"Content-Length": "5000"}, [b"a" * 10])
    _, error = fail_with([big], config)
    assert isinstance(error, SourceFormatError)
    assert big.chunks_read == 0 and big.closed


def test_a_declared_size_is_not_trusted_with_a_content_encoding() -> None:
    config = FetchConfig(max_response_bytes=1000)
    response = FakeResponse(200, {"Content-Length": "5000", "Content-Encoding": "gzip"}, [b"ok"])
    assert run(_fetch_and_close(Rig([response], config))).body == b"ok"


def test_a_body_of_exactly_the_limit_is_accepted() -> None:
    config = FetchConfig(max_response_bytes=1000)
    exact = FakeResponse(200, {"Content-Length": "1000"}, [b"x" * 400, b"y" * 600])
    assert len(run(_fetch_and_close(Rig([exact], config))).body) == 1000


# ---- request checks --------------------------------------------------------------------------


def test_a_cookie_header_is_refused_before_anything_is_sent() -> None:
    rig = Rig([FakeResponse()])

    async def scenario() -> None:
        try:
            await rig.get(headers={"Accept": "*/*", "Cookie": "sid=SECRETCOOKIE000"})
        finally:
            await rig.fetcher.aclose()

    with pytest.raises(ForbiddenHeaderError) as info:
        run(scenario())
    assert "SECRETCOOKIE000" not in str(info.value)
    assert rig.session.calls == [] and rig.factory_calls == 0


def test_a_request_for_another_source_is_refused() -> None:
    rig = Rig([FakeResponse()])

    async def scenario() -> None:
        try:
            await rig.fetcher.fetch(FetchRequest(Source.FLASHSCORE, URL))
        finally:
            await rig.fetcher.aclose()

    with pytest.raises(ValueError, match="rubiscore"):
        run(scenario())
    assert rig.session.calls == []


def test_the_impersonation_setting_is_checked_when_the_fetcher_is_built() -> None:
    chosen = CurlFetcher(Source.RUBISCORE, FetchConfig(impersonate="safari260"), target_names=NAMES)
    assert chosen.impersonation_target == "safari260"
    with pytest.raises(ImpersonationError):
        CurlFetcher(Source.RUBISCORE, FetchConfig(impersonate="chrome999"), target_names=NAMES)
    with pytest.raises(ImpersonationError):
        CurlFetcher(Source.RUBISCORE, target_names={"safari260"})


def test_a_fetcher_has_the_fetcher_shape() -> None:
    fetcher: Fetcher = CurlFetcher(Source.RUBISCORE, target_names=NAMES)
    assert callable(fetcher.fetch) and callable(fetcher.aclose)


# ---- session reuse and closing ---------------------------------------------------------------


def test_one_session_is_created_lazily_reused_and_closed_once() -> None:
    rig = Rig([FakeResponse(), FakeResponse(), FakeResponse()])
    assert rig.factory_calls == 0

    async def scenario() -> None:
        await rig.get()
        await rig.get()
        await rig.get()
        assert rig.factory_calls == 1 and rig.session.close_count == 0
        await rig.fetcher.aclose()
        await rig.fetcher.aclose()

    run(scenario())
    assert rig.factory_calls == 1 and rig.session.close_count == 1
    assert rig.fetcher.closed


def test_closing_a_fetcher_that_never_fetched_creates_no_session() -> None:
    rig = Rig([])
    run(rig.fetcher.aclose())
    assert rig.factory_calls == 0 and rig.session.close_count == 0


def test_a_closed_fetcher_refuses_to_fetch() -> None:
    rig = Rig([FakeResponse()])

    async def scenario() -> None:
        await rig.fetcher.aclose()
        await rig.get()

    with pytest.raises(RuntimeError, match="closed"):
        run(scenario())
    assert rig.session.calls == []


def test_the_async_context_manager_closes_the_session_even_after_an_error() -> None:
    rig = Rig([FakeResponse(403)])

    async def scenario() -> None:
        async with rig.fetcher:
            await rig.get()

    with pytest.raises(SourceBlockedError):
        run(scenario())
    assert rig.session.close_count == 1 and rig.fetcher.closed


def test_a_failed_fetch_keeps_the_session_for_the_next_one() -> None:
    rig = Rig([FakeResponse(503), FakeResponse(200, {}, [b"fine"])])

    async def scenario() -> Any:
        with contextlib.suppress(SourceUnavailableError):
            await rig.get()
        result = await rig.get()
        await rig.fetcher.aclose()
        return result

    assert run(scenario()).body == b"fine"
    assert rig.factory_calls == 1


def test_parallel_first_fetches_still_create_one_session() -> None:
    rig = Rig([FakeResponse(), FakeResponse(), FakeResponse()])

    async def scenario() -> None:
        await asyncio.gather(rig.get(), rig.get(), rig.get())
        await rig.fetcher.aclose()

    run(scenario())
    assert rig.factory_calls == 1 and len(rig.session.calls) == 3


# ---- logging ---------------------------------------------------------------------------------

SECRETS = ["SECRETVALUE123", "SECRETHEADER456", "SECRETBODY789", "SECRETCOOKIE000"]


def test_a_success_log_has_only_safe_fields() -> None:
    response = FakeResponse(
        200,
        {"Set-Cookie": "sid=SECRETCOOKIE000", "Content-Type": "application/json"},
        [b'{"secret":"SECRETBODY789"}'],
    )
    rig = Rig([response])

    async def scenario() -> None:
        try:
            await rig.get(headers={"X-Demo-Key": "SECRETHEADER456"})
        finally:
            await rig.fetcher.aclose()

    with capture_logs() as logs:
        run(scenario())
    [entry] = [e for e in logs if e["event"] == "fetch"]
    assert entry["source"] == "rubiscore"
    assert entry["host"] == "api.example.invalid"
    assert entry["path"] == "/v1/live"
    assert entry["query_keys"] == ["token", "league"]
    assert entry["status"] == 200 and entry["bytes"] == len(b'{"secret":"SECRETBODY789"}')
    assert isinstance(entry["elapsed_ms"], int)
    assert entry["outcome"] == "ok"
    dump = json.dumps(logs, default=str)
    assert not any(secret in dump for secret in SECRETS)


@pytest.mark.parametrize("status", [403, 429, 500, 404])
def test_a_failure_log_has_only_safe_fields(status: int) -> None:
    response = FakeResponse(
        status,
        {"Set-Cookie": "sid=SECRETCOOKIE000", "Retry-After": "7"},
        [b'{"secret":"SECRETBODY789"}'],
    )
    with capture_logs() as logs:
        fail_with([response])
    [entry] = [e for e in logs if e["event"] == "fetch_failed"]
    assert entry["status"] == status and entry["host"] == "api.example.invalid"
    assert entry["query_keys"] == ["token", "league"]
    assert entry["log_level"] == "warning"
    dump = json.dumps(logs, default=str)
    assert not any(secret in dump for secret in SECRETS)


def test_a_timeout_and_a_connection_failure_are_logged_without_the_library_text() -> None:
    with capture_logs() as logs:
        fail_with([ReadTimeout("SECRETVALUE123 timed out")])
        fail_with([CurlError("cannot connect to api.example.invalid SECRETVALUE123", code=7)])
    outcomes = [e["outcome"] for e in logs if e["event"] == "fetch_failed"]
    assert outcomes == ["SourceTimeoutError", "SourceUnavailableError"]
    assert "SECRETVALUE123" not in json.dumps(logs, default=str)
