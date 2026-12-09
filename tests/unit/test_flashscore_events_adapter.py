"""Flashscore match events adapter (A13c step 2). Offline.

Fakes are MADE UP and prove nothing about the site. The real samples (tests/fixtures/flashscore,
read only) are the body a made-up fetcher hands back, or are served by `ReplayFetcher`; every
test that needs one skips with a reason when it is absent. Nothing here touches the network:
a socket guard blocks any real connection and a forbidden fetcher fails if it is called.
The expected request is written out here from docs/BUILD_LOG.md (A13) and `_notes.md`, not built
by the code under test.
"""

import hashlib
import socket
from collections import Counter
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
from fanfeed.sources.capabilities import MatchDetailProvider, SourceAdapter
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.fetch_and_parse import parse_response
from fanfeed.sources.flashscore import events_adapter as adapter_module
from fanfeed.sources.flashscore.events_adapter import FlashscoreEventsAdapter
from fanfeed.sources.flashscore.events_parser import parse_match_events
from fanfeed.sources.flashscore.incidents_config import InvalidEventIdError
from fanfeed.sources.records import GoalRecord, SourceMatchRef
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

FIXTURES: Final = Path(__file__).resolve().parents[1] / "fixtures"
SAMPLES: Final = FIXTURES / "flashscore"
FINISHED: Final = "lineups_finished_20261207-105333.json"
LIVE: Final = "match_detail_live_20261129-164504.json"
# The capture times in the file names (UTC), written here and not read back from the code.
CAPTURED_AT: Final = {
    FINISHED: datetime(2026, 12, 7, 10, 53, 33, tzinfo=UTC),
    LIVE: datetime(2026, 11, 29, 16, 45, 4, tzinfo=UTC),
}
MATCHES: Final = {FINISHED: ("tUkaf7Sj", "Atl. Madrid", "Betis")}
# The request as _notes.md shows it for the two `dlie2` samples (observed, not built by our code).
EXPECTED_URL: Final = "https://26.ds.lsapp.eu/pq_graphql?_hash=dlie2&eventId=tUkaf7Sj&projectId=26"
EXPECTED_HEADERS: Final = {
    "accept": "*/*",
    "cache-control": "no-cache",
    "origin": "https://www.flashscore.in",
    "pragma": "no-cache",
    "priority": "u=1, i",
    "referer": "https://www.flashscore.in/",
}
FORBIDDEN_HEADERS: Final = {"cookie", "authorization", "proxy-authorization", "set-cookie"}
# MADE UP.
FETCHED_AT: Final = datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC)
BAD_BODY: Final = b'{"made": "up", "not": "a flashscore answer"}'


def _ref(event_id: str = "tUkaf7Sj") -> SourceMatchRef:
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


def test_the_adapter_is_a_flashscore_match_detail_provider() -> None:
    adapter = FlashscoreEventsAdapter(FakeFetcher())
    assert adapter.source is Source.FLASHSCORE
    assert isinstance(adapter, SourceAdapter)
    assert isinstance(adapter, MatchDetailProvider)


# ---- the request --------------------------------------------------------------------------------


async def test_the_request_is_built_exactly_as_configured_and_fetched_once() -> None:
    body = _real(FINISHED)
    fetcher = FakeFetcher(body)
    await FlashscoreEventsAdapter(fetcher).fetch_events(_ref(), "Atl. Madrid", "Betis")
    assert len(fetcher.requests) == 1
    request = fetcher.requests[0]
    assert request.source is Source.FLASHSCORE
    assert request.url == EXPECTED_URL
    assert request.expect == "json"
    assert dict(request.headers) == EXPECTED_HEADERS
    assert not {name.lower() for name in request.headers} & FORBIDDEN_HEADERS
    assert fetcher.closed == 0


async def test_each_call_builds_its_own_request_and_keeps_nothing() -> None:
    fetcher = FakeFetcher(BAD_BODY)
    adapter = FlashscoreEventsAdapter(fetcher)
    for event_id in ("tUkaf7Sj", "Y1N6nuy1"):
        with pytest.raises(SourceFormatError):
            await adapter.fetch_events(_ref(event_id), "A", "B")
    assert [request.url for request in fetcher.requests] == [
        EXPECTED_URL,
        "https://26.ds.lsapp.eu/pq_graphql?_hash=dlie2&eventId=Y1N6nuy1&projectId=26",
    ]


