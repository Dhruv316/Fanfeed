"""Flashscore fixtures, end to end with `ReplayFetcher` (A07c part 3). Offline.

The adapter is served by `ReplayFetcher` with the REAL samples (tests/fixtures/flashscore, read
only) and compared with `parse_fixtures` called directly on the same raw response values. The
"chosen" samples are the two HTML fixtures pages (one per league), the kind the A07 study chose;
the JSON samples next to them are not used by the adapter and are only hashed.

Everything marked MADE UP is invented test data and proves nothing about the site: the made-up
samples are written into pytest's temporary folder (never into tests/fixtures), because the
`ReplayFetcher` serves files. A test that needs a real sample skips with a reason when it is
absent. Nothing here reaches the network.
"""

import hashlib
import socket
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fanfeed.config.settings import load_settings
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceEmptyResultError, SourceError, SourceFormatError
from fanfeed.sources.default_adapters import build_registry
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.config import (
    FLASHSCORE_FIXTURES_CONFIG,
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    UnknownLeagueError,
    build_fixtures_url,
)
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

SAMPLES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "flashscore"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
LEAGUES = list(PAGES)
# The capture time of each page, from the file name and tests/fixtures/flashscore/_notes.md. The
# `ReplayFetcher` must hand this over as `fetched_at`; it is written here, not read back from it.
CAPTURED_AT = {
    PREMIER_LEAGUE_KEY: datetime(2026, 11, 29, 9, 14, 51, tzinfo=UTC),
    LA_LIGA_KEY: datetime(2026, 11, 30, 20, 22, 19, tzinfo=UTC),
}
# The page URLs as written in _notes.md for the two samples (observed, not built by our code).
NOTES_URL = {
    PREMIER_LEAGUE_KEY: "https://www.flashscore.in/football/england/epl/fixtures/",
    LA_LIGA_KEY: "https://www.flashscore.in/football/spain/laliga/fixtures/",
}
# How these counts were made (independently of the parser): the `fixtures` feed is the text
# between the two backticks after `cjs.initialFeeds['fixtures']`; every match record in it starts
# with the key `AA` followed by the separator `÷`, so the number of `AA÷` in the feed is the
# number of matches. `_count_matches` below repeats this count on the real file at run time, and
# these numbers are what that count gave when it was done by hand (110 and 120, as in A07a/A07b).
EXPECTED_COUNT = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}
# SHA-256 of the real pages, as recorded in docs/BUILD_LOG.md and unchanged since.
SAMPLE_SHA256 = {
    PAGES[PREMIER_LEAGUE_KEY]: "4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076",
    PAGES[LA_LIGA_KEY]: "a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74",
}
FORBIDDEN_HEADERS = {"cookie", "authorization", "proxy-authorization", "set-cookie"}
FEED_MARKER = b"cjs.initialFeeds['fixtures']"
MATCH_KEY = "AA÷".encode()
# MADE UP: the capture time in the file name of every made-up sample below.
MADE_UP_NAME = "fixtures_na_20261201-080000"
MADE_UP_FETCHED_AT = datetime(2026, 12, 1, 8, 0, 0, tzinfo=UTC)


# ---- helpers ------------------------------------------------------------------------------------


def _real_body(league_key: str) -> bytes:
    path = SAMPLES / PAGES[league_key]
    if not path.is_file():
        pytest.skip(f"real sample {path.name} is not in tests/fixtures/flashscore")
    return path.read_bytes()


def _count_matches(body: bytes) -> int:
    """The independent count: `AA÷` keys between the backticks of the `fixtures` feed."""
    start = body.index(b"`", body.index(FEED_MARKER)) + 1
    end = body.index(b"`", start)
    return body[start:end].count(MATCH_KEY)


def _direct_raw(league_key: str, body: bytes) -> RawResponse:
    """The raw response the `ReplayFetcher` is documented to give for a real page."""
    return RawResponse(
        source=Source.FLASHSCORE,
        url=NOTES_URL[league_key],
        status=200,
        headers={"content-type": "text/html"},
        body=body,
        fetched_at=CAPTURED_AT[league_key],
        elapsed_ms=0,
        redirects=0,
    )


def _replay(league_key: str) -> ReplayFetcher:
    """A fetcher that serves one real page for the exact URL of `league_key` and no other URL."""
    chosen = ReplaySelection(file_name=PAGES[league_key])
    return ReplayFetcher(
        SAMPLES.parent, Source.FLASHSCORE, routes={build_fixtures_url(league_key): chosen}
    )


class NetworkForbiddenFetcher:
    """MADE UP. Fails the test if anything fetches through it, and counts the attempts."""

    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        raise AssertionError("a fetch reached the network fetcher")

    async def aclose(self) -> None:
        return None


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


