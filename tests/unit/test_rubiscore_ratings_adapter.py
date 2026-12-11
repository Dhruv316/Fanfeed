"""Rubiscore ratings adapter (A15b step 2). Offline.

Fakes are MADE UP and prove nothing about the site. The real samples (tests/fixtures/rubiscore,
read only) are the body a made-up fetcher hands back, or are served by `ReplayFetcher`; every
test that needs one skips with a reason when it is absent. Nothing here touches the network: a
socket guard blocks any real connection and a forbidden fetcher fails if it is called. The
expected request is written out here from tests/fixtures/rubiscore/_notes.md and the A15
configuration notes, not built by the code under test.
"""

import hashlib
import socket
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceCoolDownError,
    SourceFormatError,
    SourceTimeoutError,
)
from fanfeed.sources.capabilities import RatingsProvider, SourceAdapter
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.fetch_and_parse import parse_response
from fanfeed.sources.records import PlayerRatingRecord, SourceMatchRef
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.rubiscore import ratings_adapter as adapter_module
from fanfeed.sources.rubiscore.match_config import RUBISCORE_MATCH_CONFIG
from fanfeed.sources.rubiscore.ratings_adapter import InvalidMatchIdError, RubiscoreRatingsAdapter
from fanfeed.sources.rubiscore.ratings_parser import parse_player_ratings

FIXTURES: Final = Path(__file__).resolve().parents[1] / "fixtures"
SAMPLES: Final = FIXTURES / "rubiscore"
LAST: Final = "match_detail_poll_20261129-183037.json"
FIRST: Final = "match_detail_poll_20261129-165212.json"
BROWSER: Final = "match_detail_live_20261129-164103.json"
# The capture times in the file names (UTC), written here and not read back from the code.
CAPTURED_AT: Final = {
    LAST: datetime(2026, 11, 29, 18, 30, 37, tzinfo=UTC),
    FIRST: datetime(2026, 11, 29, 16, 52, 12, tzinfo=UTC),
    BROWSER: datetime(2026, 11, 29, 16, 41, 3, tzinfo=UTC),
}
MATCH_ID: Final = "10000167312"
# The request as _notes.md shows it for the match data samples (observed, not built by our code):
# the URL of the browser capture and of both polling runs, and the four headers that the A15
# configuration keeps (accept-language and referer are left out on purpose).
EXPECTED_URL: Final = "https://rubiscore.com/api/match/10000167312?locale=en-US"
EXPECTED_HEADERS: Final = {
    "accept": "*/*",
    "cache-control": "no-cache",
    "pragma": "no-cache",
    "priority": "u=1, i",
}
FORBIDDEN_HEADERS: Final = {"cookie", "authorization", "proxy-authorization", "set-cookie"}
# MADE UP.
FETCHED_AT: Final = datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC)
BAD_BODY: Final = b'{"made": "up", "not": "a rubiscore answer"}'


def _ref(match_id: str = MATCH_ID) -> SourceMatchRef:
    return SourceMatchRef(source=Source.RUBISCORE, match_id=match_id)


def _real(name: str) -> bytes:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is not in tests/fixtures/rubiscore")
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


class NetworkForbiddenFetcher:
    """MADE UP. Fails the test if the adapter reaches for the network through its fetcher."""

    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        raise AssertionError("the adapter called the fetcher, which would reach the network")

    async def aclose(self) -> None:
        raise AssertionError("the adapter must not close the fetcher it was given")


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


def test_the_adapter_is_a_rubiscore_ratings_provider() -> None:
    adapter = RubiscoreRatingsAdapter(FakeFetcher())
    assert adapter.source is Source.RUBISCORE
    assert isinstance(adapter, SourceAdapter)
    assert isinstance(adapter, RatingsProvider)


# ---- the request --------------------------------------------------------------------------------


async def test_the_request_is_built_exactly_as_configured_and_fetched_once() -> None:
    fetcher = FakeFetcher(_real(LAST))
    await RubiscoreRatingsAdapter(fetcher).fetch_ratings(_ref())
    assert len(fetcher.requests) == 1
    request = fetcher.requests[0]
    assert request.source is Source.RUBISCORE
    assert request.url == EXPECTED_URL
    assert request.expect == "json"
    assert dict(request.headers) == EXPECTED_HEADERS
    assert not {name.lower() for name in request.headers} & FORBIDDEN_HEADERS
    assert fetcher.closed == 0


