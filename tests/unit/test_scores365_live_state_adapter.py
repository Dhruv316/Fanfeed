"""365Scores live state adapter (A17d step 1). Offline.

Fetchers are MADE UP. The real samples are only read; tests that need one skip when it is absent.
Game ids of real games are read from `_notes.md`.
"""

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.capabilities import LiveStateProvider
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.scores365.live_state_adapter import Scores365LiveStateAdapter
from fanfeed.sources.scores365.live_state_parser import parse_scores365_live_state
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


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    guard_sockets(monkeypatch)


def test_the_adapter_is_a_365scores_live_state_provider() -> None:
    adapter = Scores365LiveStateAdapter(NetworkForbiddenFetcher())
    assert adapter.source is Source.SCORES365
    assert isinstance(adapter, LiveStateProvider)


@pytest.mark.parametrize("sample", [FINISHED, LIVE])
async def test_the_request_is_the_configured_game_data(sample: str) -> None:
    game_id = notes_parameter(sample, "gameId")
    fetcher = FakeFetcher(real_bytes(sample))
    await Scores365LiveStateAdapter(fetcher).fetch_live_state(game_id)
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


async def test_fetch_errors_pass_through_as_the_same_object() -> None:
    for error in fetch_errors():
        fetcher = FakeFetcher(error=error)
        with pytest.raises(type(error)) as caught:
            await Scores365LiveStateAdapter(fetcher).fetch_live_state(MADE_UP_ID)
        assert caught.value is error
        assert len(fetcher.requests) == 1


async def test_a_parse_error_is_typed_and_holds_no_body_text() -> None:
    fetcher = FakeFetcher(f'{{"made_up": "{SECRET}"}}'.encode())
    with pytest.raises(SourceFormatError) as caught:
        await Scores365LiveStateAdapter(fetcher).fetch_live_state(MADE_UP_ID)
    assert SECRET not in str(caught.value)
    assert len(fetcher.requests) == 1


@pytest.mark.parametrize(
    "game_id",
    # MADE UP: blank, not text, malformed.
    [None, "", "  ", 4.5, False, ["1"], "abc", "12 34", "123&x=1", -1],
)
async def test_a_bad_game_id_fails_before_any_fetch(game_id: str | None) -> None:
    fetcher = NetworkForbiddenFetcher()
    with pytest.raises(InvalidGameIdError):
        await Scores365LiveStateAdapter(fetcher).fetch_live_state(game_id)
    assert fetcher.calls == 0


@pytest.mark.parametrize("sample", [FINISHED, LIVE])
async def test_end_to_end_equals_the_parser_on_the_same_sample(sample: str) -> None:
    real_bytes(sample)
    replay = ReplayFetcher(SAMPLES.parent, Source.SCORES365, ReplaySelection(file_name=sample))
    before = sample_hashes()
    game_id = notes_parameter(sample, "gameId")
    result = await Scores365LiveStateAdapter(replay).fetch_live_state(game_id)
    assert result == parse_scores365_live_state(sample_response(sample))
    assert replay.served_files == (sample,)
    assert [record.match_id for record in result.records] == [game_id]
    assert sample_hashes() == before


async def test_the_finished_game_has_the_final_score_of_the_sample() -> None:
    # 5-6 is in the sample; it agrees with the external hint (a hint only).
    fetcher = FakeFetcher(real_bytes(FINISHED))
    game_id = notes_parameter(FINISHED, "gameId")
    (record,) = (await Scores365LiveStateAdapter(fetcher).fetch_live_state(game_id)).records
    assert record.status is MatchStatus.FINISHED
    assert (record.home_score, record.away_score) == (5, 6)
