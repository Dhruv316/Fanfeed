"""The 365Scores raw game detail reader (A17 step 4, part 1): `read_game_detail`, offline.

The real samples are the two game data answers in tests/fixtures/scores365 (see docs/BUILD_LOG.md,
"What the 365Scores samples show"): the FINISHED game 4750769 (Atletico Madrid v Real Betis) and
the LIVE game 4741992 (Arsenal v Manchester City). The expected values below were read from the
sample files themselves (not from the reader's output), and the comment of each says where.
Counts are made by an independent simple method on the raw text. Hand-made inputs are MADE UP,
are built inside the tests and are never saved as files.
"""

import hashlib
import re
import socket
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.scores365.answer_format import AnswerHeader
from fanfeed.sources.scores365.game_detail_reader import (
    RawGameDetail,
    RawGameEvent,
    read_game_detail,
)
from fanfeed.sources.scores365.request_config import build_day_url
from tests.unit.conftest import SCORES365_SAMPLES

FIXTURES = SCORES365_SAMPLES.parent
FETCHED_AT = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
SECRET = "SECRET-BODY-TOKEN-4711"

FINISHED = "match_detail_finished_20261211-103835.json"  # game 4750769, 22 events
LIVE = "match_detail_live_20261129-164915.json"  # game 4741992, 4 events
SAMPLES = {FINISHED: 22, LIVE: 4}
REAL = [pytest.param(name, id=name) for name in SAMPLES]


def _skip_without(name: str) -> Path:
    path = SCORES365_SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/scores365")
    return path


