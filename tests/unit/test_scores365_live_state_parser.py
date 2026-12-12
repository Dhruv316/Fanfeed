"""365Scores `parse_scores365_live_state` (A17a step 3). Offline.

REAL samples (tests/fixtures/scores365, read only): the game data of the LIVE game 4741992 and of
the FINISHED game 4750769, the one-game `games` lists of the statistics and suggestions answers,
and the two DAY lists. The day lists hold the only games of a configured league that are
finished or not started in a games list; they hold NO live or half-time game of a configured
league, so those are tested on COPIES of real game objects with the competition id changed to 7
(said in each test: MADE UP). The `/web/game/stats/` samples are used only for the status, score
and clock, never for a kickoff.

Everything marked MADE UP is invented test data built inside the tests, never saved as a file.

Hand-checked values were read from the raw sample text (file and place in the comments) and NOT
taken from the parser. The full real-sample sweep and the invariants over every sample are A17a
step 4.
"""

import copy
import hashlib
import json
import pickle
import socket
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import ParseResult, body_sha256
from fanfeed.sources.records import LiveStateRecord
from fanfeed.sources.scores365.game_minute import Scores365MinuteError
from fanfeed.sources.scores365.live_state_parser import (
    Scores365LiveStateError,
    parse_scores365_live_state,
)
from tests.unit.conftest import SCORES365_SAMPLES

FETCHED_AT = datetime(2031, 5, 6, 7, 8, 9, tzinfo=UTC)  # MADE UP: proves no clock is read
SECRET = "SECRET-BODY-TOKEN-4711"

LIVE_DETAIL = "match_detail_live_20261129-164915.json"
LIVE_STATS = "match_detail_live_20261129-164915-2.json"
FINISHED_DETAIL = "match_detail_finished_20261211-103835.json"
FINISHED_STATS = "match_detail_finished_20261211-103835-2.json"
FINISHED_SUGGESTED = "match_detail_finished_20261211-104008.json"
DAY_29_NOV = "live_list_na_20261129-092659.json"
DAY_07_DEC = "fixtures_na_20261211-103835.json"


def _sample(name: str) -> Path:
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


def _parse_real(name: str) -> ParseResult[LiveStateRecord]:
    return parse_scores365_live_state(_response(_sample(name).read_bytes()))


def _raw_games(name: str) -> list[dict[str, Any]]:
    """The game objects of a real games list, read with plain json (not with the reader)."""
    games = json.loads(_sample(name).read_bytes())["games"]
    assert isinstance(games, list)
    return games


def _raw_game(name: str) -> dict[str, Any]:
    """The `game` object of a real game data answer, read with plain json."""
    game = json.loads(_sample(name).read_bytes())["game"]
    assert isinstance(game, dict)
    return game


def _real_copy(name: str, position: int, expected_id: int, **changes: Any) -> dict[str, Any]:
    """A COPY of a real game object of a list with the changes applied (MADE UP: for example
    the competition id). The id is checked so that a moved position is noticed."""
    game = copy.deepcopy(_raw_games(name)[position])
    assert game["id"] == expected_id
    game.update(changes)
    return game


def _made_up_game(**overrides: Any) -> dict[str, Any]:
    """A MADE UP game object in the shape of the day lists (only the keys the parser reads)."""
    game: dict[str, Any] = {
        "id": 9000001,
        "sportId": 1,
        "competitionId": 7,
        "statusGroup": 2,
        "statusText": "Scheduled",
        "gameTime": -1.0,
        "gameTimeDisplay": "",
        "homeCompetitor": {"id": 501, "name": "Madeup Home", "score": -1.0},
        "awayCompetitor": {"id": 502, "name": "Madeup Away", "score": -1.0},
    }
    game.update(overrides)
    return game


def _list_body(*games: object) -> bytes:
    top = {"lastUpdateId": 1, "requestedUpdateId": -1, "ttl": 5, "games": list(games)}
    return json.dumps(top).encode()


