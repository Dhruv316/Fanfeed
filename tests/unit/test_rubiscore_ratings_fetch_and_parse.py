"""HTTP 204, an empty body, a wrong content type and a blocked or challenge answer through
`fetch_and_parse` for the Rubiscore ratings parser (A15b step 2). Offline.

Every response here is MADE UP (a fetcher that answers a fixed status, body and header) and says
nothing about what Rubiscore really answers. The A06b contract (parsing.py) says: for ratings an
empty answer (HTTP 204, or a body with only whitespace) is a VALID EMPTY RESULT; a non-2xx answer
never reaches a parser; a body that is not what the parser expects is a `SourceFormatError`; the
parser never decides that an answer is a block (that verdict belongs to the fetch layer, which
the last group of tests runs through the registry's own `ResilientFetcher`). The real last poll
is used only as the body of the wrong-content-type case, so that the ONLY thing wrong is the
header.
"""

import socket
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import pytest

from fanfeed.config.settings import load_settings
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceFormatError,
    SourceHttpStatusError,
)
from fanfeed.sources.default_adapters import build_registry
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.fetch.status_mapping import error_for_status
from fanfeed.sources.fetch_and_parse import fetch_and_parse
from fanfeed.sources.records import SourceMatchRef
from fanfeed.sources.rubiscore.match_config import (
    RUBISCORE_MATCH_CONFIG,
    build_match_url,
)
from fanfeed.sources.rubiscore.ratings_parser import parse_player_ratings

SAMPLES: Final = Path(__file__).resolve().parents[1] / "fixtures" / "rubiscore"
LAST: Final = "match_detail_poll_20261129-183037.json"
MATCH_ID: Final = "10000167312"
FETCHED_AT: Final = datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC)  # MADE UP
SECRET: Final = "MADE-UP-SECRET-HEADER-4711"
CHALLENGE_PAGE: Final = b"<!DOCTYPE html><html><body>MADE UP challenge page</body></html>"


class Answering:
    """MADE UP fetcher: answers every request with this status, body and headers."""

    def __init__(self, status: int, body: bytes, headers: dict[str, str] | None = None) -> None:
        self.status = status
        self.body = body
        self.headers = headers if headers is not None else {"content-type": "application/json"}
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        return RawResponse(
            source=request.source,
            url=request.url,
            status=self.status,
            headers=self.headers,
            body=self.body,
            fetched_at=FETCHED_AT,
            elapsed_ms=1,
        )

    async def aclose(self) -> None:
        return None


class InstantClock:
    """MADE UP clock for the resilient stack: sleeping only moves the time, nothing waits."""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += max(seconds, 0.0)


def _request() -> FetchRequest:
    return FetchRequest(
        source=Source.RUBISCORE,
        url=build_match_url(MATCH_ID, RUBISCORE_MATCH_CONFIG),
        headers=RUBISCORE_MATCH_CONFIG.request_headers(),
        expect="json",
    )


def _last_poll() -> bytes:
    path = SAMPLES / LAST
    if not path.is_file():
        pytest.skip(f"real sample {LAST} is not in tests/fixtures/rubiscore")
    return path.read_bytes()


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    real_connect = socket.socket.connect

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a test reached for the network")

    def guarded_connect(self: socket.socket, address: Any, *args: Any, **kwargs: Any) -> Any:
        host = address[0] if isinstance(address, tuple) else address
        if host in ("127.0.0.1", "::1", "localhost"):
            return real_connect(self, address, *args, **kwargs)
        return refuse()

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


# ---- empty answers ------------------------------------------------------------------------------


async def test_http_204_is_a_valid_empty_result() -> None:
    fetcher = Answering(204, b"", headers={})
    result = await fetch_and_parse(fetcher, _request(), parse_player_ratings)
    assert result.records == ()
    assert result.skipped == 0
    assert result.warnings == ()
    assert result.source is Source.RUBISCORE
    assert result.fetched_at == FETCHED_AT
    assert fetcher.calls == 1


async def test_http_204_with_a_stray_body_is_still_the_empty_result() -> None:
    answering = Answering(204, b"MADE UP stray text")
    result = await fetch_and_parse(answering, _request(), parse_player_ratings)
    assert result.records == ()


@pytest.mark.parametrize("body", [b"", b"   ", b"\n", b" \r\n\t "])
async def test_an_empty_or_whitespace_body_is_a_valid_empty_result(body: bytes) -> None:
    result = await fetch_and_parse(Answering(200, body), _request(), parse_player_ratings)
    assert result.records == ()
    assert result.skipped == 0
    assert result.warnings == ()


async def test_an_empty_body_with_a_wrong_content_type_is_still_empty() -> None:
    """An answer with nothing in it is judged before its header (A06b table)."""
    answering = Answering(200, b"", {"content-type": "image/png"})
    result = await fetch_and_parse(answering, _request(), parse_player_ratings)
    assert result.records == ()


# ---- content type -------------------------------------------------------------------------------


@pytest.mark.parametrize("content_type", ["image/png", "text/html", "text/html; charset=utf-8"])
async def test_a_wrong_content_type_is_the_changed_format_error(content_type: str) -> None:
    headers = {"Content-Type": content_type, "x-made-up": SECRET}
    with pytest.raises(SourceFormatError) as caught:
        await fetch_and_parse(
            Answering(200, _last_poll(), headers), _request(), parse_player_ratings
        )
    assert type(caught.value) is SourceFormatError
    assert "content type" in str(caught.value)
    assert content_type not in str(caught.value)
    assert SECRET not in str(caught.value)


