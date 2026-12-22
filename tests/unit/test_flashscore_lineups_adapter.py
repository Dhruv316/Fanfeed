"""Flashscore lineups adapter (A13e). Offline.

Fakes are MADE UP and prove nothing about the site. The real samples (tests/fixtures/flashscore,
read only) are the body a made-up fetcher hands back, or are served by `ReplayFetcher`; every test
that needs one skips with a reason when it is absent. Nothing here touches the network: a socket
guard blocks any real connection. The expected request is written out here from docs/BUILD_LOG.md
(A13, A13a) and `_notes.md`, not built by the code under test.
"""

import ast
import hashlib
import socket
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import pytest

from fanfeed.domain.enums import LineupRole, Source
from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceCoolDownError,
    SourceFormatError,
    SourceTimeoutError,
)
from fanfeed.sources.capabilities import LineupsProvider, MatchDetailProvider, SourceAdapter
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.flashscore import lineups_adapter as adapter_module
from fanfeed.sources.flashscore.incidents_config import InvalidEventIdError, build_incidents_url
from fanfeed.sources.flashscore.lineups_adapter import FlashscoreLineupsAdapter
from fanfeed.sources.flashscore.lineups_parser import parse_lineups
from fanfeed.sources.parsing import LineupAvailability
from fanfeed.sources.records import SourceMatchRef
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

FIXTURES: Final = Path(__file__).resolve().parents[1] / "fixtures"
SAMPLES: Final = FIXTURES / "flashscore"
OFFICIAL: Final = "lineups_not_started_20261220-153544.json"
PREDICTED: Final = "lineups_lineup_unpublished_20261219-151852.json"
OFFICIAL_ID: Final = "byL7b0nn"
OFFICIAL_NAMES: Final = ("Arsenal", "Manchester Utd")
PREDICTED_ID: Final = "OK3mBwWi"
PREDICTED_NAMES: Final = ("Liverpool", "Tottenham")
# The request as _notes.md shows it for the official lineup sample (observed, not built by us).
EXPECTED_URL: Final = "https://26.ds.lsapp.eu/pq_graphql?_hash=dlie2&eventId=byL7b0nn&projectId=26"
EXPECTED_HEADERS: Final = {
    "accept": "*/*",
    "cache-control": "no-cache",
    "origin": "https://www.flashscore.in",
    "pragma": "no-cache",
    "priority": "u=1, i",
    "referer": "https://www.flashscore.in/",
}
FORBIDDEN_HEADERS: Final = {"cookie", "authorization", "proxy-authorization", "set-cookie"}
FETCHED_AT: Final = datetime(2026, 12, 20, 21, 0, 0, tzinfo=UTC)  # MADE UP
BAD_BODY: Final = b'{"made": "up", "not": "a flashscore answer"}'


def _ref(event_id: str = OFFICIAL_ID) -> SourceMatchRef:
    return SourceMatchRef(source=Source.FLASHSCORE, match_id=event_id)


def _real(name: str) -> bytes:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is not in tests/fixtures/flashscore")
    return path.read_bytes()