def _hash_folder() -> dict[str, str]:
    """SHA-256 of every file in the real samples folder (all five), by file name."""
    if not SAMPLES.is_dir():
        return {}
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.iterdir())
        if path.is_file()
    }


@pytest.fixture(scope="module", autouse=True)
def _samples_unchanged() -> Iterator[dict[str, str]]:
    """Hash the real samples before and after this module: no test here may change one."""
    before = _hash_folder()
    yield before
    assert _hash_folder() == before


@dataclass(frozen=True)
class MadeUpSample:
    """A made-up sample written into pytest's temporary folder, laid out like the real one."""

    root: Path
    file_name: str

    def fetcher(self, league_key: str) -> ReplayFetcher:
        chosen = ReplaySelection(file_name=self.file_name)
        return ReplayFetcher(
            self.root,
            Source.FLASHSCORE,
            routes={build_fixtures_url(league_key): chosen},
        )

    def raw(self, league_key: str, body: bytes, content_type: str) -> RawResponse:
        return RawResponse(
            source=Source.FLASHSCORE,
            url=build_fixtures_url(league_key),
            status=200,
            headers={"content-type": content_type},
            body=body,
            fetched_at=MADE_UP_FETCHED_AT,
            elapsed_ms=0,
            redirects=0,
        )


def _write_made_up(tmp_path: Path, body: bytes, extension: str) -> MadeUpSample:
    folder = tmp_path / Source.FLASHSCORE.value
    folder.mkdir()
    name = f"{MADE_UP_NAME}.{extension}"
    (folder / name).write_bytes(body)
    return MadeUpSample(tmp_path, name)


# ---- the adapter end to end on the real pages ---------------------------------------------------


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_the_adapter_returns_the_same_result_as_the_parser_called_directly(
    league_key: str,
) -> None:
    body = _real_body(league_key)
    replay = _replay(league_key)
    result = await FlashscoreFixturesAdapter(replay).fetch_fixtures(league_key)

    direct = parse_fixtures(_direct_raw(league_key, body), league_key)
    assert result == direct
    assert result.source is Source.FLASHSCORE
    assert result.fetched_at == CAPTURED_AT[league_key]
    assert result.body_sha256 == hashlib.sha256(body).hexdigest()
    assert result.records == direct.records
    assert result.skipped == direct.skipped
    assert result.warnings == direct.warnings
    assert replay.served_files == (PAGES[league_key],)


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_the_record_count_is_the_independent_count(league_key: str) -> None:
    body = _real_body(league_key)
    result = await FlashscoreFixturesAdapter(_replay(league_key)).fetch_fixtures(league_key)
    assert _count_matches(body) == EXPECTED_COUNT[league_key]
    assert len(result.records) == EXPECTED_COUNT[league_key]
    assert len(result.records) == _count_matches(body)
    assert all(isinstance(record, FixtureRecord) for record in result.records)
    assert {record.league_name for record in result.records} == {league_key}
    assert result.warnings == ()
    assert not result.is_empty


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_the_replay_fetcher_receives_the_request_the_configuration_defines(
    league_key: str,
) -> None:
    _real_body(league_key)
    replay = _replay(league_key)
    await FlashscoreFixturesAdapter(replay).fetch_fixtures(league_key)
    assert len(replay.requests) == 1
    request = replay.requests[0]
    assert request.source is Source.FLASHSCORE
    assert request.url == build_fixtures_url(league_key)
    assert request.url == NOTES_URL[league_key]
    assert dict(request.headers) == dict(FLASHSCORE_FIXTURES_CONFIG.headers)
    assert request.expect == "html"
    names = {name.lower() for name in request.headers}
    assert names
    assert names.isdisjoint(FORBIDDEN_HEADERS)


async def test_each_league_gets_its_own_page_when_one_fetcher_serves_both() -> None:
    for league_key in LEAGUES:
        _real_body(league_key)
    replay = ReplayFetcher(
        SAMPLES.parent,
        Source.FLASHSCORE,
        routes={build_fixtures_url(key): ReplaySelection(file_name=PAGES[key]) for key in LEAGUES},
    )
    adapter = FlashscoreFixturesAdapter(replay)
    epl = await adapter.fetch_fixtures(PREMIER_LEAGUE_KEY)
    liga = await adapter.fetch_fixtures(LA_LIGA_KEY)
    assert replay.served_files == (PAGES[PREMIER_LEAGUE_KEY], PAGES[LA_LIGA_KEY])
    assert [request.url for request in replay.requests] == [
        NOTES_URL[PREMIER_LEAGUE_KEY],
        NOTES_URL[LA_LIGA_KEY],
    ]
    assert {record.league_name for record in epl.records} == {PREMIER_LEAGUE_KEY}
    assert {record.league_name for record in liga.records} == {LA_LIGA_KEY}
    assert len(epl.records) == EXPECTED_COUNT[PREMIER_LEAGUE_KEY]
    assert len(liga.records) == EXPECTED_COUNT[LA_LIGA_KEY]
    assert epl.body_sha256 != liga.body_sha256


