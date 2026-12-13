"""The shared 365Scores answer check and duplicate helper (A17c step 1). Offline.

Every body here is MADE UP. What the real site returns for an error, a challenge, an update
(delta) request or an unknown game is UNVERIFIED: no sample shows any of them. No file is written.
"""

import asyncio
import json
import random
from datetime import UTC, datetime

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceEmptyResultError,
    SourceError,
    SourceFormatError,
)
from fanfeed.sources.fetch.block_detection import check_response
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.fetch_and_parse import fetch_and_parse
from fanfeed.sources.parsing import Capability
from fanfeed.sources.scores365.answer_checks import (
    RequiredData,
    duplicate_warning,
    open_answer,
)
from fanfeed.sources.scores365.fixtures_parser import parse_scores365_fixtures

FETCHED_AT = datetime(2031, 5, 6, 7, 8, 9, tzinfo=UTC)  # MADE UP
URL = "https://made-up.invalid/web/games/allscores/"
SECRET = "SECRET-BODY-TOKEN-4711"
JSON_HEADERS = {"content-type": "application/json"}
HTML_HEADERS = {"content-type": "text/html; charset=utf-8"}
OTHERS_EMPTY_VALID = [Capability.LIVE_STATE, Capability.MATCH_DETAIL, Capability.LINEUPS]


