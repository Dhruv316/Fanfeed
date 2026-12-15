"""Flashscore live state adapter (A10b step 2). Offline.

Fetchers here are MADE UP and prove nothing about the site, except `ReplayFetcher`, which serves
the REAL day feed samples. The real samples and `_notes.md` are only read. A socket guard blocks
any real connection.
"""

import hashlib
import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceError,
    SourceFormatError,
    SourceTimeoutError,
)
from fanfeed.sources.capabilities import LiveStateProvider
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.flashscore.config import (
    FLASHSCORE_FIXTURES_CONFIG,
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    UnknownLeagueError,
)
from fanfeed.sources.flashscore.live_state_adapter import FlashscoreLiveStateAdapter
from fanfeed.sources.flashscore.live_state_parser import parse_live_states
from fanfeed.sources.flashscore.live_status_config import (
    DAY_FEED_ACCEPTED_CONTENT_TYPES,
    FINISHED_TAB_DAY_OFFSET,
    FLASHSCORE_DAY_FEED_CONFIG,
    InvalidDayOffsetError,
    build_finished_tab_day_feed_url,
    build_live_tab_day_feed_url,
)
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.sample_listing import parse_sample_name
from tests.fakes.scores365_adapter import FORBIDDEN_HEADERS, guard_sockets

SAMPLES: Final = Path(__file__).resolve().parents[1] / "fixtures" / "flashscore"
ROOT: Final = Path(__file__).resolve().parents[2]
LIVE_SAMPLE: Final = "live_list_live_20261213-153824.txt"
FINISHED_SAMPLE: Final = "fixtures_finished_20261213-205701.txt"
FETCHED_AT: Final = datetime(2026, 12, 13, 15, 38, 24, tzinfo=UTC)  # MADE UP, as the sample
# MADE UP: a tiny complete day feed with one of our matches (second half, 1-0).
MADE_UP_FEED: Final = (
    "SA÷1¬~ZA÷MADE UP¬ZE÷SY30SsKF¬ZC÷CfoA8Dmm¬~AA÷madeUp01¬AC÷13¬AG÷1¬AH÷0¬~~A1÷x¬~"
).encode()
needs_samples = pytest.mark.skipif(
    not all((SAMPLES / name).is_file() for name in (LIVE_SAMPLE, FINISHED_SAMPLE)),
    reason="the two real day feed samples are not in tests/fixtures/flashscore",
)


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    guard_sockets(monkeypatch)


class FakeFetcher:
    """MADE UP. Records every request; answers with a fixed body or raises a fixed error."""

    def __init__(
        self,
        body: bytes = MADE_UP_FEED,
        error: Exception | None = None,
        content_type: str = "text/plain",
    ) -> None:
        self.body = body
        self.error = error
        self.content_type = content_type
        self.requests: list[FetchRequest] = []

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return RawResponse(
            source=request.source,
            url=request.url,
            status=200,
            headers={"content-type": self.content_type},
            body=self.body,
            fetched_at=FETCHED_AT,
            elapsed_ms=1,
        )

    async def aclose(self) -> None:
        raise AssertionError("the adapter must not close the fetcher it was given")


class ForbiddenFetcher:
    """MADE UP. Fails the test if the adapter reaches for the network through its fetcher."""

    async def aclose(self) -> None:
        return None

    async def fetch(self, request: FetchRequest) -> RawResponse:
        raise AssertionError("the adapter called the fetcher, which would reach the network")


def _hashes() -> dict[str, str]:
    if not SAMPLES.is_dir():
        return {}
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.iterdir())
        if path.is_file()
    }


# ---- the request -------------------------------------------------------------------------------


async def test_the_request_is_exactly_what_the_a10_configuration_builds() -> None:
    fetcher = FakeFetcher()
    result = await FlashscoreLiveStateAdapter(fetcher).fetch_live_state()
    assert len(fetcher.requests) == 1  # one fetch call per adapter call
    request = fetcher.requests[0]
    assert request.source is Source.FLASHSCORE
    assert request.url == build_live_tab_day_feed_url()
    assert dict(request.headers) == FLASHSCORE_DAY_FEED_CONFIG.request_headers()
    assert request.expect == "text"
    assert {name.lower() for name in request.headers}.isdisjoint(FORBIDDEN_HEADERS)
    assert [record.match_id for record in result.records] == ["madeUp01"]