async def test_an_unknown_league_key_never_reaches_the_replay_fetcher() -> None:
    _real_body(PREMIER_LEAGUE_KEY)
    replay = _replay(PREMIER_LEAGUE_KEY)
    with pytest.raises(UnknownLeagueError):
        await FlashscoreFixturesAdapter(replay).fetch_fixtures("made-up-league")
    assert replay.requests == ()
    assert replay.served_files == ()


# ---- the adapter from the registry --------------------------------------------------------------


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_the_registered_adapter_gives_the_direct_adapter_result(league_key: str) -> None:
    _real_body(league_key)
    direct_replay = _replay(league_key)
    direct = await FlashscoreFixturesAdapter(direct_replay).fetch_fixtures(league_key)

    replay = _replay(league_key)
    forbidden = {source: NetworkForbiddenFetcher() for source in Source}
    inner: dict[Source, Any] = dict(forbidden)
    inner[Source.FLASHSCORE] = replay  # the ReplayFetcher takes the place of the real client
    registry = build_registry(load_settings({}), inner)
    try:
        adapter = registry.fixtures(Source.FLASHSCORE)
        assert isinstance(adapter, FlashscoreFixturesAdapter)
        from_registry = await adapter.fetch_fixtures(league_key)
    finally:
        await registry.aclose()

    assert from_registry == direct
    assert len(from_registry.records) == EXPECTED_COUNT[league_key]
    assert replay.served_files == (PAGES[league_key],)
    assert len(replay.requests) == 1
    assert replay.requests[0].url == direct_replay.requests[0].url
    assert replay.requests[0].url == build_fixtures_url(league_key)
    assert {name.lower() for name in replay.requests[0].headers}.isdisjoint(FORBIDDEN_HEADERS)
    for source, fetcher in forbidden.items():
        assert fetcher.calls == 0, source


async def test_the_registered_adapter_rejects_an_unknown_league_and_fetches_nothing() -> None:
    forbidden = {source: NetworkForbiddenFetcher() for source in Source}
    inner: dict[Source, Any] = dict(forbidden)
    registry = build_registry(load_settings({}), inner)
    try:
        adapter = registry.fixtures(Source.FLASHSCORE)
        assert isinstance(adapter, FlashscoreFixturesAdapter)
        with pytest.raises(UnknownLeagueError):
            await adapter.fetch_fixtures("made-up-league")
    finally:
        await registry.aclose()
    for source, fetcher in forbidden.items():
        assert fetcher.calls == 0, source


# ---- errors end to end --------------------------------------------------------------------------


async def _adapter_error(fetcher: ReplayFetcher, league_key: str) -> SourceError:
    with pytest.raises(SourceError) as caught:
        await FlashscoreFixturesAdapter(fetcher).fetch_fixtures(league_key)
    return caught.value


def _direct_error(raw: RawResponse, league_key: str) -> SourceError:
    with pytest.raises(SourceError) as caught:
        parse_fixtures(raw, league_key)
    return caught.value


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_made_up_empty_body_gives_the_changed_format_error(
    league_key: str, tmp_path: Path
) -> None:
    sample = _write_made_up(tmp_path, b"", "html")  # MADE UP: an empty 200 answer
    fetcher = sample.fetcher(league_key)
    error = await _adapter_error(fetcher, league_key)
    direct = _direct_error(sample.raw(league_key, b"", "text/html"), league_key)
    assert type(error) is SourceFormatError
    assert type(error) is type(direct)
    assert str(error) == str(direct)
    assert "empty" in str(error)
    assert len(fetcher.requests) == 1


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_made_up_wrong_content_type_gives_the_changed_format_error(
    league_key: str, tmp_path: Path
) -> None:
    # MADE UP: a JSON body in a .json sample; the replay derives the type application/json.
    body = b'{"MADE UP": "secret-looking-value-12345"}'
    sample = _write_made_up(tmp_path, body, "json")
    fetcher = sample.fetcher(league_key)
    error = await _adapter_error(fetcher, league_key)
    direct = _direct_error(sample.raw(league_key, body, "application/json"), league_key)
    assert type(error) is SourceFormatError
    assert type(error) is type(direct)
    assert str(error) == str(direct)
    assert "content type" in str(error)
    assert "application/json" not in str(error)
    assert "secret-looking-value-12345" not in str(error)
    assert "MADE UP" not in str(error)