# ---- errors pass through typed ------------------------------------------------------------------


async def test_a_fetch_error_passes_through_as_the_same_object() -> None:
    errors: list[Exception] = [
        SourceBlockedError(Source.FLASHSCORE, "MADE UP block", status=403),
        SourceTimeoutError(Source.FLASHSCORE, "MADE UP timeout"),
        SourceCoolDownError(
            Source.FLASHSCORE,
            "MADE UP cool-down",
            retry_at=datetime(2026, 12, 8, 11, 0, tzinfo=UTC),
            retry_after_seconds=60.0,
        ),
    ]
    for error in errors:
        fetcher = FakeFetcher(error=error)
        with pytest.raises(type(error)) as caught:
            await FlashscoreEventsAdapter(fetcher).fetch_events(_ref(), "A", "B")
        assert caught.value is error
        assert len(fetcher.requests) == 1


async def test_a_parse_error_passes_through_as_the_typed_error() -> None:
    secret = b"MADE-UP-SECRET-BODY-TEXT-4711"
    fetcher = FakeFetcher(b'{"data": "' + secret + b'"}')
    with pytest.raises(SourceFormatError) as caught:
        await FlashscoreEventsAdapter(fetcher).fetch_events(_ref(), "A", "B")
    assert secret.decode() not in str(caught.value)
    assert len(fetcher.requests) == 1


async def test_the_team_names_the_answer_disagrees_with_are_a_typed_format_error() -> None:
    fetcher = FakeFetcher(_real(FINISHED))
    with pytest.raises(SourceFormatError):
        await FlashscoreEventsAdapter(fetcher).fetch_events(_ref(), "Betis", "Atl. Madrid")


# ---- bad input fails before any fetch -----------------------------------------------------------


@pytest.mark.parametrize("event_id", ["ab cd", "ab/cd", "ab?x=1", "tUkaf7Sj&x=1", "é1234567"])
async def test_a_blank_or_malformed_event_id_fails_before_any_fetch(event_id: str) -> None:
    fetcher = FakeFetcher()
    with pytest.raises(InvalidEventIdError):
        await FlashscoreEventsAdapter(fetcher).fetch_events(_ref(event_id), "A", "B")
    assert fetcher.requests == []


@pytest.mark.parametrize("event_id", ["", " ", "\t", "\n"])
async def test_a_blank_event_id_cannot_even_make_a_reference_and_nothing_is_fetched(
    event_id: str,
) -> None:
    """`SourceMatchRef` (A06b) refuses a blank id, so no request can follow. The adapter's own
    check (above) covers every id that does make a reference."""
    fetcher = FakeFetcher()
    with pytest.raises(ValueError, match="at least 1 character"):
        _ref(event_id)
    assert fetcher.requests == []


async def test_a_reference_of_another_source_fails_before_any_fetch() -> None:
    fetcher = FakeFetcher()
    other = SourceMatchRef(source=Source.SCORES365, match_id="tUkaf7Sj")
    with pytest.raises(ValueError, match="adapter"):
        await FlashscoreEventsAdapter(fetcher).fetch_events(other, "A", "B")
    assert fetcher.requests == []


@pytest.mark.parametrize(
    ("home", "away"), [(None, "B"), ("A", None), (None, None), ("", "B"), ("A", "  ")]
)
async def test_missing_or_blank_team_names_fail_before_any_fetch(
    home: str | None, away: str | None
) -> None:
    fetcher = FakeFetcher()
    with pytest.raises(ValueError, match="team names"):
        await FlashscoreEventsAdapter(fetcher).fetch_events(_ref(), home, away)
    assert fetcher.requests == []


# ---- end to end with ReplayFetcher on the real finished-match sample ----------------------------