def _response(body: bytes, status: int = 200, headers: dict[str, str] | None = None) -> RawResponse:
    return RawResponse(
        source=Source.SCORES365,
        url=URL,
        status=status,
        headers=JSON_HEADERS if headers is None else headers,
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _json(value: object) -> bytes:
    return json.dumps(value).encode()


def _safe(error: SourceError) -> None:
    assert error.source is Source.SCORES365
    assert SECRET not in str(error)
    assert error.__cause__ is None
    assert error.__context__ is None


_HEAD = {"lastUpdateId": 1, "requestedUpdateId": -1, "ttl": 5}
_HTML = f"<!doctype html><html><title>Just a moment</title>{SECRET}</html>".encode()

# name -> (body, headers). All MADE UP. Each must end in the changed-format error.
BAD_BODIES: dict[str, tuple[bytes, dict[str, str]]] = {
    "error-object": (_json({"error": SECRET, "code": 500}), JSON_HEADERS),
    "empty-object": (b"{}", JSON_HEADERS),
    "unknown-game": (_json(_HEAD), JSON_HEADERS),
    "games-is-null": (_json({**_HEAD, "games": None}), JSON_HEADERS),
    "games-is-an-object": (_json({**_HEAD, "games": {"a": SECRET}}), JSON_HEADERS),
    "delta-without-games": (
        _json({"lastUpdateId": 9, "requestedUpdateId": 8, "ttl": 5}),
        JSON_HEADERS,
    ),
    "delta-with-empty-games": (
        _json({"lastUpdateId": 9, "requestedUpdateId": 8, "ttl": 5, "games": []}),
        JSON_HEADERS,
    ),
    "update-id-as-text": (_json({"requestedUpdateId": SECRET, "games": []}), JSON_HEADERS),
    "html-page": (_HTML, HTML_HEADERS),
    "html-page-labelled-json": (_HTML, JSON_HEADERS),
    "wrong-content-type": (_json({**_HEAD, "games": []}), {"content-type": "image/png"}),
    "empty-body": (b"", JSON_HEADERS),
    "whitespace-body": (b" \r\n ", JSON_HEADERS),
}


@pytest.mark.parametrize("name", list(BAD_BODIES))
def test_a_made_up_bad_body_is_changed_format_in_the_shared_check(name: str) -> None:
    body, headers = BAD_BODIES[name]
    with pytest.raises(SourceFormatError) as error:
        open_answer(_response(body, headers=headers), Capability.FIXTURES, "games")
    _safe(error.value)


class _Fake:
    """A MADE UP fetcher: it answers with one response. With `detect` it applies the block
    detection of the real client first."""

    def __init__(self, answer: RawResponse, detect: bool = False) -> None:
        self.answer = answer
        self.detect = detect

    async def fetch(self, request: FetchRequest) -> RawResponse:
        if self.detect:
            problem = check_response(self.answer, request.expect)
            if problem is not None:
                raise problem
        return self.answer

    async def aclose(self) -> None:
        return None


def _through_fetch(fetcher: _Fake) -> None:
    request = FetchRequest(source=Source.SCORES365, url=URL, expect="json")
    asyncio.run(fetch_and_parse(fetcher, request, parse_scores365_fixtures))


@pytest.mark.parametrize("name", list(BAD_BODIES))
def test_a_made_up_bad_body_is_changed_format_through_fetch_and_parse(name: str) -> None:
    body, headers = BAD_BODIES[name]
    with pytest.raises(SourceFormatError) as error:
        _through_fetch(_Fake(_response(body, headers=headers)))
    _safe(error.value)


def test_a_web_page_is_reported_as_blocked_by_the_fetch_layer() -> None:
    with pytest.raises(SourceBlockedError):
        _through_fetch(_Fake(_response(_HTML, headers=HTML_HEADERS), detect=True))


def test_204_is_an_empty_result_error_for_fixtures() -> None:
    answer = _response(b"", status=204, headers={})
    with pytest.raises(SourceEmptyResultError):
        open_answer(answer, Capability.FIXTURES, "games")
    with pytest.raises(SourceEmptyResultError):
        _through_fetch(_Fake(answer, detect=True))


@pytest.mark.parametrize("capability", OTHERS_EMPTY_VALID)
@pytest.mark.parametrize(("status", "body"), [(204, b""), (200, b""), (200, b"  \n")])
def test_an_empty_answer_is_a_valid_empty_result_for_the_other_capabilities(
    capability: Capability, status: int, body: bytes
) -> None:
    assert open_answer(_response(body, status=status), capability, "game") is None


@pytest.mark.parametrize("value", [None, [], SECRET], ids=["null", "list", "text"])
def test_a_missing_game_object_is_changed_format(value: object) -> None:
    for top in ({**_HEAD}, {**_HEAD, "game": value}):
        with pytest.raises(SourceFormatError) as error:
            open_answer(_response(_json(top)), Capability.MATCH_DETAIL, "game")
        _safe(error.value)


def test_a_full_answer_is_returned_decoded() -> None:
    top = {**_HEAD, "game": {"id": 1}}
    for headers in (JSON_HEADERS, {}, {"Content-Type": "application/x+json; charset=utf-8"}):
        assert (
            open_answer(_response(_json(top), headers=headers), Capability.LINEUPS, "game") == top
        )


def _garbage() -> list[bytes]:
    source = random.Random(1717)  # seeded: the same bytes in every run
    noise = [source.randbytes(source.randint(1, 4000)) for _ in range(200)]
    return [
        *noise,
        b"null",
        b"true",
        b"17",
        b'"text"',
        b"[]",
        b"{}",
        b"[" * 100_000 + b"]" * 100_000,
        b'{"games":' * 50_000 + b"1" + b"}" * 50_000,
        b'{"games":' + b"[" * 500 + b"]" * 500 + b"}",
        b"\xff\xfe\x00{",
        b'{"games":["\xc3\x28"]}',
        b'{"games":[1,2,3]}',
        b'{"games":[{}]}',
        b'{"games":[null,"x",[]]}',
        b"",
    ]


def test_garbage_always_ends_in_the_typed_error() -> None:
    cases = _garbage()
    assert len(cases) == 215
    for body in cases:
        with pytest.raises(SourceFormatError) as error:
            parse_scores365_fixtures(_response(body))
        _safe(error.value)


def test_the_duplicate_helper_keeps_the_first_and_names_positions() -> None:
    seen: dict[str, int] = {}
    assert duplicate_warning(seen, "match", "7", 0) is None
    assert duplicate_warning(seen, "match", "8", 1) is None
    assert duplicate_warning(seen, "match", "7", 2) == (
        "duplicate match id '7': kept the entry at position 0, dropped the entry at position 2"
    )
    assert seen == {"7": 0, "8": 1}
    long_id = "9" * 100
    assert duplicate_warning(seen, "player", long_id, 3) is None
    line = duplicate_warning(seen, "player", long_id, 4)
    assert line is not None
    assert long_id not in line
    assert "..." in line


@pytest.mark.parametrize("required", ["games", "game"])
def test_an_empty_object_never_passes(required: RequiredData) -> None:
    with pytest.raises(SourceFormatError):
        open_answer(_response(b"{}"), Capability.LINEUPS, required)