def _cut_points(body: bytes) -> dict[str, int]:
    """Two cuts of a real page, worked out from its structure: inside the `fixtures` feed (half
    way between the opening and the closing backtick) and after the feed, right before `</html>`.
    """
    start = body.index(b"`", body.index(FEED_MARKER)) + 1
    end = body.index(b"`", start)
    return {
        "inside the fixtures feed": (start + end) // 2,
        "after the feed, before the closing tag": body.rindex(b"</html>"),
    }


@pytest.mark.parametrize("league_key", LEAGUES)
@pytest.mark.parametrize(
    "where", ["inside the fixtures feed", "after the feed, before the closing tag"]
)
async def test_a_truncated_copy_of_a_real_page_gives_the_changed_format_error(
    league_key: str, where: str, tmp_path: Path
) -> None:
    full = _real_body(league_key)
    cut = full[: _cut_points(full)[where]]  # cut IN MEMORY, written only to the temporary folder
    assert 0 < len(cut) < len(full)
    sample = _write_made_up(tmp_path, cut, "html")
    fetcher = sample.fetcher(league_key)
    error = await _adapter_error(fetcher, league_key)
    direct = _direct_error(sample.raw(league_key, cut, "text/html"), league_key)
    assert type(error) is SourceFormatError
    assert type(error) is type(direct)
    assert str(error) == str(direct)
    # no body text in the message: no team name of the page, and the message stays short
    full_result = parse_fixtures(_direct_raw(league_key, full), league_key)
    names = {record.home_team_name for record in full_result.records}
    names |= {record.away_team_name for record in full_result.records}
    assert names
    for name in names:
        assert name not in str(error)
    assert len(str(error)) < 300


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_a_copy_cut_only_by_the_final_line_break_still_gives_the_full_result(
    league_key: str, tmp_path: Path
) -> None:
    """Control for the truncation tests: a page that lost only trailing white space (the one cut
    the A07b rules call harmless) is accepted, so the errors above come from lost content."""
    full = _real_body(league_key)
    stripped = full.rstrip()
    assert stripped.endswith(b"</html>")
    sample = _write_made_up(tmp_path, stripped, "html")
    result = await FlashscoreFixturesAdapter(sample.fetcher(league_key)).fetch_fixtures(league_key)
    assert len(result.records) == EXPECTED_COUNT[league_key]


async def test_made_up_http_204_style_empty_answer_error_is_the_typed_empty_result_error() -> None:
    """The replay always answers 200, so the 204 rule is checked on the parser's side only: the
    adapter passes a parser error through unchanged (A07c part 1), proved here with a fetcher
    that answers 204. MADE UP."""

    class NoContent:
        async def fetch(self, request: FetchRequest) -> RawResponse:
            return RawResponse(
                source=Source.FLASHSCORE,
                url=request.url,
                status=204,
                headers={},
                body=b"",
                fetched_at=MADE_UP_FETCHED_AT,
                elapsed_ms=0,
            )

        async def aclose(self) -> None:
            return None

    adapter = FlashscoreFixturesAdapter(NoContent())
    with pytest.raises(SourceEmptyResultError) as caught:
        await adapter.fetch_fixtures(PREMIER_LEAGUE_KEY)
    assert type(caught.value) is SourceEmptyResultError


# ---- no network, samples unchanged --------------------------------------------------------------


async def test_the_network_forbidden_fetcher_does_fail_when_reached() -> None:
    """Proves the guard works: a good key reaches the fetcher and the guard error comes out."""
    fetcher = NetworkForbiddenFetcher()
    with pytest.raises(AssertionError, match="network fetcher"):
        await FlashscoreFixturesAdapter(fetcher).fetch_fixtures(PREMIER_LEAGUE_KEY)
    assert fetcher.calls == 1


def test_the_socket_guard_blocks_a_real_connection_attempt() -> None:
    with pytest.raises(AssertionError, match="network"):
        socket.getaddrinfo("example.invalid", 80)


@pytest.mark.parametrize("league_key", LEAGUES)
def test_the_real_page_is_the_one_the_log_records(league_key: str) -> None:
    body = _real_body(league_key)
    assert hashlib.sha256(body).hexdigest() == SAMPLE_SHA256[PAGES[league_key]]


async def test_running_the_replay_leaves_every_real_sample_unchanged(
    _samples_unchanged: dict[str, str],
) -> None:
    if not _samples_unchanged:
        pytest.skip("no real samples in tests/fixtures/flashscore: nothing to compare")
    for league_key in LEAGUES:
        _real_body(league_key)
    before = _hash_folder()
    assert before == _samples_unchanged
    counts = []
    for league_key in LEAGUES:
        adapter = FlashscoreFixturesAdapter(_replay(league_key))
        counts.append(len((await adapter.fetch_fixtures(league_key)).records))
    assert counts == [110, 120]
    assert _hash_folder() == before