def _replay(name: str) -> ReplayFetcher:
    if not (SAMPLES / name).is_file():
        pytest.skip(f"real sample {name} is not in tests/fixtures/flashscore")
    return ReplayFetcher(FIXTURES, Source.FLASHSCORE, ReplaySelection(file_name=name))


async def test_replay_end_to_end_returns_what_the_parser_returns_directly() -> None:
    replay = _replay(FINISHED)
    result = await FlashscoreEventsAdapter(replay).fetch_events(_ref(), "Atl. Madrid", "Betis")
    direct_raw = RawResponse(
        source=Source.FLASHSCORE,
        url=EXPECTED_URL,
        status=200,
        headers={"content-type": "application/json"},
        body=_real(FINISHED),
        fetched_at=CAPTURED_AT[FINISHED],
        elapsed_ms=0,
    )
    direct = parse_response(
        direct_raw,
        lambda raw: parse_match_events(
            raw, match_id="tUkaf7Sj", home_team_name="Atl. Madrid", away_team_name="Betis"
        ),
    )
    assert result.records == direct.records
    assert result.skipped == direct.skipped
    assert result.warnings == direct.warnings
    assert result.body_sha256 == direct.body_sha256
    assert result.fetched_at == direct.fetched_at == CAPTURED_AT[FINISHED]
    assert len(result.records) > 0
    assert all(record.match_id == "tUkaf7Sj" for record in result.records)


async def test_replay_end_to_end_shows_the_goal_counts_of_the_sample() -> None:
    """External hint (from the owner, not from the code): the finished match ended Atletico
    Madrid 5, Real Betis 6. The sample is read as the A13 table says: 11 goals in all."""
    replay = _replay(FINISHED)
    result = await FlashscoreEventsAdapter(replay).fetch_events(_ref(), "Atl. Madrid", "Betis")
    goals = Counter(r.team_name for r in result.records if isinstance(r, GoalRecord))
    assert goals == {"Atl. Madrid": 5, "Betis": 6}
    assert sum(goals.values()) == 11


async def test_the_replay_fetcher_is_asked_for_the_configured_url_only() -> None:
    replay = _replay(FINISHED)
    seen: list[str] = []
    original = replay.fetch

    async def recording(request: FetchRequest) -> RawResponse:
        seen.append(request.url)
        return await original(request)

    replay.fetch = recording  # type: ignore[method-assign]
    await FlashscoreEventsAdapter(replay).fetch_events(_ref(), "Atl. Madrid", "Betis")
    assert seen == [EXPECTED_URL]


async def test_replay_end_to_end_with_the_in_play_sample_gives_the_events_it_holds() -> None:
    replay = _replay(LIVE)
    result = await FlashscoreEventsAdapter(replay).fetch_events(
        _ref("Y1N6nuy1"), "Arsenal", "Manchester City"
    )
    # The A13 table: this sample holds 1 yellow card at 12'.
    assert len(result.records) == 1


# ---- no network, no secrets ---------------------------------------------------------------------


async def test_a_network_forbidden_fetcher_is_never_called_for_bad_input() -> None:
    fetcher = NetworkForbiddenFetcher()
    with pytest.raises(InvalidEventIdError):
        await FlashscoreEventsAdapter(fetcher).fetch_events(_ref("ab cd"), "A", "B")
    assert fetcher.calls == 0


async def test_the_forbidden_fetcher_does_fail_when_it_is_reached() -> None:
    fetcher = NetworkForbiddenFetcher()
    with pytest.raises(AssertionError, match="would reach the network"):
        await FlashscoreEventsAdapter(fetcher).fetch_events(_ref(), "A", "B")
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
    if not SAMPLES.is_dir() or not (SAMPLES / FINISHED).is_file():
        pytest.skip("the real match samples are absent from tests/fixtures/flashscore")
    before = _hash_folder()
    await FlashscoreEventsAdapter(_replay(FINISHED)).fetch_events(_ref(), "Atl. Madrid", "Betis")
    await FlashscoreEventsAdapter(_replay(LIVE)).fetch_events(
        _ref("Y1N6nuy1"), "Arsenal", "Manchester City"
    )
    assert _hash_folder() == before