class FakeFetcher:
    """MADE UP. Records every request, answers with a fixed body or raises a fixed error."""

    def __init__(self, body: bytes = BAD_BODY, error: Exception | None = None) -> None:
        self.body = body
        self.error = error
        self.requests: list[FetchRequest] = []
        self.closed = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return RawResponse(
            source=request.source,
            url=request.url,
            status=200,
            headers={"content-type": "application/json"},
            body=self.body,
            fetched_at=FETCHED_AT,
            elapsed_ms=1,
        )

    async def aclose(self) -> None:
        self.closed += 1


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any socket connection to the outside world fails at once (loopback is let through)."""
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


# ---- what the adapter is ------------------------------------------------------------------------


def test_the_adapter_is_a_flashscore_lineups_provider() -> None:
    adapter = FlashscoreLineupsAdapter(FakeFetcher())
    assert adapter.source is Source.FLASHSCORE
    assert isinstance(adapter, SourceAdapter)
    assert isinstance(adapter, LineupsProvider)
    assert not isinstance(adapter, MatchDetailProvider)


# ---- the request is built exactly as configured -------------------------------------------------


async def test_the_request_is_exactly_the_configured_one_with_one_fetch() -> None:
    fetcher = FakeFetcher(_real(OFFICIAL))
    adapter = FlashscoreLineupsAdapter(fetcher)
    await adapter.fetch_lineups(_ref(), *OFFICIAL_NAMES)
    assert len(fetcher.requests) == 1
    request = fetcher.requests[0]
    assert request.source is Source.FLASHSCORE
    assert request.url == EXPECTED_URL
    assert request.url == build_incidents_url(OFFICIAL_ID)
    assert dict(request.headers) == EXPECTED_HEADERS
    assert not {name.lower() for name in request.headers} & FORBIDDEN_HEADERS
    assert request.expect == "json"
    assert fetcher.closed == 0  # the adapter does not close a fetcher it was given


async def test_the_request_headers_are_a_fresh_copy_each_call() -> None:
    fetcher = FakeFetcher(_real(OFFICIAL))
    adapter = FlashscoreLineupsAdapter(fetcher)
    await adapter.fetch_lineups(_ref(), *OFFICIAL_NAMES)
    await adapter.fetch_lineups(_ref(), *OFFICIAL_NAMES)
    assert len(fetcher.requests) == 2
    assert fetcher.requests[0].headers is not fetcher.requests[1].headers


async def test_the_result_carries_the_availability_and_the_bound_match_id() -> None:
    adapter = FlashscoreLineupsAdapter(FakeFetcher(_real(OFFICIAL)))
    result = await adapter.fetch_lineups(_ref(), *OFFICIAL_NAMES)
    assert result.availability is LineupAvailability.OFFICIAL
    assert {record.match_id for record in result.records} == {OFFICIAL_ID}
    assert result.fetched_at == FETCHED_AT


# ---- errors pass through typed, bad input fails before any fetch --------------------------------


@pytest.mark.parametrize(
    "error",
    [
        SourceBlockedError(Source.FLASHSCORE, "made up: blocked", status=403),
        SourceCoolDownError(
            Source.FLASHSCORE,
            "made up: cool-down",
            retry_at=datetime(2026, 12, 20, 22, 0, tzinfo=UTC),
            retry_after_seconds=60.0,
        ),
        SourceTimeoutError(Source.FLASHSCORE, "made up: timeout"),
    ],
)
async def test_a_fetch_error_passes_through_unchanged(error: Exception) -> None:
    fetcher = FakeFetcher(error=error)
    adapter = FlashscoreLineupsAdapter(fetcher)
    with pytest.raises(type(error)) as caught:
        await adapter.fetch_lineups(_ref(), *OFFICIAL_NAMES)
    assert caught.value is error
    assert len(fetcher.requests) == 1


async def test_a_parse_error_passes_through_as_the_typed_format_error() -> None:
    fetcher = FakeFetcher(BAD_BODY)
    adapter = FlashscoreLineupsAdapter(fetcher)
    with pytest.raises(SourceFormatError):
        await adapter.fetch_lineups(_ref(), *OFFICIAL_NAMES)
    assert len(fetcher.requests) == 1


async def test_a_team_name_that_disagrees_with_the_answer_is_the_typed_format_error() -> None:
    adapter = FlashscoreLineupsAdapter(FakeFetcher(_real(OFFICIAL)))
    with pytest.raises(SourceFormatError, match="does not match"):
        await adapter.fetch_lineups(_ref(), "Chelsea", "Fulham")


@pytest.mark.parametrize("event_id", ["a b", "x/y", "ab-cd", "ünï", "a.b", "?x=1"])
async def test_a_malformed_event_id_fails_before_any_fetch(event_id: str) -> None:
    fetcher = FakeFetcher()
    adapter = FlashscoreLineupsAdapter(fetcher)
    with pytest.raises(InvalidEventIdError):
        await adapter.fetch_lineups(_ref(event_id), *OFFICIAL_NAMES)
    assert fetcher.requests == []


@pytest.mark.parametrize("event_id", ["", " ", "\t"])
def test_a_blank_event_id_cannot_even_make_a_reference(event_id: str) -> None:
    with pytest.raises(ValueError, match="match_id"):
        _ref(event_id)


async def test_a_reference_of_another_source_fails_before_any_fetch() -> None:
    fetcher = FakeFetcher()
    adapter = FlashscoreLineupsAdapter(fetcher)
    other = SourceMatchRef(source=Source.SCORES365, match_id=OFFICIAL_ID)
    with pytest.raises(ValueError, match="scores365"):
        await adapter.fetch_lineups(other, *OFFICIAL_NAMES)
    assert fetcher.requests == []


@pytest.mark.parametrize(
    ("home", "away"), [(None, "B"), ("A", None), (None, None), ("", "B"), ("A", "  ")]
)
async def test_missing_or_blank_team_names_fail_before_any_fetch(
    home: str | None, away: str | None
) -> None:
    fetcher = FakeFetcher()
    adapter = FlashscoreLineupsAdapter(fetcher)
    with pytest.raises(ValueError, match="team names"):
        await adapter.fetch_lineups(_ref(), home, away)
    assert fetcher.requests == []


# ---- end to end with ReplayFetcher on the real samples ------------------------------------------


def _replay(event_id: str, file_name: str) -> ReplayFetcher:
    routes = {build_incidents_url(event_id): ReplaySelection(file_name=file_name)}
    return ReplayFetcher(FIXTURES, Source.FLASHSCORE, routes=routes)


async def test_the_official_sample_end_to_end_gives_the_parser_records() -> None:
    body = _real(OFFICIAL)
    replay = _replay(OFFICIAL_ID, OFFICIAL)
    try:
        result = await FlashscoreLineupsAdapter(replay).fetch_lineups(_ref(), *OFFICIAL_NAMES)
    finally:
        await replay.aclose()
    raw = RawResponse(
        source=Source.FLASHSCORE,
        url=build_incidents_url(OFFICIAL_ID),
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=result.fetched_at,
        elapsed_ms=0,
    )
    direct = parse_lineups(
        raw,
        match_id=OFFICIAL_ID,
        home_team_name=OFFICIAL_NAMES[0],
        away_team_name=OFFICIAL_NAMES[1],
    )
    assert result.records == direct.records
    assert result.availability is LineupAvailability.OFFICIAL
    assert result.body_sha256 == hashlib.sha256(body).hexdigest()
    for team in OFFICIAL_NAMES:
        starters = [
            r for r in result.records if r.team_name == team and r.role is LineupRole.STARTER
        ]
        assert len(starters) == 11


async def test_the_predicted_sample_end_to_end_gives_no_records_and_the_predicted_outcome() -> None:
    _real(PREDICTED)
    replay = _replay(PREDICTED_ID, PREDICTED)
    try:
        adapter = FlashscoreLineupsAdapter(replay)
        result = await adapter.fetch_lineups(_ref(PREDICTED_ID), *PREDICTED_NAMES)
    finally:
        await replay.aclose()
    assert result.availability is LineupAvailability.PREDICTED
    assert result.records == ()
    assert any("predicted lineup" in line for line in result.warnings)


async def test_the_adapter_keeps_no_state_between_calls() -> None:
    replay = _replay(OFFICIAL_ID, OFFICIAL)
    adapter = FlashscoreLineupsAdapter(replay)
    try:
        first = await adapter.fetch_lineups(_ref(), *OFFICIAL_NAMES)
        second = await adapter.fetch_lineups(_ref(), *OFFICIAL_NAMES)
    finally:
        await replay.aclose()
    assert first == second
    assert sorted(vars(adapter)) == ["_config", "_fetcher"]


# ---- the module holds no address, header or field -----------------------------------------------


def test_the_adapter_module_writes_no_url_header_or_query_hash() -> None:
    text = Path(adapter_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(text)
    strings = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]
    code_strings = [s for s in strings if len(s) < 80]  # docstrings are the long ones
    assert not any("://" in s or s in {"dlie2", "26", "accept", "origin"} for s in code_strings)
