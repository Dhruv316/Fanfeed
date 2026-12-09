"""HTTP 204, an empty body and a wrong content type through `fetch_and_parse` for the Flashscore
events parser (A13c step 2). Offline.

Every response here is MADE UP (a fetcher that answers a fixed status, body and header) and says
nothing about what Flashscore really answers. The A06b contract (parsing.py) says: for match
detail an empty answer (HTTP 204, or a body with only whitespace) is a VALID EMPTY RESULT; a
non-2xx answer never reaches a parser; a body that is not what the parser expects is a
`SourceFormatError`. The real finished sample is used only as the body of the wrong-content-type
case, so that the ONLY thing wrong is the header.
"""

import socket
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, Final

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError, SourceHttpStatusError
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.fetch_and_parse import fetch_and_parse
from fanfeed.sources.flashscore.events_parser import parse_match_events
from fanfeed.sources.flashscore.incidents_config import (
    FLASHSCORE_INCIDENTS_CONFIG,
    build_incidents_url,
)

SAMPLES: Final = Path(__file__).resolve().parents[1] / "fixtures" / "flashscore"
FINISHED: Final = "lineups_finished_20261207-105333.json"
FETCHED_AT: Final = datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC)  # MADE UP
SECRET: Final = "MADE-UP-SECRET-HEADER-4711"
PARSE: Final = partial(
    parse_match_events, match_id="tUkaf7Sj", home_team_name="Atl. Madrid", away_team_name="Betis"
)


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


def _request() -> FetchRequest:
    return FetchRequest(
        source=Source.FLASHSCORE,
        url=build_incidents_url("tUkaf7Sj", FLASHSCORE_INCIDENTS_CONFIG),
        headers=FLASHSCORE_INCIDENTS_CONFIG.request_headers(),
        expect="json",
    )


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


async def test_http_204_is_a_valid_empty_result() -> None:
    fetcher = Answering(204, b"", headers={})
    result = await fetch_and_parse(fetcher, _request(), PARSE)
    assert result.records == ()
    assert result.skipped == 0
    assert result.warnings == ()
    assert result.source is Source.FLASHSCORE
    assert result.fetched_at == FETCHED_AT
    assert fetcher.calls == 1


async def test_http_204_with_a_stray_body_is_still_the_empty_result() -> None:
    result = await fetch_and_parse(Answering(204, b"MADE UP stray text"), _request(), PARSE)
    assert result.records == ()


@pytest.mark.parametrize("body", [b"", b"   ", b"\n", b" \r\n\t "])
async def test_an_empty_or_whitespace_body_is_a_valid_empty_result(body: bytes) -> None:
    result = await fetch_and_parse(Answering(200, body), _request(), PARSE)
    assert result.records == ()
    assert result.skipped == 0
    assert result.warnings == ()


async def test_an_empty_body_with_a_wrong_content_type_is_still_empty() -> None:
    """An answer with nothing in it is judged before its header (A06b table)."""
    result = await fetch_and_parse(
        Answering(200, b"", {"content-type": "image/png"}), _request(), PARSE
    )
    assert result.records == ()


@pytest.mark.parametrize("content_type", ["image/png", "text/html", "text/html; charset=utf-8"])
async def test_a_wrong_content_type_is_the_changed_format_error(content_type: str) -> None:
    path = SAMPLES / FINISHED
    if not path.is_file():
        pytest.skip(f"real sample {FINISHED} is not in tests/fixtures/flashscore")
    headers = {"Content-Type": content_type, "x-made-up": SECRET}
    with pytest.raises(SourceFormatError) as caught:
        await fetch_and_parse(Answering(200, path.read_bytes(), headers), _request(), PARSE)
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
    path = SAMPLES / FINISHED
    if not path.is_file():
        pytest.skip(f"real sample {FINISHED} is not in tests/fixtures/flashscore")
    headers = {"content-type": content_type}
    result = await fetch_and_parse(Answering(200, path.read_bytes(), headers), _request(), PARSE)
    assert len(result.records) > 0


async def test_a_missing_or_empty_content_type_header_is_accepted() -> None:
    path = SAMPLES / FINISHED
    if not path.is_file():
        pytest.skip(f"real sample {FINISHED} is not in tests/fixtures/flashscore")
    for headers in ({}, {"content-type": ""}, {"content-type": " ; charset=utf-8"}):
        result = await fetch_and_parse(
            Answering(200, path.read_bytes(), headers), _request(), PARSE
        )
        assert len(result.records) > 0


async def test_a_made_up_json_body_that_is_not_an_answer_is_the_changed_format_error() -> None:
    with pytest.raises(SourceFormatError):
        await fetch_and_parse(Answering(200, b'{"made": "up"}'), _request(), PARSE)


@pytest.mark.parametrize("status", [301, 403, 404, 429, 500, 503])
async def test_a_non_2xx_answer_never_reaches_the_parser(status: int) -> None:
    with pytest.raises(SourceHttpStatusError) as caught:
        await fetch_and_parse(Answering(status, b""), _request(), PARSE)
    assert caught.value.status == status
