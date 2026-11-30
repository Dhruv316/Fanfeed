"""The sampler against a local test HTTP server (standard library, 127.0.0.1 only, no internet).

The loop is driven with a fake clock and sleep, so nothing waits. The fetch function used here is
a small standard-library one (`http.client`, which never follows redirects). The real fetcher
(curl_cffi) has its own test at the end; it is skipped when curl_cffi cannot list its targets.
"""

import http.client
import socket
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from fanfeed.tools.samples.poll_cmd import (
    PollDeps,
    PollOptions,
    PollResult,
    exclusive_write,
    run_poll,
)
from fanfeed.tools.samples.poll_fetch import (
    FetchError,
    FetchRequest,
    FetchResponse,
    ResolvedTarget,
    curl_fetch,
    installed_targets,
    newest_chrome,
)
from fanfeed.tools.samples.poll_request import PollRequest

START = datetime(2026, 11, 29, 10, 0, 0, tzinfo=UTC)
PATH = "/v1/matches?league=demo"


@dataclass
class Reply:
    status: int = 200
    body: bytes = b'{"made":"up"}'
    headers: dict[str, str] = field(default_factory=lambda: {"Content-Type": "application/json"})


class LocalServer(ThreadingHTTPServer):
    def __init__(self, replies: list[Reply]) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.replies = replies
        self.seen: list[tuple[str, dict[str, str]]] = []

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class _Handler(BaseHTTPRequestHandler):
    server: LocalServer

    def do_GET(self) -> None:
        self.server.seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
        reply = self.server.replies.pop(0) if self.server.replies else Reply()
        self.send_response(reply.status)
        for name, value in reply.headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(reply.body)))
        self.end_headers()
        self.wfile.write(reply.body)

    def log_message(self, format: str, *args: object) -> None:
        return


class Servers:
    """Starts local servers and shuts them all down at the end of a test."""

    def __init__(self) -> None:
        self.started: list[tuple[LocalServer, threading.Thread]] = []

    def start(self, replies: list[Reply]) -> LocalServer:
        server = LocalServer(replies)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.started.append((server, thread))
        return server

    def close(self) -> None:
        for server, thread in self.started:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


@pytest.fixture
def servers() -> Iterator[Servers]:
    pool = Servers()
    yield pool
    pool.close()


def stdlib_fetch(request: FetchRequest) -> FetchResponse:
    """A stand-in for the real fetcher: plain http.client, no redirects, same result shape."""
    parts = urlsplit(request.url)
    path = parts.path + (f"?{parts.query}" if parts.query else "")
    connection = http.client.HTTPConnection(
        parts.hostname or "", parts.port, timeout=request.timeout_seconds
    )
    try:
        connection.request("GET", path, headers=dict(request.headers))
        response = connection.getresponse()
        body = response.read()
    except TimeoutError as exc:
        raise FetchError("timeout", "timed out") from exc
    except OSError as exc:
        raise FetchError("connection", f"{type(exc).__name__}") from exc
    finally:
        connection.close()
    return FetchResponse(
        status=response.status,
        content_type=response.getheader("Content-Type") or "",
        body=body,
        location=response.getheader("Location"),
        retry_after=response.getheader("Retry-After"),
    )


class Clock:
    def __init__(self) -> None:
        self.now = START
        self.sleeps: list[float] = []

    def clock(self) -> datetime:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += timedelta(seconds=seconds)


def poll(tmp_path: Path, base: str, *, duration: int) -> tuple[PollResult, Path, Clock]:
    clock = Clock()
    deps = PollDeps(
        clock=clock.clock,
        sleep=clock.sleep,
        fetch=stdlib_fetch,
        should_stop=lambda: False,
        list_targets=lambda: frozenset({"chrome146"}),
        write_file=exclusive_write,
    )
    request = PollRequest(
        source="flashscore",
        what="live_list",
        url=base + PATH,
        headers={"accept": "application/json", "x-demo-sign": "MADEUP-1"},
        removed_header_names=[],
        interval_seconds=60,
        duration_minutes=duration,
        impersonate=None,
    )
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    options = PollOptions(fixtures_dir=fixtures, duration_minutes=duration, match_note="")
    result = run_poll(request, ResolvedTarget("chrome146", "test"), options, deps)
    return result, fixtures / "flashscore", clock


