"""`CurlFetcher` with the REAL curl_cffi against a local test server (127.0.0.1 only, no internet).

The server is the standard library's. Every test is skipped, with a reason, when the installed
curl_cffi cannot list a chrome impersonation target. If one of these fails on the owner's machine,
that is real information about curl_cffi 0.17.0 (docs/BUILD_LOG.md, build 13), not a reason to
weaken the test.
"""

import asyncio
import json
import socket
import threading
from collections.abc import Coroutine, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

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
    FetchRequest,
    ForbiddenHeaderError,
    ImpersonationError,
    installed_impersonation_names,
    pick_impersonation_target,
)

EXACT_BODY = b'{"team":"Z\xc3\xbcrich"}\r\n\x00\xff'
BIG_BODY = b"x" * 100_000
COOKIE_SECRET = "SECRETCOOKIE000"


def run[T](coroutine: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coroutine, loop_factory=asyncio.SelectorEventLoop)


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.seen: list[tuple[str, dict[str, str]]] = []
        self.release = threading.Event()  # lets a deliberately slow answer finish at teardown

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"


class _Handler(BaseHTTPRequestHandler):
    server: LocalServer

    def do_GET(self) -> None:
        self.server.seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
        try:
            self._route(urlsplit(self.path).path)
        except OSError:
            return  # the client went away (a timeout test): nothing to do

    def _route(self, path: str) -> None:
        if path == "/ok":
            self._reply(200, EXACT_BODY, {"Content-Type": "application/json"})
        elif path == "/204":
            self.send_response(204)
            self.end_headers()
        elif path == "/403":
            self._reply(403, b"<html>blocked</html>", {"Content-Type": "text/html"})
        elif path == "/429":
            self._reply(429, b"slow down", {"Retry-After": "42"})
        elif path == "/500":
            self._reply(500, b"oops", {})
        elif path == "/404":
            self._reply(404, b"nothing here", {})
        elif path == "/slow":
            self.server.release.wait(15)
            self._reply(200, b"late", {})
        elif path == "/big":
            self._reply(200, BIG_BODY, {"Content-Type": "application/octet-stream"})
        elif path == "/big-no-length":  # HTTP/1.0: the body ends when the connection closes
            self.send_response(200)
            self.end_headers()
            self.wfile.write(BIG_BODY)
        elif path == "/same":
            self._redirect(302, "/ok")
        elif path == "/cross":
            self._redirect(302, f"http://localhost:{self.server.port}/ok")
        elif path == "/loop":
            self._redirect(302, "/loop")
        elif path.startswith("/chain/"):
            left = int(path.rsplit("/", 1)[1])
            self._redirect(301, f"/chain/{left - 1}" if left > 0 else "/ok")
        elif path == "/cookie":
            self._reply(200, b"{}", {"Set-Cookie": f"sid={COOKIE_SECRET}; Path=/"})
        else:
            self._reply(404, b"unknown test path", {})

    def _redirect(self, status: int, location: str) -> None:
        self._reply(status, b"", {"Location": location})

    def _reply(self, status: int, body: bytes, headers: dict[str, str]) -> None:
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture
def server() -> Iterator[LocalServer]:
    local = LocalServer()
    thread = threading.Thread(target=local.serve_forever, daemon=True)
    thread.start()
    yield local
    local.release.set()
    local.shutdown()
    local.server_close()
    thread.join(timeout=5)


@pytest.fixture(scope="module")
def target_names() -> frozenset[str]:
    try:
        names = installed_impersonation_names()
        pick_impersonation_target(names)
    except ImpersonationError as exc:
        pytest.skip(f"the installed curl_cffi did not list a chrome target: {exc}")
    return names


def limited(max_bytes: int) -> FetchConfig:
    return FetchConfig(
        timeout_seconds=10.0, connect_timeout_seconds=5.0, max_response_bytes=max_bytes
    )