def _detail_body(game: object) -> bytes:
    top = {"lastUpdateId": 1, "requestedUpdateId": -1, "ttl": 5, "game": game}
    return json.dumps(top).encode()


def _parse(*games: object) -> ParseResult[LiveStateRecord]:
    return parse_scores365_live_state(_response(_list_body(*games)))


def _live(**overrides: Any) -> dict[str, Any]:
    """A MADE UP live game (1st half, 33 minutes, 2-1)."""
    changes: dict[str, Any] = {
        "statusGroup": 3,
        "statusText": "1st Half",
        "gameTime": 33.0,
        "gameTimeDisplay": "33'",
        "homeCompetitor": {"id": 501, "name": "Madeup Home", "score": 2.0},
        "awayCompetitor": {"id": 502, "name": "Madeup Away", "score": 1.0},
    }
    changes.update(overrides)
    return _made_up_game(**changes)


# ---------------------------------------------------------------- REAL: the live game data


def test_the_live_game_data_is_read_in_full() -> None:
    # Read by hand from match_detail_live_20261129-164915.json, key `game` (Arsenal v Manchester
    # City): id 4741992, competitionId 7, statusId 6, statusGroup 3, statusText "1st Half",
    # gameTime 19.0, gameTimeDisplay "19'", homeCompetitor.score 0.0, awayCompetitor.score 0.0.
    result = _parse_real(LIVE_DETAIL)
    assert result.skipped == 0
    assert len(result.records) == 1
    record = result.records[0]
    assert record.match_id == "4741992"
    assert record.source is Source.SCORES365
    assert record.status is MatchStatus.LIVE
    assert record.raw_status == "3:1st Half"
    assert record.minute == 19
    assert record.added_time is None
    assert record.home_score == 0
    assert record.away_score == 0
    assert record.fetched_at == FETCHED_AT
    assert result.fetched_at == FETCHED_AT
    assert result.source is Source.SCORES365


def test_the_raw_live_values_are_what_the_test_says(  # guards the hand-read numbers above
) -> None:
    game = _raw_game(LIVE_DETAIL)
    assert (game["id"], game["competitionId"], game["statusGroup"], game["statusText"]) == (
        4741992,
        7,
        3,
        "1st Half",
    )
    assert (game["gameTime"], game["gameTimeDisplay"]) == (19.0, "19'")
    assert (game["homeCompetitor"]["score"], game["awayCompetitor"]["score"]) == (0.0, 0.0)


def test_the_live_statistics_answer_gives_the_same_record() -> None:
    # match_detail_live_20261129-164915-2.json: top-level `games` with ONE game, 4741992, "1st
    # Half", gameTime 19.0, "19'", scores 0.0 and 0.0 (checked by hand in the raw text).
    games = _raw_games(LIVE_STATS)
    assert len(games) == 1
    assert games[0]["id"] == 4741992
    result = _parse_real(LIVE_STATS)
    detail = _parse_real(LIVE_DETAIL)
    assert result.records == detail.records
    assert result.skipped == 0


# ---------------------------------------------------------------- REAL: the finished game


def test_the_finished_game_data_is_read_in_full() -> None:
    # Read by hand from match_detail_finished_20261211-103835.json, key `game` (Atletico Madrid v
    # Real Betis): id 4750769, competitionId 11, statusGroup 4, statusText "Ended", gameTime 90.0,
    # gameTimeDisplay "", homeCompetitor (Atletico Madrid) score 5.0, awayCompetitor score 6.0.
    # External hint (only a hint): the match ended Atletico Madrid 5, Real Betis 6. The sample
    # agrees.
    result = _parse_real(FINISHED_DETAIL)
    assert result.skipped == 0
    (record,) = result.records
    assert record.match_id == "4750769"
    assert record.status is MatchStatus.FINISHED
    assert record.raw_status == "4:Ended"
    assert (record.home_score, record.away_score) == (5, 6)
    # The source writes gameTime 90.0 for a finished game, but the A06b record has no minute for
    # a finished game: None, and so no added time.
    assert record.minute is None
    assert record.added_time is None