async def test_each_call_makes_one_request_and_keeps_nothing() -> None:
    fetcher = FakeFetcher()
    adapter = FlashscoreLiveStateAdapter(fetcher)
    await adapter.fetch_live_state()
    await adapter.fetch_live_state(FINISHED_TAB_DAY_OFFSET)
    await adapter.fetch_live_state("0")
    assert [request.url for request in fetcher.requests] == [
        build_live_tab_day_feed_url(),
        build_finished_tab_day_feed_url(),
        build_live_tab_day_feed_url(),
    ]


async def test_the_headers_given_to_the_fetcher_are_a_copy() -> None:
    fetcher = FakeFetcher()
    await FlashscoreLiveStateAdapter(fetcher).fetch_live_state()
    request: Any = fetcher.requests[0]
    request.headers["x-changed"] = "1"
    assert "x-changed" not in FLASHSCORE_DAY_FEED_CONFIG.request_headers()


def _recorded_url(name: str) -> str | None:
    notes = SAMPLES / "_notes.md"
    if not notes.is_file():
        return None
    found = re.search(rf"^## {re.escape(name)}\n- URL: (\S+)$", notes.read_text("utf-8"), re.M)
    return None if found is None else found.group(1)


def _a10_study_url(name: str) -> str | None:
    log = ROOT / "docs" / "BUILD_LOG.md"
    if not log.is_file():
        return None
    for line in log.read_text("utf-8").splitlines():
        if line.startswith(f"| `{name}`"):
            found = re.search(r"`([^`]+)`", line.strip("|").split("|")[2])
            return None if found is None else found.group(1)
    return None


TAIL_PARTS: Final = ("kind", "sport", "day offset", "tz", "locale", "last")


def _parts(url: str) -> dict[str, str]:
    """`https://host/26/x/feed/f_1_0_5_en-india_1` -> named parts. A URL cut after the host
    (the study records only `.../x/feed/<tail>`) has no host, project or version part."""
    values = dict(zip(TAIL_PARTS, url.split("/feed/", 1)[1].split("_"), strict=True))
    if url.startswith("https://"):
        host, project, version = url.split("/")[2:5]
        values |= {"host": host, "project": project, "version": version}
    return values


def _differences(built: str, recorded: str) -> list[str]:
    one, two = _parts(built), _parts(recorded)
    return sorted(name for name in two if one.get(name) != two[name])


def test_the_url_equals_the_one_in_notes_for_the_live_tab_sample() -> None:
    recorded = _recorded_url(LIVE_SAMPLE)
    if recorded is None:
        pytest.skip(f"_notes.md has no entry for {LIVE_SAMPLE}; the study-based test runs instead")
    assert _differences(build_live_tab_day_feed_url(), recorded) == []
    assert build_live_tab_day_feed_url() == recorded


def test_the_url_equals_the_a10_study_record_for_the_live_tab_sample() -> None:
    # `_notes.md` has no entry for the 2026-12-13 day feed samples. The A10 study table records
    # `.../x/feed/f_1_0_5_en-india_1` for the live tab sample, after the host only: the host
    # of the live URL is UNVERIFIED.
    recorded = _a10_study_url(LIVE_SAMPLE)
    if recorded is None:
        pytest.skip("docs/BUILD_LOG.md has no A10 table row for the live tab sample")
    differing = _differences(build_live_tab_day_feed_url(), recorded)
    assert differing == [], f"the built URL differs from the study record in: {differing}"


def test_the_difference_finder_names_the_parameter() -> None:
    built = build_live_tab_day_feed_url()
    assert _differences(built, built.replace("f_1_0_", "f_1_-1_")) == ["day offset"]
    assert _differences(built, built.replace("en-india", "en-gb")) == ["locale"]


# ---- bad input fails before any fetch ----------------------------------------------------------