def fetch_once(
    names: frozenset[str],
    url: str,
    config: FetchConfig | None = None,
    headers: dict[str, str] | None = None,
) -> Any:
    async def scenario() -> Any:
        async with CurlFetcher(
            Source.RUBISCORE,
            config or FetchConfig(timeout_seconds=10.0, connect_timeout_seconds=5.0),
            target_names=names,
        ) as fetcher:
            return await fetcher.fetch(FetchRequest(Source.RUBISCORE, url, headers or {}))

    return run(scenario())


def error_of(names: frozenset[str], url: str, config: FetchConfig | None = None) -> Exception:
    try:
        fetch_once(names, url, config)
    except Exception as exc:
        return exc
    raise AssertionError("the fetch should have failed")


def test_200_returns_the_exact_bytes_and_the_allowlisted_headers(
    server: LocalServer, target_names: frozenset[str]
) -> None:
    result = fetch_once(target_names, server.url("/ok?league=demo"))
    assert result.status == 200 and result.body == EXACT_BODY
    assert result.url == server.url("/ok?league=demo")
    assert result.headers["content-type"].startswith("application/json")
    assert set(result.headers) <= {"content-type", "retry-after", "etag", "last-modified"}
    assert result.fetched_at.tzinfo is not None and result.elapsed_ms >= 0


def test_the_cleaned_headers_are_sent_and_a_custom_header_arrives(
    server: LocalServer, target_names: frozenset[str]
) -> None:
    fetch_once(
        target_names,
        server.url("/ok"),
        headers={"X-Demo": "kept", "Accept": "application/json", "Host": "ignored.invalid"},
    )
    [(_, seen)] = server.seen
    assert seen["x-demo"] == "kept"
    assert seen["accept"] == "application/json"
    assert seen["host"].startswith("127.0.0.1")


def test_a_cookie_header_is_refused_and_nothing_reaches_the_server(
    server: LocalServer, target_names: frozenset[str]
) -> None:
    with pytest.raises(ForbiddenHeaderError):
        fetch_once(target_names, server.url("/ok"), headers={"Cookie": "sid=x"})
    assert server.seen == []


def test_204_is_a_success_with_an_empty_body(
    server: LocalServer, target_names: frozenset[str]
) -> None:
    result = fetch_once(target_names, server.url("/204"))
    assert result.status == 204 and result.body == b""


def test_403_is_a_block(server: LocalServer, target_names: frozenset[str]) -> None:
    error = error_of(target_names, server.url("/403"))
    assert isinstance(error, SourceBlockedError) and error.status == 403
    assert "blocked</html>" not in str(error)


def test_429_is_a_block_with_retry_after(server: LocalServer, target_names: frozenset[str]) -> None:
    error = error_of(target_names, server.url("/429"))
    assert isinstance(error, SourceBlockedError)
    assert error.status == 429 and error.retry_after_seconds == 42.0


def test_500_is_unavailable_and_retryable(
    server: LocalServer, target_names: frozenset[str]
) -> None:
    error = error_of(target_names, server.url("/500"))
    assert isinstance(error, SourceUnavailableError)
    assert error.retryable is True and error.status == 500


def test_404_is_an_http_status_error(server: LocalServer, target_names: frozenset[str]) -> None:
    error = error_of(target_names, server.url("/404"))
    assert isinstance(error, SourceHttpStatusError) and error.status == 404


def test_a_slow_server_ends_in_a_timeout_error(
    server: LocalServer, target_names: frozenset[str]
) -> None:
    config = FetchConfig(timeout_seconds=1.0, connect_timeout_seconds=1.0)
    error = error_of(target_names, server.url("/slow"), config)
    assert isinstance(error, SourceTimeoutError)


def test_a_refused_connection_is_unavailable_and_retryable(target_names: frozenset[str]) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    # The port is free again now, so nothing listens on it.
    error = error_of(target_names, f"http://127.0.0.1:{port}/ok")
    assert isinstance(error, SourceUnavailableError)
    assert error.retryable is True and error.status is None
    assert str(port) not in str(error)