def test_the_raw_finished_values_are_what_the_test_says() -> None:
    game = _raw_game(FINISHED_DETAIL)
    assert (game["id"], game["competitionId"], game["statusGroup"], game["statusText"]) == (
        4750769,
        11,
        4,
        "Ended",
    )
    assert (game["gameTime"], game["gameTimeDisplay"]) == (90.0, "")
    assert game["homeCompetitor"]["name"] == "Atletico Madrid"
    assert (game["homeCompetitor"]["score"], game["awayCompetitor"]["score"]) == (5.0, 6.0)


@pytest.mark.parametrize("name", [FINISHED_STATS, FINISHED_SUGGESTED])
def test_other_real_answers_of_the_finished_game_agree(name: str) -> None:
    # Both files hold a `games` list with the game 4750769 "Ended" (and 5.0 / 6.0 in the stats
    # answer; the suggestions entry has no gameTime at all, which does not matter: a finished
    # game has no minute).
    entries = [g for g in _raw_games(name) if g["id"] == 4750769]
    assert len(entries) == 1
    result = _parse_real(name)
    record = next(r for r in result.records if r.match_id == "4750769")
    assert record.status is MatchStatus.FINISHED
    assert (record.home_score, record.away_score) == (5, 6)
    assert record.minute is None


# ---------------------------------------------------------------- REAL: games lists


def test_a_day_list_with_a_finished_game_of_a_configured_league() -> None:
    # live_list_na_20261129-092659.json, games[10]: id 4750774, competitionId 11 (LaLiga),
    # statusGroup 4, statusText "Final", gameTime 90.0, gameTimeDisplay "", scores 1.0 and 2.0.
    raw = _raw_games(DAY_29_NOV)[10]
    assert (raw["id"], raw["competitionId"], raw["statusText"]) == (4750774, 11, "Final")
    assert (raw["homeCompetitor"]["score"], raw["awayCompetitor"]["score"]) == (1.0, 2.0)
    result = _parse_real(DAY_29_NOV)
    record = next(r for r in result.records if r.match_id == "4750774")
    assert record.status is MatchStatus.FINISHED
    assert record.raw_status == "4:Final"
    assert (record.home_score, record.away_score) == (1, 2)
    assert record.minute is None


def test_a_day_list_with_the_finished_game_of_the_other_day() -> None:
    # fixtures_na_20261211-103835.json, games[8]: id 4750769, competitionId 11, "Ended", 5.0 / 6.0.
    raw = _raw_games(DAY_07_DEC)[8]
    assert (raw["id"], raw["competitionId"], raw["statusText"]) == (4750769, 11, "Ended")
    result = _parse_real(DAY_07_DEC)
    assert result.skipped == 50  # 51 games, only this one is of a configured league
    (record,) = result.records
    assert record.match_id == "4750769"
    assert (record.home_score, record.away_score, record.minute) == (5, 6, None)


def test_games_not_started_get_no_invented_score_and_no_invented_minute() -> None:
    # live_list_na_20261129-092659.json: the games of competition 7 and 11 with statusText
    # "Scheduled" have gameTime -1.0, gameTimeDisplay "" and both scores -1.0 (the source's mark
    # for "none"). Counted by hand with json: 9 of the 10 games of our leagues.
    raw = [g for g in _raw_games(DAY_29_NOV) if g["competitionId"] in (7, 11)]
    scheduled = [g["id"] for g in raw if g["statusText"] == "Scheduled"]
    assert len(raw) == 10
    assert len(scheduled) == 9
    for game in raw:
        if game["statusText"] == "Scheduled":
            assert game["gameTime"] == -1.0
            assert game["homeCompetitor"]["score"] == -1.0
            assert game["awayCompetitor"]["score"] == -1.0
    result = _parse_real(DAY_29_NOV)
    assert len(result.records) == 10
    assert result.skipped == 48
    assert [r.match_id for r in result.records] == [str(g["id"]) for g in raw]  # same order
    started = [r for r in result.records if r.status is not MatchStatus.NOT_STARTED]
    assert [r.match_id for r in started] == ["4750774"]
    for record in result.records:
        if record.status is MatchStatus.NOT_STARTED:
            assert record.minute is None
            assert record.added_time is None
            assert record.home_score is None  # not 0
            assert record.away_score is None
            assert record.raw_status == "2:Scheduled"