@pytest.mark.parametrize("offset", [1, -2, 7, 99, "x", "", " ", "0.5", True, "1e1"])  # made up
async def test_a_day_offset_outside_the_documented_range_fails_before_any_fetch(
    offset: Any,
) -> None:
    fetcher = FakeFetcher()
    with pytest.raises(InvalidDayOffsetError):
        await FlashscoreLiveStateAdapter(fetcher).fetch_live_state(offset)
    assert fetcher.requests == []


@pytest.mark.parametrize(
    "keys",
    [["serie-a"], [""], ["PREMIER-LEAGUE"], ["premier-league "], [PREMIER_LEAGUE_KEY, "made-up"]],
)
async def test_an_unknown_league_key_fails_before_any_fetch(keys: list[str]) -> None:
    fetcher = FakeFetcher()
    with pytest.raises(UnknownLeagueError):
        await FlashscoreLiveStateAdapter(fetcher).fetch_live_state(0, keys)
    assert fetcher.requests == []


async def test_an_empty_list_of_league_keys_fails_before_any_fetch() -> None:
    fetcher = FakeFetcher()
    with pytest.raises(ValueError, match="at least one league key"):
        await FlashscoreLiveStateAdapter(fetcher).fetch_live_state(0, [])
    assert fetcher.requests == []


# ---- errors pass through -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "error",
    [
        SourceBlockedError(Source.FLASHSCORE, "MADE UP block", status=403),
        SourceTimeoutError(Source.FLASHSCORE, "MADE UP timeout"),
    ],
)
async def test_a_fetch_error_passes_through_unchanged(error: SourceError) -> None:
    fetcher = FakeFetcher(error=error)
    with pytest.raises(SourceError) as caught:
        await FlashscoreLiveStateAdapter(fetcher).fetch_live_state()
    assert caught.value is error
    assert len(fetcher.requests) == 1


@pytest.mark.parametrize("body", [b"{}", b"<html></html>", MADE_UP_FEED[:-3], b"\xff\xfe"])
async def test_a_parse_error_passes_through_as_the_typed_changed_format_error(
    body: bytes,
) -> None:
    fetcher = FakeFetcher(body=body)
    with pytest.raises(SourceFormatError):
        await FlashscoreLiveStateAdapter(fetcher).fetch_live_state()
    assert len(fetcher.requests) == 1


# ---- the content type is ONE configuration value ------------------------------------------------


async def test_the_content_type_comes_from_the_configuration_value() -> None:
    assert FLASHSCORE_DAY_FEED_CONFIG.accepted_content_types == DAY_FEED_ACCEPTED_CONTENT_TYPES
    other = replace(FLASHSCORE_DAY_FEED_CONFIG, accepted_content_types=("application/x-made-up",))
    ok = await FlashscoreLiveStateAdapter(
        FakeFetcher(content_type="application/x-made-up; charset=utf-8"), other
    ).fetch_live_state()
    assert len(ok.records) == 1
    with pytest.raises(SourceFormatError, match="content type"):
        await FlashscoreLiveStateAdapter(FakeFetcher(), other).fetch_live_state()
    with pytest.raises(SourceFormatError, match="content type"):
        await FlashscoreLiveStateAdapter(
            FakeFetcher(content_type="application/x-made-up")
        ).fetch_live_state()


@pytest.mark.parametrize("kinds", [(), ("",), ("Text/Plain",), ("text",), ("text/plain; x=1",)])
def test_a_configuration_with_a_bad_content_type_list_is_refused(kinds: tuple[str, ...]) -> None:
    with pytest.raises(ValueError, match="accepted_content_types"):
        replace(FLASHSCORE_DAY_FEED_CONFIG, accepted_content_types=kinds)


# ---- end to end with ReplayFetcher on the REAL samples -------------------------------------------
# The LIVE tab sample (offset 0) serves the request for today; the FINISHED tab sample (offset
# -1) serves the request for yesterday. The route is the exact URL the configuration builds.