def test_a_same_host_redirect_is_followed(
    server: LocalServer, target_names: frozenset[str]
) -> None:
    result = fetch_once(target_names, server.url("/same"))
    assert result.status == 200 and result.body == EXACT_BODY and result.redirects == 1
    assert result.url == server.url("/ok")
    assert [path for path, _ in server.seen] == ["/same", "/ok"]


def test_a_redirect_to_another_host_is_an_error_and_is_not_followed(
    server: LocalServer, target_names: frozenset[str]
) -> None:
    error = error_of(target_names, server.url("/cross"))
    assert isinstance(error, SourceHttpStatusError)
    assert error.status == 302 and "another host" in error.message
    assert [path for path, _ in server.seen] == ["/cross"]


def test_too_many_redirects_is_an_error(server: LocalServer, target_names: frozenset[str]) -> None:
    error = error_of(target_names, server.url("/loop"))
    assert isinstance(error, SourceHttpStatusError)
    assert "more than 3 redirects" in error.message
    assert len(server.seen) == 4  # the first request and three followed redirects


def test_exactly_the_allowed_number_of_redirects_works(
    server: LocalServer, target_names: frozenset[str]
) -> None:
    result = fetch_once(target_names, server.url("/chain/2"))
    assert result.status == 200 and result.redirects == 3


def test_an_oversized_body_with_a_declared_length_is_refused(
    server: LocalServer, target_names: frozenset[str]
) -> None:
    config = limited(2048)
    error = error_of(target_names, server.url("/big"), config)
    assert isinstance(error, SourceFormatError) and "2048 bytes" in error.message


def test_an_oversized_body_without_a_length_is_cut_off_while_streaming(
    server: LocalServer, target_names: frozenset[str]
) -> None:
    config = limited(2048)
    error = error_of(target_names, server.url("/big-no-length"), config)
    assert isinstance(error, SourceFormatError) and "2048 bytes" in error.message


def test_a_body_under_the_limit_is_accepted_in_full(
    server: LocalServer, target_names: frozenset[str]
) -> None:
    config = limited(200_000)
    result = fetch_once(target_names, server.url("/big"), config)
    assert result.body == BIG_BODY


def test_one_fetcher_serves_many_requests_and_a_failure_does_not_break_it(
    server: LocalServer, target_names: frozenset[str]
) -> None:
    async def scenario() -> list[int]:
        statuses: list[int] = []
        async with CurlFetcher(
            Source.RUBISCORE,
            FetchConfig(timeout_seconds=10.0, connect_timeout_seconds=5.0),
            target_names=target_names,
        ) as fetcher:
            for path in ("/ok", "/403", "/ok", "/204"):
                request = FetchRequest(Source.RUBISCORE, server.url(path))
                try:
                    statuses.append((await fetcher.fetch(request)).status)
                except SourceBlockedError:
                    statuses.append(403)
        return statuses

    assert run(scenario()) == [200, 403, 200, 204]


def test_a_set_cookie_header_is_not_returned_and_not_logged(
    server: LocalServer, target_names: frozenset[str]
) -> None:
    with capture_logs() as logs:
        result = fetch_once(target_names, server.url("/cookie?token=SECRETVALUE123"))
    assert "set-cookie" not in result.headers
    dump = json.dumps(logs, default=str) + repr(result)
    assert COOKIE_SECRET not in dump and "SECRETVALUE123" not in dump
    [entry] = [e for e in logs if e["event"] == "fetch"]
    assert entry["query_keys"] == ["token"] and entry["path"] == "/cookie"
    assert entry["host"] == "127.0.0.1" and entry["status"] == 200


def test_the_impersonation_target_is_chosen_from_the_installed_list(
    target_names: frozenset[str],
) -> None:
    fetcher = CurlFetcher(Source.RUBISCORE, target_names=target_names)
    assert fetcher.impersonation_target == pick_impersonation_target(target_names)
    assert fetcher.impersonation_target in target_names