# ---------------------------------------------------------------- MADE UP: copies of real games


@pytest.mark.parametrize(
    ("position", "game_id", "status", "raw_status", "minute", "scores"),
    [
        # live_list_na_20261129-092659.json, read by hand (competition id changed to 7: MADE UP)
        (21, 4744085, MatchStatus.LIVE, "3:1st Half", 12, (0, 0)),  # "1st Half" 12.0 "12'"
        (19, 4663604, MatchStatus.LIVE, "3:1st Half", 26, (0, 1)),  # "1st Half" 26.0 "26'"
        (14, 4858042, MatchStatus.LIVE, "3:2nd Half", 70, (1, 1)),  # "2nd Half" 70.0 "70'"
        (15, 4854910, MatchStatus.LIVE, "3:2nd Half", 71, (3, 3)),  # "2nd Half" 71.0 "71'"
        # "Halftime" 45.0 "45'": the source writes a minute, the record has none at half time
        (16, 4803335, MatchStatus.HALF_TIME, "3:Halftime", None, (0, 0)),
        (17, 4808694, MatchStatus.HALF_TIME, "3:Halftime", None, (1, 1)),
        (18, 4808695, MatchStatus.HALF_TIME, "3:Halftime", None, (1, 0)),
        # "After Penalties" 128.0 "": a finished game, no minute
        (12, 4898845, MatchStatus.FINISHED, "4:After Penalties", None, (1, 1)),
    ],
)
def test_live_half_time_and_penalty_games_of_a_day_list_copied_into_our_league(
    position: int,
    game_id: int,
    status: MatchStatus,
    raw_status: str,
    minute: int | None,
    scores: tuple[int, int],
) -> None:
    game = _real_copy(DAY_29_NOV, position, game_id, competitionId=7)
    result = _parse(game)
    (record,) = result.records
    assert result.skipped == 0
    assert record.match_id == str(game_id)
    assert record.status is status
    assert record.raw_status == raw_status
    assert record.minute == minute
    assert record.added_time is None
    assert (record.home_score, record.away_score) == scores


def test_the_cancelled_game_copied_into_our_league_has_no_score_and_no_minute() -> None:
    # fixtures_na_20261211-103835.json, games[30] (id 4905314) "Cancelled", gameTime -1.0, both
    # scores -1.0 (competition id changed to 7: MADE UP).
    game = _real_copy(DAY_07_DEC, 30, 4905314, competitionId=7)
    (record,) = _parse(game).records
    assert record.status is MatchStatus.CANCELLED
    assert record.raw_status == "4:Cancelled"
    assert (record.home_score, record.away_score, record.minute) == (None, None, None)


def test_the_other_competitions_of_the_real_day_lists_are_skipped_even_when_live() -> None:
    # The 5 live and 3 half-time games of the 2026-11-29 list are not of our leagues.
    result = _parse_real(DAY_29_NOV)
    assert {r.status for r in result.records} == {MatchStatus.NOT_STARTED, MatchStatus.FINISHED}
    assert all(r.status is not MatchStatus.LIVE for r in result.records)
    assert result.skipped == 58 - 10


# ---------------------------------------------------------------- MADE UP: inputs


@pytest.mark.parametrize("form", ["list", "detail"])
def test_an_unconfigured_competition_with_an_unknown_status_is_skipped_and_counted(
    form: str,
) -> None:
    other = _made_up_game(
        competitionId=424242,
        statusGroup=9,
        statusText=SECRET,
        gameTime=SECRET,
        homeCompetitor={"id": 501, "name": "x", "score": SECRET},
    )
    body = _list_body(other) if form == "list" else _detail_body({**other, "events": []})
    result = parse_scores365_live_state(_response(body))
    assert result.records == ()
    assert result.skipped == 1


