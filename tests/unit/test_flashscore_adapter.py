"""Flashscore fixtures adapter (A07c part 1). Offline.

Fakes are MADE UP (hosts end in .invalid or the bodies say so) and prove nothing about the site.
Real samples (tests/fixtures/flashscore, read only) are used as the body a made-up fetcher hands
back; each test that needs one skips with a reason when it is absent. Nothing here registers the
adapter or touches the network.
"""

import hashlib
import re
import socket
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceCoolDownError,
    SourceFormatError,
    SourceTimeoutError,
)
from fanfeed.sources.capabilities import FixturesProvider, SourceAdapter
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.fetch_and_parse import parse_response
from fanfeed.sources.flashscore import adapter as adapter_module
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.config import (
    FLASHSCORE_FIXTURES_CONFIG,
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    UnknownLeagueError,
    build_fixtures_url,
)
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.parsing import Capability, ParseResult
from fanfeed.sources.records import FixtureRecord

SAMPLES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "flashscore"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
LEAGUES = list(PAGES)
# MADE UP: near the 2026/27 kickoffs, so the parser raises no far-kickoff warning.
FETCHED_AT = datetime(2026, 12, 1, 8, 0, 0, tzinfo=UTC)
BAD_BODY = b"MADE UP: this is not a Flashscore page"
FORBIDDEN_HEADERS = {"cookie", "authorization", "proxy-authorization", "set-cookie"}


def _raw(body: bytes, url: str = "https://example.invalid/fixtures/") -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url=url,
        status=200,
        headers={},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=1,
    )


def _sample_body(league_key: str) -> bytes:
    path = SAMPLES / PAGES[league_key]
    if not path.is_file():
        pytest.skip(f"real sample {path.name} is not in tests/fixtures/flashscore")
    return path.read_bytes()


class FakeFetcher:
    """MADE UP. Records every request and answers with a fixed body or raises a fixed error."""

    def __init__(self, body: bytes = BAD_BODY, error: Exception | None = None) -> None:
        self.body = body
        self.error = error
        self.requests: list[FetchRequest] = []
        self.closed = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return _raw(self.body, request.url)

    async def aclose(self) -> None:
        self.closed += 1