def _response(body: bytes) -> RawResponse:
    return RawResponse(
        source=Source.SCORES365,
        url="https://made-up.invalid/web/game/",
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _read(name: str) -> RawGameDetail:
    return read_game_detail(_response(_skip_without(name).read_bytes()))


# ---------------------------------------------------------------------------------------------
# Event counts by an independent method: the raw text, not the reader.
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", REAL)
def test_the_event_count_equals_the_number_of_event_type_markers_in_the_raw_text(
    name: str,
) -> None:
    text = _skip_without(name).read_text(encoding="utf-8")
    # Every event holds exactly one `"eventType":` key; nothing else in the file has that key
    # (step 1 counted 22 and 4 the same way).
    by_text = len(re.findall(r'"eventType":', text))
    result = _read(name)
    assert len(result.events) == by_text == SAMPLES[name]
    assert result.skipped_markers == 0


@pytest.mark.parametrize("name", REAL)
def test_events_come_out_in_source_order_with_positions_from_zero(name: str) -> None:
    result = _read(name)
    assert [event.position for event in result.events] == list(range(SAMPLES[name]))
    # `order` is 1 to n in the sample, so source order is the sample's own order.
    assert [event.order for event in result.events] == list(range(1, SAMPLES[name] + 1))


# ---------------------------------------------------------------------------------------------
# The game entry, read by hand from the samples.
# ---------------------------------------------------------------------------------------------


def test_the_finished_game_entry() -> None:
    result = _read(FINISHED)
    game = result.game
    # Read by hand in match_detail_finished_20261211-103835.json, object `game`.
    assert game.game_id == 4750769  # game.id
    assert game.competition_id == 11  # game.competitionId
    assert game.competition_display_name == "Spain, LaLiga"  # game.competitionDisplayName
    assert (game.season_num, game.stage_num) == (99, 1)  # game.seasonNum, game.stageNum
    assert (game.round_num, game.round_name) == (15, "Round")  # game.roundNum, game.roundName
    assert game.start_time == "2026-12-07T01:30:00+05:30"  # game.startTime
    assert game.status_id == 3  # game.statusId
    assert game.status_group == 4  # game.statusGroup
    assert game.status_text == "Ended"  # game.statusText
    assert game.short_status_text == "Ended"  # game.shortStatusText
    assert game.game_time_and_status_display_type == 1  # game.gameTimeAndStatusDisplayType
    assert game.just_ended is False  # game.justEnded
    assert game.game_time == 90.0  # game.gameTime
    assert isinstance(game.game_time, float)
    assert game.game_time_display == ""  # game.gameTimeDisplay
    assert game.is_home_away_inverted is False  # game.isHomeAwayInverted
    # game.preciseGameTime
    assert game.precise_game_time is not None
    assert game.precise_game_time.minutes == 90
    assert game.precise_game_time.seconds == 0
    assert game.precise_game_time.auto_progress is False
    assert game.precise_game_time.clock_direction == 1
    # game.homeCompetitor and game.awayCompetitor
    assert game.home is not None
    assert (game.home.id, game.home.name) == (134, "Atletico Madrid")
    assert game.home.short_name == "Atl. Madrid"
    assert game.home.long_name == "Club Atlético de Madrid"
    assert game.home.score == 5.0
    assert isinstance(game.home.score, float)
    assert game.home.is_winner is False
    assert game.away is not None
    assert (game.away.id, game.away.name) == (146, "Real Betis")
    assert game.away.short_name == "Betis"
    assert game.away.long_name == "Real Betis Balompié"
    assert game.away.score == 6.0
    assert game.away.is_winner is True
    # Not in the game data competitors, so not invented.
    assert game.home.symbolic_name is None
    assert game.home.penalty_score is None
    assert game.home.red_cards is None
    # Top-level values: first three keys of the file.
    assert result.header == AnswerHeader(last_update_id=5855999689, requested_update_id=-1, ttl=300)


def test_the_live_game_entry() -> None:
    result = _read(LIVE)
    game = result.game
    # Read by hand in match_detail_live_20261129-164915.json, object `game`.
    assert game.game_id == 4741992
    assert game.competition_id == 7
    assert game.competition_display_name == "England, Premier League"
    assert (game.season_num, game.stage_num) == (132, 1)
    assert (game.round_num, game.round_name) == (12, "Round")
    assert game.start_time == "2026-11-29T22:00:00+05:30"
    assert game.status_id == 6
    assert game.status_group == 3
    assert game.status_text == "1st Half"
    assert game.short_status_text == "1st Half"
    assert game.game_time_and_status_display_type == 2
    assert game.just_ended is False
    assert game.game_time == 19.0
    assert game.game_time_display == "19'"
    assert game.precise_game_time is not None
    assert game.precise_game_time.minutes == 18
    assert game.precise_game_time.seconds == 46
    assert game.precise_game_time.auto_progress is True
    assert game.home is not None
    assert (game.home.id, game.home.name, game.home.score) == (104, "Arsenal", 0.0)
    assert game.home.short_name is None  # Arsenal has no `shortName` in this sample
    assert game.home.long_name == "Arsenal FC"
    assert game.away is not None
    assert (game.away.id, game.away.name, game.away.score) == (110, "Manchester City", 0.0)
    assert game.away.short_name == "Man City"
    assert result.header == AnswerHeader(last_update_id=5844034240, requested_update_id=-1, ttl=5)


# ---------------------------------------------------------------------------------------------
# Events checked by hand and in full.
# ---------------------------------------------------------------------------------------------


def _event(
    result: RawGameDetail, position: int
) -> RawGameEvent:  # small helper for readable asserts
    return result.events[position]


def test_the_first_event_of_the_finished_game_is_a_goal_with_an_assist() -> None:
    event = _event(_read(FINISHED), 0)
    # Read by hand: game.events[0] of the finished sample, and game.members for the names.
    assert event == RawGameEvent(
        position=0,
        order=1,
        num=1,
        event_type_id=1,
        event_type_name="Goal",
        event_sub_type_id=1,
        event_sub_type_name="Field Goal",
        competitor_id=134,
        status_id=6,
        stage_id=7,
        game_time=6.0,
        added_time=0,
        game_time_display="6'",
        game_time_and_status_display_type=2,
        player_id=64497047,  # members: Marc Pubill
        player_name="Marc Pubill",
        extra_player_ids=(5533521,),  # members: Lee Kang-in
        extra_player_names=("Lee Kang-in",),
        is_major=True,
        not_in_play=None,
    )


def test_a_substitution_of_the_finished_game() -> None:
    event = _event(_read(FINISHED), 6)
    # Read by hand: game.events[6] (order 7), a substitution at 56'. `playerId` 79718 is Koke
    # and `extraPlayers` [63125761] is Pablo Barrios in game.members.
    assert event == RawGameEvent(
        position=6,
        order=7,
        num=7,
        event_type_id=1000,
        event_type_name="Substitution",
        event_sub_type_id=-1,
        event_sub_type_name=None,  # a substitution has no `subTypeName` key
        competitor_id=134,
        status_id=8,
        stage_id=9,
        game_time=56.0,
        added_time=0,
        game_time_display="56'",
        game_time_and_status_display_type=2,
        player_id=79718,
        player_name="Koke",
        extra_player_ids=(63125761,),
        extra_player_names=("Pablo Barrios",),
        is_major=False,
        not_in_play=None,
    )


def test_a_yellow_card_of_the_finished_game_has_no_extra_players_key() -> None:
    event = _event(_read(FINISHED), 16)
    # Read by hand: game.events[16] (order 17), a yellow card at 78' for Real Betis (146),
    # `playerId` 158746 is Marc Bartra in game.members. The event has no `extraPlayers` key.
    assert event == RawGameEvent(
        position=16,
        order=17,
        num=1,
        event_type_id=2,
        event_type_name="Yellow Card",
        event_sub_type_id=-1,
        event_sub_type_name=None,
        competitor_id=146,
        status_id=8,
        stage_id=9,
        game_time=78.0,
        added_time=0,
        game_time_display="78'",
        game_time_and_status_display_type=2,
        player_id=158746,
        player_name="Marc Bartra",
        extra_player_ids=None,
        extra_player_names=None,
        is_major=False,
        not_in_play=None,
    )


def test_the_penalty_goal_has_no_assist() -> None:
    event = _event(_read(FINISHED), 17)
    # Read by hand: game.events[17] (order 18), a goal with subTypeId 3 "Penalty" at 81' for
    # Atletico Madrid (134), `playerId` 527341 is Alex Grimaldo. No `extraPlayers` key.
    assert event == RawGameEvent(
        position=17,
        order=18,
        num=9,
        event_type_id=1,
        event_type_name="Goal",
        event_sub_type_id=3,
        event_sub_type_name="Penalty",
        competitor_id=134,
        status_id=8,
        stage_id=9,
        game_time=81.0,
        added_time=0,
        game_time_display="81'",
        game_time_and_status_display_type=2,
        player_id=527341,
        player_name="Alex Grimaldo",
        extra_player_ids=None,
        extra_player_names=None,
        is_major=True,
        not_in_play=None,
    )


def test_a_card_with_added_time() -> None:
    event = _event(_read(FINISHED), 20)
    # Read by hand: game.events[20] (order 21), a yellow card for Real Betis (146) with
    # `gameTime` 90.0, `addedTime` 5 and `gameTimeDisplay` "90'"; `playerId` 584859 is Dani
    # Ceballos in game.members.
    assert event == RawGameEvent(
        position=20,
        order=21,
        num=2,
        event_type_id=2,
        event_type_name="Yellow Card",
        event_sub_type_id=-1,
        event_sub_type_name=None,
        competitor_id=146,
        status_id=8,
        stage_id=9,
        game_time=90.0,
        added_time=5,
        game_time_display="90'",
        game_time_and_status_display_type=2,
        player_id=584859,
        player_name="Dani Ceballos",
        extra_player_ids=None,
        extra_player_names=None,
        is_major=False,
        not_in_play=None,
    )


def test_the_last_event_of_the_finished_game_is_a_goal_in_added_time() -> None:
    result = _read(FINISHED)
    event = _event(result, len(result.events) - 1)
    # Read by hand: game.events[21] (order 22), the last event: a goal for Real Betis (146) at
    # `gameTime` 90.0 with `addedTime` 9 and `gameTimeDisplay` "90'". `playerId` 62694855 is Abde
    # Ezzalzouli and `extraPlayers` [6438371] is Antony in game.members.
    assert event == RawGameEvent(
        position=21,
        order=22,
        num=11,
        event_type_id=1,
        event_type_name="Goal",
        event_sub_type_id=1,
        event_sub_type_name="Field Goal",
        competitor_id=146,
        status_id=8,
        stage_id=9,
        game_time=90.0,
        added_time=9,
        game_time_display="90'",
        game_time_and_status_display_type=2,
        player_id=62694855,
        player_name="Abde Ezzalzouli",
        extra_player_ids=(6438371,),
        extra_player_names=("Antony",),
        is_major=True,
        not_in_play=None,
    )


def test_the_disallowed_goal_of_the_live_game_has_no_player() -> None:
    event = _event(_read(LIVE), 0)
    # Read by hand: game.events[0] of the live sample: eventType 11 "Goal Disallowed", subType
    # 25 "Var", Arsenal (104), 10', no `playerId` and no `extraPlayers`.
    assert event == RawGameEvent(
        position=0,
        order=1,
        num=1,
        event_type_id=11,
        event_type_name="Goal Disallowed",
        event_sub_type_id=25,
        event_sub_type_name="Var",
        competitor_id=104,
        status_id=6,
        stage_id=7,
        game_time=10.0,
        added_time=0,
        game_time_display="10'",
        game_time_and_status_display_type=2,
        player_id=None,
        player_name=None,
        extra_player_ids=None,
        extra_player_names=None,
        is_major=False,
        not_in_play=None,
    )


def test_the_coach_card_of_the_live_game_keeps_not_in_play() -> None:
    event = _event(_read(LIVE), 3)
    # Read by hand: game.events[3] of the live sample (order 4): a yellow card at 14' for Arsenal
    # with `playerId` 82034 (Mikel Arteta, the coach, in game.members) and `"notInPlay":true`.
    assert event.order == 4
    assert event.event_type_id == 2
    assert event.player_id == 82034
    assert event.player_name == "Mikel Arteta"
    assert event.not_in_play is True
    assert event.game_time == 14.0
    assert event.game_time_display == "14'"


# ---------------------------------------------------------------------------------------------
# Goal cross-check on the finished game: raw text count v. the final score.
# ---------------------------------------------------------------------------------------------


def test_goal_events_per_team_equal_the_final_score() -> None:
    text = _skip_without(FINISHED).read_text(encoding="utf-8")
    # Independent count on the raw text: a goal event holds `"eventType":{"id":1,`.
    # Split the events array at each `{"competitorId":` and look at its own text only.
    start = text.index('"events":[')
    end = text.index('"isHomeAwayInverted"', start)
    chunks = text[start:end].split('{"competitorId":')[1:]
    goals = {134: 0, 146: 0}
    for chunk in chunks:
        team = int(re.match(r"\d+", chunk).group())  # type: ignore[union-attr]
        if re.search(r'"eventType":\{"id":1,', chunk):
            goals[team] += 1
    assert goals == {134: 5, 146: 6}
    # The same sample's final score (game.homeCompetitor.score 5.0, game.awayCompetitor.score
    # 6.0) and the external hint (Atletico Madrid 5, Real Betis 6).
    result = _read(FINISHED)
    assert result.game.home is not None
    assert result.game.away is not None
    assert result.game.home.score == goals[134] == 5
    assert result.game.away.score == goals[146] == 6
    # The reader's own goals agree with the text count.
    from_reader = {134: 0, 146: 0}
    for event in result.events:
        if event.event_type_id == 1 and event.competitor_id in from_reader:
            from_reader[event.competitor_id] += 1
    assert from_reader == goals


# ---------------------------------------------------------------------------------------------
# A small MADE-UP input in the same layout, with a non-event marker.
# ---------------------------------------------------------------------------------------------

# MADE UP: not a real match, never saved as a file. The values are odd on purpose (spaces,
# upper case, a decimal) to show that nothing is trimmed, converted or case-changed.
MADE_UP = (
    '{"lastUpdateId":11,"requestedUpdateId":-1,"ttl":7,"game":{"id":900001,"competitionId":99,'
    '"competitionDisplayName":" Made Up, LEAGUE ","startTime":"2030-01-02T03:04:05+05:30",'
    '"statusId":6,"statusGroup":3,"statusText":" 1st HALF ","gameTime":12.5,'
    '"gameTimeDisplay":"12\'","homeCompetitor":{"id":1,"name":" Home FC ","score":2.0},'
    '"awayCompetitor":{"id":2,"name":"AWAY united","score":-1.0},'
    '"events":[{"competitorId":1,"order":1,"gameTime":7.0,"addedTime":0,"playerId":10,'
    '"extraPlayers":[11,12],"eventType":{"id":1,"name":"Goal","subTypeId":1}},'
    '"not an event",'
    '{"competitorId":2,"order":2,"gameTime":45,"addedTime":3,"playerId":11,'
    '"eventType":{"id":2,"name":" yellow card ","subTypeId":-1}},'
    '{"order":3,"note":"has no eventType"},'
    '{"competitorId":1,"order":4,"gameTime":46.0,"playerId":99,"extraPlayers":[10],'
    '"eventType":{"id":1000,"name":"Substitution"}}],'
    '"members":[{"id":10,"name":" Player  One "},{"id":11,"name":"PLAYER two"},'
    '{"name":"No Id Member"},{"id":10,"name":"Duplicate Id"}]}}'
)


def test_a_made_up_input_keeps_values_exactly_and_counts_the_markers() -> None:
    result = read_game_detail(_response(MADE_UP.encode("utf-8")))
    assert result.skipped_markers == 2  # the text item and the object without `eventType`
    assert [event.position for event in result.events] == [0, 1, 2]
    assert [event.order for event in result.events] == [1, 2, 4]
    game = result.game
    assert game.game_id == 900001
    assert game.competition_display_name == " Made Up, LEAGUE "
    assert game.status_text == " 1st HALF "
    assert game.start_time == "2030-01-02T03:04:05+05:30"
    assert game.game_time == 12.5
    assert game.home is not None
    assert game.home.name == " Home FC "
    assert game.home.score == 2.0
    assert game.away is not None
    assert game.away.name == "AWAY united"
    assert game.away.score == -1.0
    assert result.header == AnswerHeader(last_update_id=11, requested_update_id=-1, ttl=7)
    goal, card, sub = result.events
    assert goal.event_type_id == 1
    assert goal.extra_player_ids == (11, 12)
    # First member with an id wins; id 12 has no member; the member without id is never matched.
    assert goal.player_name == " Player  One "
    assert goal.extra_player_names == ("PLAYER two", None)
    # A whole number stays a whole number, a float stays a float.
    assert card.game_time == 45
    assert isinstance(card.game_time, int)
    assert card.added_time == 3
    assert card.event_type_name == " yellow card "
    assert card.extra_player_ids is None
    assert sub.player_id == 99
    assert sub.player_name is None  # no member with id 99
    assert sub.extra_player_names == (" Player  One ",)
    assert sub.competitor_id == 1


def test_a_made_up_game_with_an_empty_events_list_gives_no_events() -> None:
    body = b'{"game":{"id":5,"events":[]}}'
    result = read_game_detail(_response(body))
    assert result.events == ()
    assert result.skipped_markers == 0
    assert result.header == AnswerHeader(None, None, None)
    assert result.game.home is None


# ---------------------------------------------------------------------------------------------
# Structure that is not recognised: SourceFormatError, never holding the body.
# ---------------------------------------------------------------------------------------------

UNRECOGNISED = [
    pytest.param(f"<html>{SECRET}</html>".encode(), id="html"),
    pytest.param(b"", id="empty"),
    pytest.param(f'["{SECRET}"]'.encode(), id="top-level-list"),
    pytest.param(f'"{SECRET}"'.encode(), id="top-level-text"),
    pytest.param(f'{{"lastUpdateId":1,"note":"{SECRET}"}}'.encode(), id="no-game-key"),
    pytest.param(f'{{"game":["{SECRET}"]}}'.encode(), id="game-is-a-list"),
    pytest.param(f'{{"game":{{"events":[],"x":"{SECRET}"}}}}'.encode(), id="game-without-id"),
    pytest.param(f'{{"game":{{"id":"{SECRET}","events":[]}}}}'.encode(), id="game-id-is-text"),
    pytest.param(f'{{"game":{{"id":1,"note":"{SECRET}"}}}}'.encode(), id="no-events-key"),
    pytest.param(f'{{"game":{{"id":1,"events":"{SECRET}"}}}}'.encode(), id="events-is-text"),
    pytest.param(b'{"game":{"id":1,"events":[' + b"[" * 100000 + b"]", id="nested-too-deeply"),
    pytest.param(
        b'{"game":{"id":1,"events":[]},"x":"' + SECRET.encode() + b'\xff"}', id="not-utf-8"
    ),
]


@pytest.mark.parametrize("body", UNRECOGNISED)
def test_an_unrecognised_answer_raises_the_changed_format_error_without_the_body(
    body: bytes,
) -> None:
    with pytest.raises(SourceFormatError) as caught:
        read_game_detail(_response(body))
    assert SECRET not in str(caught.value)
    assert SECRET not in repr(caught.value)
    assert caught.value.source == Source.SCORES365
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


# ---------------------------------------------------------------------------------------------
# No network, immutability, determinism, samples unchanged.
# ---------------------------------------------------------------------------------------------


class _FailingFetcher:
    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        raise AssertionError("the reader must never fetch anything")

    async def aclose(self) -> None:
        return None


def test_the_reader_never_touches_the_network() -> None:
    # The reader takes no fetcher, so a fetcher that fails if called is never called, and no
    # socket is opened or resolved while the reader runs.
    fetcher = _FailingFetcher()
    with (
        patch.object(socket, "socket", side_effect=AssertionError("network used")),
        patch.object(socket, "getaddrinfo", side_effect=AssertionError("network used")),
        patch.object(socket, "create_connection", side_effect=AssertionError("network used")),
    ):
        result = read_game_detail(_response(MADE_UP.encode("utf-8")))
    assert len(result.events) == 3
    assert fetcher.calls == 0


def test_the_results_are_immutable() -> None:
    result = read_game_detail(_response(MADE_UP.encode("utf-8")))
    assert isinstance(result.events, tuple)
    with pytest.raises(FrozenInstanceError):
        result.skipped_markers = 9  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.game.game_id = 9  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.events[0].order = 9  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.header.ttl = 9  # type: ignore[misc]


@pytest.mark.parametrize("name", REAL)
def test_reading_twice_gives_equal_results(name: str) -> None:
    response = _response(_skip_without(name).read_bytes())
    assert read_game_detail(response) == read_game_detail(response)


@pytest.mark.parametrize("name", REAL)
async def test_a_real_sample_through_the_replay_fetcher(name: str) -> None:
    _skip_without(name)
    fetcher = ReplayFetcher(FIXTURES, Source.SCORES365, ReplaySelection(file_name=name))
    response = await fetcher.fetch(
        FetchRequest(source=Source.SCORES365, url=build_day_url("2026-11-29"))
    )
    await fetcher.aclose()
    result = read_game_detail(response)
    assert len(result.events) == SAMPLES[name]
    assert result.skipped_markers == 0


def test_reading_the_real_samples_does_not_change_them() -> None:
    folder = SCORES365_SAMPLES
    if not (folder / FINISHED).is_file():
        pytest.skip("no real 365Scores samples in tests/fixtures/scores365")

    def digests() -> dict[str, str]:
        return {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.iterdir())
            if path.is_file()
        }

    before = digests()
    for name in SAMPLES:
        read_game_detail(_response((folder / name).read_bytes()))
    assert digests() == before