def test_a_mixed_list_keeps_order_and_counts_the_skipped_game() -> None:
    first = _live(id=1, gameTime=10.0, gameTimeDisplay="10'")
    other = _made_up_game(id=2, competitionId=99, statusGroup=77, statusText="Odd")
    second = _made_up_game(id=3, competitionId=11)
    result = _parse(first, other, second)
    assert [r.match_id for r in result.records] == ["1", "3"]
    assert result.skipped == 1
    assert result.records[0].minute == 10
    assert result.records[1].status is MatchStatus.NOT_STARTED


def test_an_unknown_status_in_a_configured_league_raises_with_the_position() -> None:
    games = [_made_up_game(id=1), _made_up_game(id=2, statusGroup=3, statusText="Odd " + SECRET)]
    with pytest.raises(Scores365LiveStateError) as error:
        _parse(*games)
    assert error.value.position == 1
    assert error.value.step == "status"
    assert "entry 1" in str(error.value)
    assert SECRET not in str(error.value)
    assert SECRET not in repr(error.value)
    assert error.value.__context__ is None


@pytest.mark.parametrize(
    "changes",
    [
        {"statusGroup": None},
        {"statusText": None},
        {"statusGroup": 3.0},  # a float group is unknown (step 1 rule)
        {"statusGroup": 3, "statusText": "1st half"},  # exact text only
        {"statusGroup": 4, "statusText": "Postponed"},  # not in any sample
        {"statusGroup": 3, "statusText": "Extra Time"},  # not in any sample
    ],
)
def test_other_unknown_status_pairs_raise(changes: dict[str, Any]) -> None:
    with pytest.raises(Scores365LiveStateError) as error:
        _parse(_made_up_game(**changes))
    assert (error.value.position, error.value.step) == (0, "status")


@pytest.mark.parametrize(
    "changes",
    [
        {"gameTime": None},
        {"gameTime": -1.0},
        {"gameTime": 33.5},
        {"gameTime": "33"},
        {"gameTime": True},
        {"gameTimeDisplay": "33+2'"},
        {"gameTimeDisplay": "34'"},
        {"gameTimeDisplay": SECRET},
    ],
)
def test_an_unreadable_minute_of_a_live_game_raises_with_the_position(
    changes: dict[str, Any],
) -> None:
    games = [_made_up_game(id=1), _live(id=2, **changes)]
    with pytest.raises(Scores365MinuteError) as error:
        _parse(*games)
    assert error.value.position == 1
    assert "entry 1" in str(error.value)
    assert SECRET not in str(error.value)
    assert error.value.__context__ is None


def test_a_live_game_without_any_clock_key_raises() -> None:
    game = _live()
    del game["gameTime"]
    del game["gameTimeDisplay"]
    with pytest.raises(Scores365MinuteError):
        _parse(game)


@pytest.mark.parametrize(
    ("status_group", "status_text"),
    [(2, "Scheduled"), (3, "Halftime"), (4, "Ended"), (4, "Final"), (4, "Cancelled")],
)
def test_a_game_that_is_not_live_has_no_minute_whatever_its_clock_says(
    status_group: int, status_text: str
) -> None:
    # MADE UP: the clock of a game that is not live is not read, so even a strange one is
    # harmless and never becomes a minute.
    for clock in (
        {"gameTime": 45.0, "gameTimeDisplay": "45'"},
        {"gameTime": None},
        {"gameTime": -9},
    ):
        score = -1.0 if status_group == 2 or status_text == "Cancelled" else 1.0
        game = _made_up_game(
            statusGroup=status_group,
            statusText=status_text,
            homeCompetitor={"id": 501, "name": "a", "score": score},
            awayCompetitor={"id": 502, "name": "b", "score": score},
            **clock,
        )
        (record,) = _parse(game).records
        assert record.minute is None
        assert record.added_time is None