class NetworkForbiddenFetcher:
    """MADE UP. Fails the test if the adapter reaches for the network through its fetcher."""

    async def fetch(self, request: FetchRequest) -> RawResponse:
        raise AssertionError("the adapter called the fetcher, which would reach the network")

    async def aclose(self) -> None:
        raise AssertionError("the adapter must not close the fetcher it was given")


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any socket connection to the outside world fails at once.

    Loopback is let through: on Windows the asyncio event loop opens a
    127.0.0.1 socket pair for itself, and that is not "the network".
    """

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


def _adapter(fetcher: Fetcher) -> FlashscoreFixturesAdapter:
    return FlashscoreFixturesAdapter(fetcher)


# ---- the request is built from the configuration ------------------------------------------------


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_the_request_is_built_exactly_as_configured(league_key: str) -> None:
    fetcher = FakeFetcher()
    with pytest.raises(SourceFormatError):
        await _adapter(fetcher).fetch_fixtures(league_key)
    assert len(fetcher.requests) == 1
    request = fetcher.requests[0]
    assert request.source is Source.FLASHSCORE
    assert request.url == build_fixtures_url(league_key)
    assert dict(request.headers) == dict(FLASHSCORE_FIXTURES_CONFIG.headers)
    assert request.expect == "html"


def test_the_two_leagues_get_two_different_urls() -> None:
    assert build_fixtures_url(PREMIER_LEAGUE_KEY) != build_fixtures_url(LA_LIGA_KEY)


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_no_cookie_or_authorization_header_is_ever_sent(league_key: str) -> None:
    fetcher = FakeFetcher()
    with pytest.raises(SourceFormatError):
        await _adapter(fetcher).fetch_fixtures(league_key)
    names = {name.lower() for name in fetcher.requests[0].headers}
    assert names
    assert names.isdisjoint(FORBIDDEN_HEADERS)


async def test_the_headers_are_a_fresh_copy_each_call() -> None:
    fetcher = FakeFetcher()
    adapter = _adapter(fetcher)
    for _ in range(2):
        with pytest.raises(SourceFormatError):
            await adapter.fetch_fixtures(PREMIER_LEAGUE_KEY)
    first, second = fetcher.requests
    assert first.headers == second.headers
    assert first.headers is not second.headers
    assert dict(first.headers) == dict(FLASHSCORE_FIXTURES_CONFIG.headers)


async def test_a_changed_configuration_changes_the_request() -> None:
    """The adapter uses the configuration it is given, not a copy written in its own module."""
    config = replace(FLASHSCORE_FIXTURES_CONFIG, base_url="https://config-made-up.invalid")
    fetcher = FakeFetcher()
    with pytest.raises(SourceFormatError):
        await FlashscoreFixturesAdapter(fetcher, config).fetch_fixtures(LA_LIGA_KEY)
    assert fetcher.requests[0].url == build_fixtures_url(LA_LIGA_KEY, config)
    assert fetcher.requests[0].url.startswith("https://config-made-up.invalid/")


# ---- results and errors -------------------------------------------------------------------------


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_the_result_is_the_parse_result_and_the_fetch_happens_once(league_key: str) -> None:
    body = _sample_body(league_key)
    fetcher = FakeFetcher(body=body)
    result = await _adapter(fetcher).fetch_fixtures(league_key)
    assert len(fetcher.requests) == 1
    expected = parse_fixtures(_raw(body, build_fixtures_url(league_key)), league_key)
    assert result == expected
    assert result.records
    assert result.source is Source.FLASHSCORE
    assert result.body_sha256 == hashlib.sha256(body).hexdigest()
    assert all(isinstance(record, FixtureRecord) for record in result.records)
    assert fetcher.closed == 0


async def test_a_fetch_error_passes_through_as_the_same_object() -> None:
    errors: list[Exception] = [
        SourceBlockedError(Source.FLASHSCORE, "MADE UP block", status=403),
        SourceTimeoutError(Source.FLASHSCORE, "MADE UP timeout"),
        SourceCoolDownError(
            Source.FLASHSCORE,
            "MADE UP cool-down",
            retry_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
            retry_after_seconds=60.0,
        ),
    ]
    for error in errors:
        fetcher = FakeFetcher(error=error)
        with pytest.raises(type(error)) as caught:
            await _adapter(fetcher).fetch_fixtures(PREMIER_LEAGUE_KEY)
        assert caught.value is error
        assert len(fetcher.requests) == 1


async def test_a_parse_error_passes_through_as_a_format_error() -> None:
    fetcher = FakeFetcher(body=BAD_BODY)
    with pytest.raises(SourceFormatError) as caught:
        await _adapter(fetcher).fetch_fixtures(LA_LIGA_KEY)
    assert type(caught.value) is SourceFormatError
    direct = None
    try:
        parse_response(_raw(BAD_BODY), partial(parse_fixtures, league_key=LA_LIGA_KEY))
    except SourceFormatError as error:
        direct = error
    assert direct is not None
    assert str(caught.value) == str(direct)
    assert len(fetcher.requests) == 1


@pytest.mark.parametrize("league_key", ["", "premier-league ", "PREMIER-LEAGUE", "made-up-league"])
async def test_an_unknown_league_key_fails_clearly_and_nothing_is_fetched(league_key: str) -> None:
    fetcher = FakeFetcher()
    with pytest.raises(UnknownLeagueError) as caught:
        await _adapter(fetcher).fetch_fixtures(league_key)
    assert PREMIER_LEAGUE_KEY in str(caught.value)
    assert LA_LIGA_KEY in str(caught.value)
    assert fetcher.requests == []


async def test_a_missing_league_key_fails_clearly_and_nothing_is_fetched() -> None:
    fetcher = FakeFetcher()
    with pytest.raises(UnknownLeagueError, match="league key is required"):
        await _adapter(fetcher).fetch_fixtures()
    assert fetcher.requests == []


async def test_the_network_forbidden_fetcher_is_never_reached_for_a_bad_key() -> None:
    with pytest.raises(UnknownLeagueError):
        await _adapter(NetworkForbiddenFetcher()).fetch_fixtures("made-up-league")


async def test_the_network_forbidden_fetcher_does_fail_when_reached() -> None:
    """Proves the guard works: a good key does reach the fetcher, and the guard error is raised
    (it is an AssertionError, which the adapter does not catch or wrap)."""
    with pytest.raises(AssertionError, match="called the fetcher"):
        await _adapter(NetworkForbiddenFetcher()).fetch_fixtures(PREMIER_LEAGUE_KEY)


async def test_the_socket_guard_blocks_a_real_connection_attempt() -> None:
    with pytest.raises(AssertionError, match="network"):
        socket.getaddrinfo("example.invalid", 80)


# ---- protocol, statelessness --------------------------------------------------------------------


def test_the_adapter_satisfies_the_fixtures_capability_protocol() -> None:
    adapter = _adapter(FakeFetcher())
    assert isinstance(adapter, SourceAdapter)
    assert isinstance(adapter, FixturesProvider)
    assert adapter.source is Source.FLASHSCORE
    typed: FixturesProvider = adapter  # mypy checks the full signature here
    assert typed.source is Source.FLASHSCORE


def test_the_adapter_provides_no_other_capability() -> None:
    from fanfeed.sources.capabilities import (
        LineupsProvider,
        LiveStateProvider,
        MatchDetailProvider,
        RatingsProvider,
    )

    adapter = _adapter(FakeFetcher())
    for protocol in (LiveStateProvider, MatchDetailProvider, LineupsProvider, RatingsProvider):
        assert not isinstance(adapter, protocol)


async def test_two_calls_on_one_instance_with_different_keys_are_independent() -> None:
    pages = {key: _sample_body(key) for key in LEAGUES}

    class ByUrlFetcher(FakeFetcher):
        async def fetch(self, request: FetchRequest) -> RawResponse:
            self.requests.append(request)
            for key in LEAGUES:
                if request.url == build_fixtures_url(key):
                    return _raw(pages[key], request.url)
            raise AssertionError("an unexpected URL")

    fetcher = ByUrlFetcher()
    adapter = _adapter(fetcher)
    epl = await adapter.fetch_fixtures(PREMIER_LEAGUE_KEY)
    liga = await adapter.fetch_fixtures(LA_LIGA_KEY)
    epl_again = await adapter.fetch_fixtures(PREMIER_LEAGUE_KEY)
    assert {record.league_name for record in epl.records} == {PREMIER_LEAGUE_KEY}
    assert {record.league_name for record in liga.records} == {LA_LIGA_KEY}
    assert epl.body_sha256 != liga.body_sha256
    assert epl == epl_again
    assert epl is not epl_again
    assert [request.url for request in fetcher.requests] == [
        build_fixtures_url(PREMIER_LEAGUE_KEY),
        build_fixtures_url(LA_LIGA_KEY),
        build_fixtures_url(PREMIER_LEAGUE_KEY),
    ]


async def test_the_instance_holds_no_result_between_calls() -> None:
    adapter = _adapter(FakeFetcher(body=_sample_body(PREMIER_LEAGUE_KEY)))
    before = dict(vars(adapter))
    result = await adapter.fetch_fixtures(PREMIER_LEAGUE_KEY)
    after = vars(adapter)
    assert set(after) == {"_fetcher", "_config"}
    assert after == before
    for value in after.values():
        assert value is not result
        assert not isinstance(value, ParseResult)


async def test_a_failed_call_leaves_the_instance_usable_and_unchanged() -> None:
    fetcher = FakeFetcher()
    adapter = _adapter(fetcher)
    with pytest.raises(UnknownLeagueError):
        await adapter.fetch_fixtures("made-up-league")
    fetcher.body = _sample_body(LA_LIGA_KEY)
    result = await adapter.fetch_fixtures(LA_LIGA_KEY)
    assert result.records


# ---- closing checks -----------------------------------------------------------------------------


URL_LIKE = re.compile(
    r"https?://|www\.|\.(?:com|net|org|in|io|invalid)\b|/football/", re.IGNORECASE
)


def test_no_url_is_hard_coded_in_the_adapter_module() -> None:
    source = Path(adapter_module.__file__).read_text(encoding="utf-8")
    assert "def fetch_fixtures" in source  # the scan reads the right file
    assert URL_LIKE.findall(source) == []


def test_the_url_scan_would_find_a_url() -> None:
    assert URL_LIKE.search('url = "https://example.invalid/x"')
    assert URL_LIKE.search("path = '/football/england/'")


def test_the_adapter_module_reads_no_environment_clock_or_file() -> None:
    source = Path(adapter_module.__file__).read_text(encoding="utf-8")
    for forbidden in ("os.environ", "getenv", "datetime", "time.", "open(", "socket", "curl_cffi"):
        assert forbidden not in source, forbidden


def test_the_adapter_is_not_registered_yet() -> None:
    from fanfeed.sources.registry import AdapterRegistry

    registry = AdapterRegistry()
    assert not registry.has(Source.FLASHSCORE, Capability.FIXTURES)


def test_the_real_samples_are_unchanged_by_these_tests(real_sample_guard: dict[str, str]) -> None:
    if not real_sample_guard:
        pytest.skip("no real samples in tests/fixtures/flashscore: nothing to compare")
    present = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in SAMPLES.iterdir()
        if path.name in real_sample_guard
    }
    assert present == real_sample_guard


async def test_the_samples_hash_the_same_after_a_real_page_goes_through_the_adapter() -> None:
    names = list(PAGES.values())
    if not all((SAMPLES / name).is_file() for name in names):
        pytest.skip("a real fixtures page is not in tests/fixtures/flashscore")
    before = {name: hashlib.sha256((SAMPLES / name).read_bytes()).hexdigest() for name in names}
    for key in LEAGUES:
        await _adapter(FakeFetcher(body=_sample_body(key))).fetch_fixtures(key)
    after = {name: hashlib.sha256((SAMPLES / name).read_bytes()).hexdigest() for name in names}
    assert before == after