async def test_the_request_has_no_cookie_even_when_the_configuration_is_another_one() -> None:
    """The URL and headers come from the configuration the adapter is given."""
    config = replace(RUBISCORE_MATCH_CONFIG, base_url="https://made-up.invalid")
    fetcher = FakeFetcher()
    with pytest.raises(SourceFormatError):
        await RubiscoreRatingsAdapter(fetcher, config).fetch_ratings(_ref())
    assert [request.url for request in fetcher.requests] == [
        "https://made-up.invalid/api/match/10000167312?locale=en-US"
    ]
    assert not {name.lower() for name in fetcher.requests[0].headers} & FORBIDDEN_HEADERS


async def test_each_call_builds_its_own_request_and_keeps_nothing() -> None:
    fetcher = FakeFetcher(BAD_BODY)
    adapter = RubiscoreRatingsAdapter(fetcher)
    for match_id in (MATCH_ID, "10000167313"):
        with pytest.raises(SourceFormatError):
            await adapter.fetch_ratings(_ref(match_id))
    assert [request.url for request in fetcher.requests] == [
        EXPECTED_URL,
        "https://rubiscore.com/api/match/10000167313?locale=en-US",
    ]
    assert fetcher.requests[0] is not fetcher.requests[1]


# ---- errors pass through typed ------------------------------------------------------------------


async def test_a_fetch_error_passes_through_as_the_same_object() -> None:
    errors: list[Exception] = [
        SourceBlockedError(Source.RUBISCORE, "MADE UP block", status=403),
        SourceTimeoutError(Source.RUBISCORE, "MADE UP timeout"),
        SourceCoolDownError(
            Source.RUBISCORE,
            "MADE UP cool-down",
            retry_at=datetime(2026, 12, 9, 11, 0, tzinfo=UTC),
            retry_after_seconds=60.0,
        ),
    ]
    for error in errors:
        fetcher = FakeFetcher(error=error)
        with pytest.raises(type(error)) as caught:
            await RubiscoreRatingsAdapter(fetcher).fetch_ratings(_ref())
        assert caught.value is error
        assert len(fetcher.requests) == 1


async def test_a_parse_error_passes_through_as_the_typed_error() -> None:
    secret = b"MADE-UP-SECRET-BODY-TEXT-4711"
    fetcher = FakeFetcher(b'{"data": "' + secret + b'"}')
    with pytest.raises(SourceFormatError) as caught:
        await RubiscoreRatingsAdapter(fetcher).fetch_ratings(_ref())
    assert type(caught.value) is SourceFormatError
    assert secret.decode() not in str(caught.value)
    assert len(fetcher.requests) == 1


# ---- bad input fails before any fetch -----------------------------------------------------------


@pytest.mark.parametrize(
    "match_id", ["12ab", "12 34", "12/34", "12?x=1", "-1", "1.5", "１２３４", "²"]
)
async def test_a_malformed_match_id_fails_before_any_fetch(match_id: str) -> None:
    fetcher = FakeFetcher()
    with pytest.raises(InvalidMatchIdError):
        await RubiscoreRatingsAdapter(fetcher).fetch_ratings(_ref(match_id))
    assert fetcher.requests == []


@pytest.mark.parametrize("match_id", ["", " ", "\t", "\n"])
async def test_a_blank_match_id_cannot_even_make_a_reference_and_nothing_is_fetched(
    match_id: str,
) -> None:
    """`SourceMatchRef` (A06b) refuses a blank id, so no request can follow. The adapter's own
    check (above) covers every id that does make a reference."""
    fetcher = FakeFetcher()
    with pytest.raises(ValueError, match="at least 1 character"):
        _ref(match_id)
    assert fetcher.requests == []


async def test_spaces_around_the_id_are_trimmed_by_the_reference_before_the_adapter_sees_it() -> (
    None
):
    """`SourceMatchRef` (A06b) strips the id, so " 1234 " is the id 1234 when it arrives."""
    fetcher = FakeFetcher()
    with pytest.raises(SourceFormatError):
        await RubiscoreRatingsAdapter(fetcher).fetch_ratings(_ref(" 10000167312 "))
    assert [request.url for request in fetcher.requests] == [EXPECTED_URL]


async def test_a_reference_of_another_source_fails_before_any_fetch() -> None:
    fetcher = FakeFetcher()
    other = SourceMatchRef(source=Source.FLASHSCORE, match_id=MATCH_ID)
    with pytest.raises(ValueError, match="adapter"):
        await RubiscoreRatingsAdapter(fetcher).fetch_ratings(other)
    assert fetcher.requests == []


# ---- end to end with ReplayFetcher on the real polls --------------------------------------------