def test_polls_against_the_server_save_the_exact_bytes(tmp_path: Path, servers: Servers) -> None:
    bodies = [b'{"team":"Z\xc3\xbcrich"}\r\n', b"a\r\nb\r\n", b"\xe2\x9a\xbd no newline"]
    server = servers.start([Reply(body=body) for body in bodies])
    result, directory, _clock = poll(tmp_path, server.base, duration=3)
    assert result.exit_code == 0 and result.stats.ok == 3
    saved = [(directory / n).read_bytes() for n in sorted(p.name for p in directory.glob("live*"))]
    assert saved == bodies
    # Only the one URL was asked for, once per poll, with the file's headers and no cookie.
    assert [path for path, _ in server.seen] == [PATH] * 3
    sent = server.seen[0][1]
    assert sent["x-demo-sign"] == "MADEUP-1" and sent["accept"] == "application/json"
    assert "cookie" not in sent and "authorization" not in sent


def test_three_429_answers_from_the_server_stop_the_run_after_saving_them(
    tmp_path: Path, servers: Servers
) -> None:
    reply = Reply(429, b"<html>Too many</html>", {"Content-Type": "text/html"})
    server = servers.start([reply, reply, reply, Reply()])
    result, directory, clock = poll(tmp_path, server.base, duration=120)
    assert result.exit_code == 1
    assert len(server.seen) == 3  # the 4th reply was never asked for
    assert len(list(directory.glob("live_list_poll_*.html"))) == 3
    assert clock.sleeps == [120.0, 240.0]


def test_a_captcha_page_from_the_server_is_saved_and_counted_as_a_block(
    tmp_path: Path, servers: Servers
) -> None:
    page = b"<html><div class='g-recaptcha'></div></html>"
    server = servers.start([Reply(200, page, {"Content-Type": "text/html"})])
    result, directory, _clock = poll(tmp_path, server.base, duration=2)
    assert result.stats.blocked == 1
    assert next(directory.glob("*.html")).read_bytes() == page


def test_a_redirect_to_another_host_is_not_followed(tmp_path: Path, servers: Servers) -> None:
    headers = {"Location": "http://other.invalid/elsewhere", "Content-Type": "text/html"}
    moved = Reply(302, b"", headers)
    server = servers.start([moved])
    result, _directory, _clock = poll(tmp_path, server.base, duration=2)
    assert result.stats.failed == 1
    assert [path for path, _ in server.seen] == [PATH, PATH]  # nothing else was requested


def test_a_closed_port_is_retried_and_ten_failures_stop_the_run(tmp_path: Path) -> None:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()  # nothing listens here any more
    result, directory, _clock = poll(tmp_path, f"http://127.0.0.1:{port}", duration=120)
    assert result.exit_code == 1
    assert result.stats.polls == 10 and result.stats.failed == 10
    assert [p for p in directory.iterdir() if not p.name.startswith("_")] == []


def test_server_errors_are_saved_and_the_run_recovers(tmp_path: Path, servers: Servers) -> None:
    down = Reply(503, b"maintenance", {"Content-Type": "text/plain"})
    server = servers.start([down, down, Reply()])
    result, directory, _clock = poll(tmp_path, server.base, duration=4)
    assert (result.stats.failed, result.stats.ok) == (2, 2)
    assert len(list(directory.glob("live_list_poll_*"))) == 4


def test_the_real_curl_cffi_fetcher_returns_the_bytes_and_does_not_follow_redirects(
    servers: Servers,
) -> None:
    targets = installed_targets()
    if targets is None or newest_chrome(targets) is None:
        pytest.skip("the installed curl_cffi did not list a chrome target")
    chosen = newest_chrome(targets) or ""
    body = b'{"team":"Z\xc3\xbcrich"}\r\n'
    moved = Reply(302, b"", {"Location": "http://other.invalid/x", "Content-Type": "text/html"})
    server = servers.start([Reply(body=body), moved])
    request = FetchRequest(server.base + PATH, {"accept": "application/json"}, chosen, 10.0)
    first = curl_fetch(request)
    assert first.status == 200 and first.body == body
    assert first.content_type.startswith("application/json")
    second = curl_fetch(request)
    assert second.status == 302 and second.location == "http://other.invalid/x"
    assert [path for path, _ in server.seen] == [PATH, PATH]