@pytest.mark.parametrize(
    "changes",
    [
        {"homeCompetitor": {"id": 501, "name": "a"}},  # no score key
        {"awayCompetitor": {"id": 502, "name": "b", "score": None}},
        {"awayCompetitor": {"id": 502, "name": "b", "score": "1"}},
        {"awayCompetitor": {"id": 502, "name": "b", "score": True}},
        {"awayCompetitor": {"id": 502, "name": "b", "score": 1.5}},
        {"awayCompetitor": {"id": 502, "name": "b", "score": -2.0}},
        {"awayCompetitor": {"id": 502, "name": "b", "score": -1.0}},  # no-score mark in a live game
        {"homeCompetitor": {"id": 501, "name": "a", "score": -1.0}},
        {"homeCompetitor": {"id": 501, "name": "a", "score": float("nan")}},
    ],
)
def test_a_score_that_cannot_be_read_raises_with_the_position(changes: dict[str, Any]) -> None:
    with pytest.raises(Scores365LiveStateError) as error:
        _parse(_made_up_game(id=1), _live(id=2, **changes))
    assert (error.value.position, error.value.step) == (1, "scores")


@pytest.mark.parametrize("side", ["homeCompetitor", "awayCompetitor"])
def test_a_missing_team_object_raises(side: str) -> None:
    game = _live()
    del game[side]
    with pytest.raises(Scores365LiveStateError) as error:
        _parse(game)
    assert (error.value.position, error.value.step) == (0, "fields")


def test_a_missing_competition_id_raises_and_is_never_skipped() -> None:
    game = _live()
    del game["competitionId"]
    with pytest.raises(Scores365LiveStateError) as error:
        _parse(game)
    assert (error.value.position, error.value.step) == (0, "fields")


def test_a_game_not_started_with_one_score_only_is_refused_by_the_record() -> None:
    game = _made_up_game(
        homeCompetitor={"id": 501, "name": "a", "score": 0.0},
        awayCompetitor={"id": 502, "name": "b", "score": -1.0},
    )
    with pytest.raises(Scores365LiveStateError) as error:
        _parse(game)
    assert (error.value.position, error.value.step) == (0, "record")
    assert "a combination of fields" in str(error.value)
    assert error.value.__context__ is None


def test_a_score_on_a_game_not_started_is_kept_as_the_source_gives_it() -> None:
    game = _made_up_game(
        homeCompetitor={"id": 501, "name": "a", "score": 0.0},
        awayCompetitor={"id": 502, "name": "b", "score": 0.0},
    )
    (record,) = _parse(game).records
    assert (record.home_score, record.away_score) == (0, 0)


def test_a_made_up_live_game_is_read_fully() -> None:
    (record,) = _parse(_live(id=77)).records
    assert record.match_id == "77"
    assert record.status is MatchStatus.LIVE
    assert (record.minute, record.added_time) == (33, None)
    assert (record.home_score, record.away_score) == (2, 1)


def test_the_game_data_form_reads_a_configured_game_and_counts_nothing_else() -> None:
    game = {**_live(id=88), "events": [{"eventType": {"id": 1}}, 5, None]}
    result = parse_scores365_live_state(_response(_detail_body(game)))
    (record,) = result.records
    assert record.match_id == "88"
    assert record.minute == 33
    assert result.skipped == 0  # the event markers are not games


def test_a_game_data_error_names_position_zero() -> None:
    game = {**_made_up_game(id=88, statusGroup=3, statusText="Odd"), "events": []}
    with pytest.raises(Scores365LiveStateError) as error:
        parse_scores365_live_state(_response(_detail_body(game)))
    assert error.value.position == 0


@pytest.mark.parametrize(
    "body",
    [b"", b"not json", b"[]", b'{"x": 1}', b'{"games": 5}', b'{"game": 5}', b'{"game": {}}'],
)
def test_an_answer_that_is_neither_form_raises_without_the_body(body: bytes) -> None:
    with pytest.raises(SourceFormatError) as error:
        parse_scores365_live_state(_response(body))
    assert error.value.source is Source.SCORES365
    assert body.decode() not in str(error.value) or body == b""


