"""365Scores fixtures adapter (A17d step 1). Offline.

Fetchers are MADE UP. The real samples are only read; tests that need one skip when it is absent.
"""

from dataclasses import replace
from datetime import date, datetime

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.capabilities import FixturesProvider
from fanfeed.sources.fetch_and_parse import parse_response
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.scores365.fixtures_adapter import Scores365FixturesAdapter
from fanfeed.sources.scores365.fixtures_parser import parse_scores365_fixtures
from fanfeed.sources.scores365.request_config import (
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    SCORES365_REQUEST_CONFIG,
    InvalidDayError,
    Scores365RequestConfig,
    UnknownLeagueError,
    build_day_url,
)
from tests.fakes.scores365_adapter import (
    FORBIDDEN_HEADERS,
    SAMPLES,
    SECRET,
    FakeFetcher,
    NetworkForbiddenFetcher,
    fetch_errors,
    guard_sockets,
    notes_headers,
    notes_parameter,
    notes_url,
    real_bytes,
    sample_hashes,
    sample_response,
)

LEAGUES = (PREMIER_LEAGUE_KEY, LA_LIGA_KEY)
# The day list the configured request matches exactly (langId=1).
DAY_SAMPLE = "fixtures_na_20261211-103835.json"
# A day list with games of BOTH leagues. It was captured with langId=9.
BOTH_LEAGUES_SAMPLE = "live_list_na_20261129-092659.json"


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    guard_sockets(monkeypatch)


def _notes_day(name: str) -> date:
    return datetime.strptime(notes_parameter(name, "startDate"), "%d/%m/%Y").date()


def _one_league(league_key: str) -> Scores365RequestConfig:
    config = SCORES365_REQUEST_CONFIG
    return replace(
        config,
        leagues=(config.league(league_key),),
        season_bound=(config.season_for(league_key),),
    )


def test_the_adapter_is_a_365scores_fixtures_provider() -> None:
    adapter = Scores365FixturesAdapter(NetworkForbiddenFetcher())
    assert adapter.source is Source.SCORES365
    assert isinstance(adapter, FixturesProvider)


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_the_request_is_the_configured_day_list(league_key: str) -> None:
    day = _notes_day(DAY_SAMPLE)
    fetcher = FakeFetcher(real_bytes(DAY_SAMPLE))
    await Scores365FixturesAdapter(fetcher).fetch_fixtures(league_key, day)
    assert len(fetcher.requests) == 1
    request = fetcher.requests[0]
    assert request.source is Source.SCORES365
    # No parameter is dropped: the URL is the one of _notes.md, character for character.
    assert request.url == build_day_url(day) == notes_url(DAY_SAMPLE)
    assert request.expect == "json"
    assert dict(request.headers) == SCORES365_REQUEST_CONFIG.request_headers()
    assert request.headers.items() <= notes_headers(DAY_SAMPLE).items()
    assert not set(request.headers) & FORBIDDEN_HEADERS
    assert fetcher.closed == 0


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_fetch_errors_pass_through_as_the_same_object(league_key: str) -> None:
    for error in fetch_errors():
        fetcher = FakeFetcher(error=error)
        with pytest.raises(type(error)) as caught:
            await Scores365FixturesAdapter(fetcher).fetch_fixtures(league_key, "2026-12-07")
        assert caught.value is error
        assert len(fetcher.requests) == 1


async def test_a_parse_error_is_typed_and_holds_no_body_text() -> None:
    fetcher = FakeFetcher(f'{{"made_up": "{SECRET}"}}'.encode())
    with pytest.raises(SourceFormatError) as caught:
        await Scores365FixturesAdapter(fetcher).fetch_fixtures(LA_LIGA_KEY, "2026-12-07")
    assert SECRET not in str(caught.value)
    assert len(fetcher.requests) == 1


@pytest.mark.parametrize("league_key", [None, "", "serie-a", "LA-LIGA"])
async def test_an_unknown_league_fails_before_any_fetch(league_key: str | None) -> None:
    fetcher = NetworkForbiddenFetcher()
    with pytest.raises(UnknownLeagueError):
        await Scores365FixturesAdapter(fetcher).fetch_fixtures(league_key, "2026-12-07")
    assert fetcher.calls == 0


@pytest.mark.parametrize("day", [None, "", "07/12/2026", "2026-02-30", 20261207])
async def test_a_bad_day_fails_before_any_fetch(day: str | None) -> None:
    fetcher = NetworkForbiddenFetcher()
    with pytest.raises(InvalidDayError):
        await Scores365FixturesAdapter(fetcher).fetch_fixtures(LA_LIGA_KEY, day)
    assert fetcher.calls == 0


@pytest.mark.parametrize("sample", [DAY_SAMPLE, BOTH_LEAGUES_SAMPLE])
@pytest.mark.parametrize("league_key", LEAGUES)
async def test_end_to_end_equals_the_parser_on_the_same_sample(
    sample: str, league_key: str
) -> None:
    real_bytes(sample)
    replay = ReplayFetcher(SAMPLES.parent, Source.SCORES365, ReplaySelection(file_name=sample))
    day = _notes_day(sample)
    before = sample_hashes()
    result = await Scores365FixturesAdapter(replay).fetch_fixtures(league_key, day)
    expected = parse_response(
        sample_response(sample),
        lambda raw: parse_scores365_fixtures(raw, _one_league(league_key)),
    )
    assert result == expected
    assert replay.served_files == (sample,)
    assert sample_hashes() == before


async def test_the_two_leagues_together_are_the_full_parse() -> None:
    full = parse_scores365_fixtures(sample_response(BOTH_LEAGUES_SAMPLE))
    by_league: list[str] = []
    for league_key in LEAGUES:
        fetcher = FakeFetcher(real_bytes(BOTH_LEAGUES_SAMPLE))
        result = await Scores365FixturesAdapter(fetcher).fetch_fixtures(league_key, "2026-11-29")
        assert result.records
        assert {record.league_name for record in result.records} == {league_key}
        by_league.extend(record.match_id for record in result.records)
    assert sorted(by_league) == sorted(record.match_id for record in full.records)