def _replay(name: str) -> ReplayFetcher:
    if not (SAMPLES / name).is_file():
        pytest.skip(f"real sample {name} is not in tests/fixtures/rubiscore")
    return ReplayFetcher(FIXTURES, Source.RUBISCORE, ReplaySelection(file_name=name))


def _direct(name: str) -> Any:
    raw = RawResponse(
        source=Source.RUBISCORE,
        url=EXPECTED_URL,
        status=200,
        headers={"content-type": "application/json"},
        body=_real(name),
        fetched_at=CAPTURED_AT[name],
        elapsed_ms=0,
    )
    return parse_response(raw, parse_player_ratings)


async def test_replay_end_to_end_returns_what_the_parser_returns_directly() -> None:
    replay = _replay(LAST)
    result = await RubiscoreRatingsAdapter(replay).fetch_ratings(_ref())
    direct = _direct(LAST)
    assert result.records == direct.records
    assert result.skipped == direct.skipped
    assert result.warnings == direct.warnings
    assert result.body_sha256 == direct.body_sha256
    assert result.fetched_at == direct.fetched_at == CAPTURED_AT[LAST]
    assert result.source is Source.RUBISCORE
    assert len(result.records) > 0
    assert all(isinstance(record, PlayerRatingRecord) for record in result.records)
    assert all(record.match_id == MATCH_ID for record in result.records)
    assert all(record.source is Source.RUBISCORE for record in result.records)


@pytest.mark.parametrize("name", [BROWSER, FIRST])
async def test_replay_end_to_end_gives_the_direct_result_for_two_other_real_answers(
    name: str,
) -> None:
    result = await RubiscoreRatingsAdapter(_replay(name)).fetch_ratings(_ref())
    direct = _direct(name)
    assert result.records == direct.records
    assert result.skipped == direct.skipped
    assert result.warnings == direct.warnings
    assert result.body_sha256 == direct.body_sha256


async def test_the_replay_fetcher_is_asked_for_the_configured_url_only() -> None:
    replay = _replay(LAST)
    seen: list[tuple[str, dict[str, str]]] = []
    original = replay.fetch

    async def recording(request: FetchRequest) -> RawResponse:
        seen.append((request.url, dict(request.headers)))
        return await original(request)

    replay.fetch = recording  # type: ignore[method-assign]
    await RubiscoreRatingsAdapter(replay).fetch_ratings(_ref())
    assert seen == [(EXPECTED_URL, EXPECTED_HEADERS)]


# ---- no network, no secrets ---------------------------------------------------------------------


async def test_a_network_forbidden_fetcher_is_never_called_for_bad_input() -> None:
    fetcher = NetworkForbiddenFetcher()
    with pytest.raises(InvalidMatchIdError):
        await RubiscoreRatingsAdapter(fetcher).fetch_ratings(_ref("12ab"))
    assert fetcher.calls == 0


async def test_the_forbidden_fetcher_does_fail_when_it_is_reached() -> None:
    fetcher = NetworkForbiddenFetcher()
    with pytest.raises(AssertionError, match="would reach the network"):
        await RubiscoreRatingsAdapter(fetcher).fetch_ratings(_ref())
    assert fetcher.calls == 1


def test_the_socket_guard_blocks_a_real_connection_attempt() -> None:
    with pytest.raises(AssertionError, match="reached for the network"):
        socket.getaddrinfo("example.invalid", 80)


def test_the_module_writes_no_url_header_clock_file_or_environment_access() -> None:
    text = Path(adapter_module.__file__).read_text(encoding="utf-8")
    code = text.split('"""', 2)[2]
    for forbidden in (
        "http://",
        "https://",
        "os.environ",
        "getenv",
        "open(",
        "socket",
        "datetime",
        "cookie",
        "authorization",
        "token",
    ):
        assert forbidden not in code, forbidden


# ---- real samples -------------------------------------------------------------------------------


def _hash_folder() -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.iterdir())
        if path.is_file()
    }


async def test_the_real_samples_are_unchanged_by_these_tests() -> None:
    if not SAMPLES.is_dir() or not (SAMPLES / LAST).is_file():
        pytest.skip("the real match samples are absent from tests/fixtures/rubiscore")
    before = _hash_folder()
    await RubiscoreRatingsAdapter(_replay(LAST)).fetch_ratings(_ref())
    await RubiscoreRatingsAdapter(_replay(FIRST)).fetch_ratings(_ref())
    await RubiscoreRatingsAdapter(_replay(BROWSER)).fetch_ratings(_ref())
    assert _hash_folder() == before