def test_an_empty_games_list_is_a_valid_empty_result() -> None:
    result = _parse()
    assert result.records == ()
    assert result.skipped == 0


def test_the_body_text_is_never_in_an_error() -> None:
    game = _made_up_game(statusGroup=3, statusText=SECRET)
    with pytest.raises(SourceFormatError) as error:
        _parse(game)
    assert SECRET not in str(error.value)
    assert SECRET not in repr(error.value.args)


def test_the_errors_can_be_pickled_and_copied() -> None:
    with pytest.raises(Scores365LiveStateError) as error:
        _parse(_made_up_game(statusGroup=9, statusText="x"))
    for clone in (pickle.loads(pickle.dumps(error.value)), copy.copy(error.value)):
        assert isinstance(clone, Scores365LiveStateError)
        assert (clone.position, clone.step) == (0, "status")
        assert str(clone) == str(error.value)


# ---------------------------------------------------------------- records, contract, purity


REAL_FILES = [
    LIVE_DETAIL,
    LIVE_STATS,
    FINISHED_DETAIL,
    FINISHED_STATS,
    FINISHED_SUGGESTED,
    DAY_29_NOV,
    DAY_07_DEC,
]


@pytest.mark.parametrize("name", REAL_FILES)
def test_every_record_validates_and_follows_the_contract(name: str) -> None:
    body = _sample(name).read_bytes()
    result = parse_scores365_live_state(_response(body))
    assert result.body_sha256 == body_sha256(body) == hashlib.sha256(body).hexdigest()
    assert result.source is Source.SCORES365
    assert result.fetched_at == FETCHED_AT
    assert result.fetched_at.utcoffset() == UTC.utcoffset(None)
    assert result.records
    for record in result.records:
        assert isinstance(record, LiveStateRecord)
        assert LiveStateRecord.model_validate(record.model_dump()) == record
        assert record.fetched_at.tzinfo is not None
        assert record.fetched_at.utcoffset() == UTC.utcoffset(None)
        assert record.source is Source.SCORES365
        assert record.match_id.isdigit()
        assert record.raw_status
        assert (record.home_score is None) == (record.away_score is None)
        if record.status is not MatchStatus.LIVE:
            assert record.minute is None
        if record.minute is None:
            assert record.added_time is None


def test_the_same_input_gives_an_equal_result() -> None:
    body = _sample(DAY_29_NOV).read_bytes()
    assert parse_scores365_live_state(_response(body)) == parse_scores365_live_state(
        _response(body)
    )


def test_the_clock_of_the_machine_is_not_used() -> None:
    (record,) = _parse(_live()).records
    assert record.fetched_at == FETCHED_AT  # MADE UP year 2031, not now


def test_the_parser_never_touches_the_network() -> None:
    body = _sample(LIVE_DETAIL).read_bytes()
    with (
        patch.object(socket, "socket", side_effect=AssertionError("network used")),
        patch.object(socket, "getaddrinfo", side_effect=AssertionError("network used")),
        patch.object(socket, "create_connection", side_effect=AssertionError("network used")),
    ):
        assert parse_scores365_live_state(_response(body)).records
        assert _parse(_live()).records


def test_the_real_samples_are_unchanged_by_the_parse() -> None:
    before = {name: hashlib.sha256(_sample(name).read_bytes()).hexdigest() for name in REAL_FILES}
    for name in REAL_FILES:
        _parse_real(name)
    after = {name: hashlib.sha256(_sample(name).read_bytes()).hexdigest() for name in REAL_FILES}
    assert before == after


def test_the_input_bytes_are_not_changed() -> None:
    body = _list_body(_live(), _made_up_game())
    raw = _response(body)
    parse_scores365_live_state(raw)
    assert raw.body == body