def _replay() -> ReplayFetcher:
    return ReplayFetcher(
        SAMPLES.parent,
        Source.FLASHSCORE,
        routes={
            build_live_tab_day_feed_url(): ReplaySelection(file_name=LIVE_SAMPLE),
            build_finished_tab_day_feed_url(): ReplaySelection(file_name=FINISHED_SAMPLE),
        },
    )


def _direct(name: str) -> Any:
    parsed = parse_sample_name(name)
    assert parsed is not None
    raw = RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/",
        status=200,
        headers={"content-type": "text/plain"},
        body=(SAMPLES / name).read_bytes(),
        fetched_at=parsed.taken_at,
        elapsed_ms=0,
    )
    return parse_live_states(raw)


@needs_samples
@pytest.mark.parametrize(
    ("offset", "name"), [(0, LIVE_SAMPLE), (FINISHED_TAB_DAY_OFFSET, FINISHED_SAMPLE)]
)
async def test_the_adapter_gives_the_same_result_as_parse_live_states_on_the_sample(
    offset: int, name: str
) -> None:
    before = _hashes()
    replay = _replay()
    result = await FlashscoreLiveStateAdapter(replay).fetch_live_state(offset)
    assert result == _direct(name)
    assert len(result.records) == 9
    assert replay.served_files == (name,)
    assert len(replay.requests) == 1
    assert {n.lower() for n in replay.requests[0].headers}.isdisjoint(FORBIDDEN_HEADERS)
    assert _hashes() == before


@needs_samples
async def test_live_tab_feed_has_the_three_live_games_and_the_not_started_one() -> None:
    result = await FlashscoreLiveStateAdapter(_replay()).fetch_live_state()
    by_id = {record.match_id: record for record in result.records}
    for live_id in ("Op5wFtYI", "lOdPxpQP", "jHSjtJWH"):  # Arsenal, Brighton, Sunderland
        assert by_id[live_id].status is MatchStatus.LIVE
    coventry = by_id["pfreXNmm"]  # Coventry v Aston Villa
    assert coventry.status is MatchStatus.NOT_STARTED
    assert (coventry.home_score, coventry.away_score) == (None, None)
    assert all(record.minute is None for record in result.records)


@needs_samples
async def test_finished_tab_feed_has_our_nine_matches_finished() -> None:
    # The hinted 2026-12-12 finals (Liverpool v Leeds, Fulham v Brentford, Ipswich v Newcastle)
    # are in neither real feed (A10 study), so they cannot be asserted here.
    result = await FlashscoreLiveStateAdapter(_replay()).fetch_live_state(-1)
    assert {record.status for record in result.records} == {MatchStatus.FINISHED}
    coventry = next(r for r in result.records if r.match_id == "pfreXNmm")
    assert (coventry.home_score, coventry.away_score) == (0, 6)


@needs_samples
@pytest.mark.parametrize(("key", "count"), [(PREMIER_LEAGUE_KEY, 5), (LA_LIGA_KEY, 4)])
async def test_one_league_returns_only_that_leagues_records(key: str, count: int) -> None:
    both = await FlashscoreLiveStateAdapter(_replay()).fetch_live_state()
    one = await FlashscoreLiveStateAdapter(_replay()).fetch_live_state(0, [key])
    assert len(one.records) == count
    assert set(one.records) < set(both.records)
    assert one == parse_live_states(_raw_of(LIVE_SAMPLE), [key])


def _raw_of(name: str) -> RawResponse:
    parsed = parse_sample_name(name)
    assert parsed is not None
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/",
        status=200,
        headers={"content-type": "text/plain"},
        body=(SAMPLES / name).read_bytes(),
        fetched_at=parsed.taken_at,
        elapsed_ms=0,
    )


def test_the_adapter_satisfies_the_live_state_protocol_and_the_configuration_is_used() -> None:
    adapter = FlashscoreLiveStateAdapter(ForbiddenFetcher())
    assert isinstance(adapter, LiveStateProvider)
    assert adapter.source is Source.FLASHSCORE
    assert FLASHSCORE_FIXTURES_CONFIG.league(PREMIER_LEAGUE_KEY).league_key == PREMIER_LEAGUE_KEY
