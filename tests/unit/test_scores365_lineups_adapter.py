"""365Scores lineups adapter (A17d step 2). Offline.

Fetchers are MADE UP. The real samples are only read; tests that need one skip when it is absent.
Game ids of real games are read from `_notes.md`. The lineups sit in the game data (A17), so the
request is the one of the game data samples, not of `lineups_live_*` (lineup insights).
"""

import inspect
from collections import Counter

import pytest

from fanfeed.domain.enums import LineupRole, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.capabilities import LineupsProvider
from fanfeed.sources.records import SourceMatchRef
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.scores365.lineups_adapter import Scores365LineupsAdapter
from fanfeed.sources.scores365.lineups_parser import parse_scores365_lineups
from fanfeed.sources.scores365.request_config import (
    SCORES365_REQUEST_CONFIG,
    InvalidGameIdError,
    build_game_url,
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

FINISHED = "match_detail_finished_20261211-103835.json"
LIVE = "match_detail_live_20261129-164915.json"
# MADE UP, for tests that do not depend on a real game.
MADE_UP_ID = "1234567"
# The A17b summary: 11 starters per team; bench 12 each (finished) and 9 each (live).
STARTERS_PER_TEAM = 11
BENCH_PER_TEAM = {FINISHED: 12, LIVE: 9}


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    guard_sockets(monkeypatch)


def _ref(game_id: str = MADE_UP_ID, source: Source = Source.SCORES365) -> SourceMatchRef:
    return SourceMatchRef(source=source, match_id=game_id)


def test_the_adapter_is_a_365scores_lineups_provider() -> None:
    adapter = Scores365LineupsAdapter(NetworkForbiddenFetcher())
    assert adapter.source is Source.SCORES365
    assert isinstance(adapter, LineupsProvider)
    # The protocol signature exactly: the payload holds the team names, so none are taken.
    assert list(inspect.signature(adapter.fetch_lineups).parameters) == ["match"]


@pytest.mark.parametrize("sample", [FINISHED, LIVE])
async def test_the_request_is_the_configured_game_data(sample: str) -> None:
    game_id = notes_parameter(sample, "gameId")
    fetcher = FakeFetcher(real_bytes(sample))
    await Scores365LineupsAdapter(fetcher).fetch_lineups(_ref(game_id))
    assert len(fetcher.requests) == 1
    request = fetcher.requests[0]
    assert request.source is Source.SCORES365
    # No parameter is dropped, and there is no `lastUpdateId` in either.
    assert request.url == build_game_url(game_id) == notes_url(sample)
    assert request.expect == "json"
    assert dict(request.headers) == SCORES365_REQUEST_CONFIG.request_headers()
    assert request.headers.items() <= notes_headers(sample).items()
    assert not set(request.headers) & FORBIDDEN_HEADERS
    assert fetcher.closed == 0


async def test_each_call_fetches_once_and_keeps_nothing() -> None:
    fetcher = FakeFetcher(real_bytes(FINISHED))
    adapter = Scores365LineupsAdapter(fetcher)
    game_id = notes_parameter(FINISHED, "gameId")
    first = await adapter.fetch_lineups(_ref(game_id))
    second = await adapter.fetch_lineups(_ref(game_id))
    assert first == second
    assert len(fetcher.requests) == 2


async def test_fetch_errors_pass_through_as_the_same_object() -> None:
    for error in fetch_errors():
        fetcher = FakeFetcher(error=error)
        with pytest.raises(type(error)) as caught:
            await Scores365LineupsAdapter(fetcher).fetch_lineups(_ref())
        assert caught.value is error
        assert len(fetcher.requests) == 1


async def test_a_parse_error_is_typed_and_holds_no_body_text() -> None:
    fetcher = FakeFetcher(f'{{"made_up": "{SECRET}"}}'.encode())
    with pytest.raises(SourceFormatError) as caught:
        await Scores365LineupsAdapter(fetcher).fetch_lineups(_ref())
    assert SECRET not in str(caught.value)
    assert len(fetcher.requests) == 1


# MADE UP: malformed ids that a `SourceMatchRef` can still hold.
@pytest.mark.parametrize("game_id", ["abc", "12 34", "123&x=1", "-1", "1.0", "१२३"])
async def test_a_malformed_game_id_fails_before_any_fetch(game_id: str) -> None:
    fetcher = NetworkForbiddenFetcher()
    with pytest.raises(InvalidGameIdError):
        await Scores365LineupsAdapter(fetcher).fetch_lineups(_ref(game_id))
    assert fetcher.calls == 0


# MADE UP blank ids.
@pytest.mark.parametrize("game_id", ["", "  ", "\t"])
async def test_a_blank_game_id_cannot_make_a_reference(game_id: str) -> None:
    fetcher = NetworkForbiddenFetcher()
    with pytest.raises(ValueError, match="at least 1 character"):
        await Scores365LineupsAdapter(fetcher).fetch_lineups(_ref(game_id))
    assert fetcher.calls == 0


async def test_a_reference_of_another_source_fails_before_any_fetch() -> None:
    fetcher = NetworkForbiddenFetcher()
    with pytest.raises(ValueError, match="adapter"):
        await Scores365LineupsAdapter(fetcher).fetch_lineups(_ref(source=Source.FLASHSCORE))
    assert fetcher.calls == 0


@pytest.mark.parametrize("sample", [FINISHED, LIVE])
async def test_end_to_end_equals_the_parser_on_the_same_sample(sample: str) -> None:
    real_bytes(sample)
    replay = ReplayFetcher(SAMPLES.parent, Source.SCORES365, ReplaySelection(file_name=sample))
    before = sample_hashes()
    game_id = notes_parameter(sample, "gameId")
    result = await Scores365LineupsAdapter(replay).fetch_lineups(_ref(game_id))
    assert result == parse_scores365_lineups(sample_response(sample))
    assert replay.served_files == (sample,)
    assert {record.match_id for record in result.records} == {game_id}
    counts = Counter((record.team_name, record.role) for record in result.records)
    teams = {record.team_name for record in result.records}
    assert len(teams) == 2
    for team in teams:
        assert counts[(team, LineupRole.STARTER)] == STARTERS_PER_TEAM
        assert counts[(team, LineupRole.BENCH)] == BENCH_PER_TEAM[sample]
    assert sample_hashes() == before