@pytest.mark.parametrize(
    "content_type", ["application/json", "application/json; charset=utf-8", "APPLICATION/JSON"]
)
async def test_a_json_content_type_is_accepted_in_any_case_with_parameters(
    content_type: str,
) -> None:
    answering = Answering(200, _last_poll(), {"content-type": content_type})
    result = await fetch_and_parse(answering, _request(), parse_player_ratings)
    assert len(result.records) > 0


async def test_a_missing_or_empty_content_type_header_is_accepted() -> None:
    body = _last_poll()
    for headers in ({}, {"content-type": ""}, {"content-type": " ; charset=utf-8"}):
        result = await fetch_and_parse(
            Answering(200, body, headers), _request(), parse_player_ratings
        )
        assert len(result.records) > 0


# ---- bad bodies and bad statuses ----------------------------------------------------------------


async def test_a_made_up_json_body_that_is_not_an_answer_is_the_changed_format_error() -> None:
    with pytest.raises(SourceFormatError):
        await fetch_and_parse(Answering(200, b'{"made": "up"}'), _request(), parse_player_ratings)


@pytest.mark.parametrize("status", [301, 403, 404, 429, 500, 503])
async def test_a_non_2xx_answer_never_reaches_the_parser(status: int) -> None:
    with pytest.raises(SourceHttpStatusError) as caught:
        await fetch_and_parse(Answering(status, b""), _request(), parse_player_ratings)
    assert caught.value.status == status


# ---- blocked or challenge answers ---------------------------------------------------------------


async def test_the_parser_alone_calls_a_challenge_page_a_changed_format_never_a_block() -> None:
    """With a plain fetcher the page reaches the parser. The parser never decides that a page is
    a block (and never works around one, D12): it is the changed-format error, with no body text."""
    headers = {"content-type": "application/json"}
    with pytest.raises(SourceFormatError) as caught:
        await fetch_and_parse(
            Answering(200, CHALLENGE_PAGE, headers), _request(), parse_player_ratings
        )
    assert type(caught.value) is SourceFormatError
    assert "challenge" not in str(caught.value)


async def test_a_challenge_page_with_an_html_type_is_a_wrong_content_type_for_the_parser() -> None:
    headers = {"content-type": "text/html; charset=utf-8"}
    with pytest.raises(SourceFormatError):
        await fetch_and_parse(
            Answering(200, CHALLENGE_PAGE, headers), _request(), parse_player_ratings
        )


def _stack(status: int, body: bytes, headers: dict[str, str] | None) -> tuple[Any, Answering]:
    """The registry's own Rubiscore adapter on a real `ResilientFetcher` whose inner fetcher is
    a MADE UP one: the block verdict comes from the fetch layer (A06a-2), as in production."""
    inner = Answering(status, body, headers)
    inners: dict[Source, Any] = {source: Answering(500, b"") for source in Source}
    inners[Source.RUBISCORE] = inner
    registry = build_registry(load_settings({}), inners, clock=InstantClock())
    return registry, inner


async def test_through_the_resilient_fetcher_a_challenge_page_is_a_suspected_block() -> None:
    registry, inner = _stack(200, CHALLENGE_PAGE, {"content-type": "text/html"})
    try:
        adapter = registry.ratings(Source.RUBISCORE)
        ref = SourceMatchRef(source=Source.RUBISCORE, match_id=MATCH_ID)
        with pytest.raises(SourceBlockedError) as caught:
            await adapter.fetch_ratings(ref)
    finally:
        await registry.aclose()
    assert type(caught.value) is SourceBlockedError
    assert "MADE UP challenge page" not in str(caught.value)
    assert inner.calls >= 1


class RaisingStatus:
    """MADE UP inner fetcher that behaves as the real client does for a non-2xx answer: it raises
    the typed error the project's own status mapping gives for that status (A06a)."""

    def __init__(self, status: int) -> None:
        self.status = status
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        error = error_for_status(request.source, self.status, None, FETCHED_AT)
        assert error is not None
        raise error

    async def aclose(self) -> None:
        return None


async def test_through_the_resilient_fetcher_http_403_is_a_blocked_error() -> None:
    inner = RaisingStatus(403)
    inners: dict[Source, Any] = {source: Answering(500, b"") for source in Source}
    inners[Source.RUBISCORE] = inner
    registry = build_registry(load_settings({}), inners, clock=InstantClock())
    try:
        adapter = registry.ratings(Source.RUBISCORE)
        ref = SourceMatchRef(source=Source.RUBISCORE, match_id=MATCH_ID)
        with pytest.raises(SourceBlockedError) as caught:
            await adapter.fetch_ratings(ref)
    finally:
        await registry.aclose()
    assert type(caught.value) is SourceBlockedError
    assert caught.value.status == 403
    assert inner.calls >= 1


async def test_through_the_resilient_fetcher_204_is_a_valid_empty_result() -> None:
    registry, inner = _stack(204, b"", {})
    try:
        adapter = registry.ratings(Source.RUBISCORE)
        ref = SourceMatchRef(source=Source.RUBISCORE, match_id=MATCH_ID)
        result = await adapter.fetch_ratings(ref)
    finally:
        await registry.aclose()
    assert result.records == ()
    assert inner.calls == 1


async def test_through_the_resilient_fetcher_an_empty_200_body_is_stopped_by_the_fetch_layer() -> (
    None
):
    """DOCUMENTED, not a parser rule: the fetch layer (A06a-2 `check_response`) refuses an empty
    200 body where JSON was expected as the changed-format error, before the parser sees it. The
    valid empty result of the parser therefore shows up in production only for HTTP 204."""
    registry, _ = _stack(200, b"", {"content-type": "application/json"})
    try:
        adapter = registry.ratings(Source.RUBISCORE)
        ref = SourceMatchRef(source=Source.RUBISCORE, match_id=MATCH_ID)
        with pytest.raises(SourceFormatError):
            await adapter.fetch_ratings(ref)
    finally:
        await registry.aclose()
