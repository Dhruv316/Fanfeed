"""365Scores `parse_scores365_fixtures` (A17a step 2). Offline.

REAL samples (tests/fixtures/scores365, read only): the two DAY lists, which are the only samples
that list games of many competitions (no sample lists the games of ONE competition: see
docs/BUILD_LOG.md, "A17 step 1: sample study"). The `/web/game/stats/` samples are NOT used: their
`startTime` is 5 h 30 min earlier than the day lists and the game data for the same game (cause
UNVERIFIED, see "A17a step 1"), so no kickoff of such a sample may be used for a fixture. The
suggestions and bets teaser samples also hold a `games` list but are not day lists or game data,
so they are not used either.

Everything marked MADE UP is invented test data, built inside the tests, never saved as a file. A
few made-up games are COPIES of a real game object with the competition id changed to 7 (said in
each test): the real samples hold no live, half-time or cancelled game of a configured league.

Hand-checked values were read from the raw sample text (file name and position in `games` are in
the comments, position = index among the game objects) and NOT taken from the parser. UTC times
were worked out by hand: the value carries `+05:30`, so UTC = local time minus 5 h 30 min.
"""

import copy
import hashlib
import json
import math
import pickle
import re
import socket
import time
import tracemalloc
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import ParseResult, body_sha256
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.scores365.fixtures_parser import (
    Scores365FixtureError,
    parse_scores365_fixtures,
)
from fanfeed.sources.scores365.games_reader import read_games
from fanfeed.sources.scores365.request_config import (
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    SCORES365_REQUEST_CONFIG,
)
from tests.unit.conftest import SCORES365_SAMPLES

FETCHED_AT = datetime(2031, 5, 6, 7, 8, 9, tzinfo=UTC)  # MADE UP: proves no clock is read
SECRET = "SECRET-BODY-TOKEN-4711"

DAY_29_NOV = "live_list_na_20261129-092659.json"
DAY_07_DEC = "fixtures_na_20261211-103835.json"
# Game objects per list, counted in A17 step 1 with json.load; skipped = games of other
# competitions (all of them are skipped: no marker in either list).
GAMES = {DAY_29_NOV: 58, DAY_07_DEC: 51}
# Games of our two competitions per list (competition 7 and 11), counted below from the raw text.
OURS = {DAY_29_NOV: {"7": 6, "11": 4}, DAY_07_DEC: {"11": 1}}
REAL = [pytest.param(name, id=name) for name in GAMES]
LEAGUE_OF = {"7": PREMIER_LEAGUE_KEY, "11": LA_LIGA_KEY}


def _sample(name: str) -> Path:
    path = SCORES365_SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/scores365")
    return path


def _response(body: bytes) -> RawResponse:
    return RawResponse(
        source=Source.SCORES365,
        url="https://made-up.invalid/web/games/allscores/",
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _parse_real(name: str) -> ParseResult[FixtureRecord]:
    return parse_scores365_fixtures(_response(_sample(name).read_bytes()))


def _raw_games(name: str) -> list[dict[str, Any]]:
    """The game objects of a real sample, read with plain json (not with the reader)."""
    games = json.loads(_sample(name).read_bytes())["games"]
    assert isinstance(games, list)
    return games


def _ours_in_order(name: str) -> list[tuple[str, str]]:
    """(game id, competition id) of the games of OUR competitions, in file order, counted from
    the raw text with a regular expression (independent of the reader and of json)."""
    text = _sample(name).read_text(encoding="utf-8")
    found = re.findall(r'\{"id":(\d+),"sportId":1,"competitionId":(\d+),', text)
    return [pair for pair in found if pair[1] in LEAGUE_OF]


def _all_competition_ids(name: str) -> list[str]:
    text = _sample(name).read_text(encoding="utf-8")
    return re.findall(r'"sportId":1,"competitionId":(\d+),', text)


# ---------------------------------------------------------------- MADE UP inputs


def _made_up_game(**overrides: Any) -> dict[str, Any]:
    """A MADE UP game object in the shape of the day lists (only the keys the parser reads)."""
    game: dict[str, Any] = {
        "id": 9000001,
        "sportId": 1,
        "competitionId": 7,
        "startTime": "2031-05-06T19:35:00+05:30",
        "statusGroup": 2,
        "statusText": "Scheduled",
        "homeCompetitor": {"id": 501, "name": "Madeup Home", "score": -1.0},
        "awayCompetitor": {"id": 502, "name": "Madeup Away", "score": -1.0},
    }
    game.update(overrides)
    return game


def _made_up_body(*games: object, raw_text: str | None = None) -> bytes:
    if raw_text is not None:
        return raw_text.encode()
    top = {"lastUpdateId": 1, "requestedUpdateId": -1, "ttl": 5, "games": list(games)}
    return json.dumps(top).encode()


def _parse(*games: object) -> ParseResult[FixtureRecord]:
    return parse_scores365_fixtures(_response(_made_up_body(*games)))


def _real_copy(name: str, position: int, expected_id: int, **changes: Any) -> dict[str, Any]:
    """A COPY of a real game object with the changes applied (MADE UP: for example the
    competition id). The id is checked so that a moved position is noticed."""
    game = copy.deepcopy(_raw_games(name)[position])
    assert game["id"] == expected_id
    game.update(changes)
    return game


# ---------------------------------------------------------------- counts on every real sample


@pytest.mark.parametrize("name", REAL)
def test_records_plus_skipped_equal_the_games_of_the_reader(name: str) -> None:
    result = _parse_real(name)
    read = read_games(_response(_sample(name).read_bytes()))
    assert len(read.entries) == GAMES[name]  # independent of the parser: counted in A17
    assert read.skipped_markers == 0  # both lists: every item is a game object
    assert len(result.records) + result.skipped == len(read.entries)
    assert len(result.records) + result.skipped == GAMES[name]


@pytest.mark.parametrize("name", REAL)
def test_records_per_league_equal_the_independent_count(name: str) -> None:
    # Independent count: a regular expression over the raw text finds each game object
    # (`{"id":N,"sportId":1,"competitionId":C,`) and we count the ones whose competition id is
    # configured. No JSON, no reader.
    competition_ids = _all_competition_ids(name)
    assert len(competition_ids) == GAMES[name]
    expected = {
        key: sum(1 for c in competition_ids if c == competition)
        for competition, key in LEAGUE_OF.items()
    }
    result = _parse_real(name)
    got = {
        key: sum(1 for r in result.records if r.league_name == key) for key in LEAGUE_OF.values()
    }
    assert got == expected
    # The same counts written down by hand from the A17 study: 2026-11-29 holds 6 Premier League
    # and 4 LaLiga games, 2026-12-07 holds 1 LaLiga game and 0 Premier League games.
    by_competition = OURS[name]
    assert got[PREMIER_LEAGUE_KEY] == by_competition.get("7", 0)
    assert got[LA_LIGA_KEY] == by_competition.get("11", 0)
    assert result.skipped == GAMES[name] - sum(by_competition.values())


@pytest.mark.parametrize("name", REAL)
def test_records_come_out_in_source_order_with_the_ids_of_the_raw_text(name: str) -> None:
    result = _parse_real(name)
    expected = _ours_in_order(name)
    assert [r.match_id for r in result.records] == [game_id for game_id, _ in expected]
    assert [r.source_league_id for r in result.records] == [c for _, c in expected]
    assert [r.league_name for r in result.records] == [LEAGUE_OF[c] for _, c in expected]


def test_the_two_day_lists_skip_48_and_50_games_of_other_competitions() -> None:
    assert _parse_real(DAY_29_NOV).skipped == 48
    assert _parse_real(DAY_07_DEC).skipped == 50
    assert len(_parse_real(DAY_29_NOV).records) == 10
    assert len(_parse_real(DAY_07_DEC).records) == 1


@pytest.mark.parametrize("name", REAL)
def test_every_record_is_valid_aware_utc_and_not_started_games_have_no_score(name: str) -> None:
    result = _parse_real(name)
    assert result.source is Source.SCORES365
    assert result.fetched_at == FETCHED_AT
    assert result.body_sha256 == hashlib.sha256(_sample(name).read_bytes()).hexdigest()
    for record in result.records:
        assert FixtureRecord.model_validate(record.model_dump()) == record
        assert record.source is Source.SCORES365
        assert record.fetched_at == FETCHED_AT
        assert record.kickoff.tzinfo is not None
        assert record.kickoff.utcoffset() == timedelta(0)
        assert record.status in {MatchStatus.NOT_STARTED, MatchStatus.FINISHED}
        if record.status is MatchStatus.NOT_STARTED:
            assert record.home_score is None
            assert record.away_score is None
            assert record.raw_status == "2:Scheduled"
        else:
            assert record.home_score is not None
            assert record.away_score is not None


# ---------------------------------------------------------------- hand-checked records

# (file, position in `games`, game id, league key, competition id, home, home id, away, away id,
#  kickoff UTC, status, raw status, home score, away score). Each row was read from the raw
# sample text; the comment above it says where and how the UTC time was worked out.
NS = MatchStatus.NOT_STARTED
FIN = MatchStatus.FINISHED
HAND_CHECKED = [
    # live_list_na_20261129-092659.json games[10] (first of our games in this list), LaLiga:
    # "startTime":"2026-11-29T01:30:00+05:30" -> 01:30 - 5:30 = 20:00 UTC on 2026-11-28.
    # "Real Madrid" 131 "score":1.0, "Alaves" 168 "score":2.0, 4/"Final".
    (
        DAY_29_NOV,
        10,
        "4750774",
        LA_LIGA_KEY,
        "11",
        "Real Madrid",
        "131",
        "Alaves",
        "168",
        datetime(2026, 11, 28, 20, 0, tzinfo=UTC),
        FIN,
        "4:Final",
        1,
        2,
    ),
    # games[28], LaLiga: "2026-11-29T18:30:00+05:30" -> 13:00 UTC. Valencia 139, Osasuna 143,
    # both scores -1.0, 2/"Scheduled".
    (
        DAY_29_NOV,
        28,
        "4750772",
        LA_LIGA_KEY,
        "11",
        "Valencia",
        "139",
        "Osasuna",
        "143",
        datetime(2026, 11, 29, 13, 0, tzinfo=UTC),
        NS,
        "2:Scheduled",
        None,
        None,
    ),
    # games[46], LaLiga: "2026-11-29T20:45:00+05:30" -> 15:15 UTC. "Deportivo A Coruña" 148 (a
    # non-ASCII name), "FC Barcelona" 132, both -1.0, 2/"Scheduled".
    (
        DAY_29_NOV,
        46,
        "4750779",
        LA_LIGA_KEY,
        "11",
        "Deportivo A Coruña",
        "148",
        "FC Barcelona",
        "132",
        datetime(2026, 11, 29, 15, 15, tzinfo=UTC),
        NS,
        "2:Scheduled",
        None,
        None,
    ),
    # games[56] (LAST of our games in this list), LaLiga: "2026-11-29T23:00:00+05:30" -> 17:30
    # UTC. "Celta Vigo" 158, "Villarreal" 133, both -1.0, 2/"Scheduled".
    (
        DAY_29_NOV,
        56,
        "4750780",
        LA_LIGA_KEY,
        "11",
        "Celta Vigo",
        "158",
        "Villarreal",
        "133",
        datetime(2026, 11, 29, 17, 30, tzinfo=UTC),
        NS,
        "2:Scheduled",
        None,
        None,
    ),
    # games[27] (FIRST Premier League game), competition 7: "2026-11-29T17:30:00+05:30" -> 12:00
    # UTC. "Everton" 107, "Liverpool" 108, both -1.0, 2/"Scheduled".
    (
        DAY_29_NOV,
        27,
        "4741988",
        PREMIER_LEAGUE_KEY,
        "7",
        "Everton",
        "107",
        "Liverpool",
        "108",
        datetime(2026, 11, 29, 12, 0, tzinfo=UTC),
        NS,
        "2:Scheduled",
        None,
        None,
    ),
    # games[38], competition 7: "2026-11-29T19:35:00+05:30" -> 14:05 UTC. "Sunderland" 117,
    # "Tottenham" 114, both -1.0.
    (
        DAY_29_NOV,
        38,
        "4741982",
        PREMIER_LEAGUE_KEY,
        "7",
        "Sunderland",
        "117",
        "Tottenham",
        "114",
        datetime(2026, 11, 29, 14, 5, tzinfo=UTC),
        NS,
        "2:Scheduled",
        None,
        None,
    ),
    # games[53] (the LIVE-sample game before kickoff), competition 7:
    # "2026-11-29T22:00:00+05:30" -> 16:30 UTC. "Arsenal" 104, "Manchester City" 110, both -1.0.
    (
        DAY_29_NOV,
        53,
        "4741992",
        PREMIER_LEAGUE_KEY,
        "7",
        "Arsenal",
        "104",
        "Manchester City",
        "110",
        datetime(2026, 11, 29, 16, 30, tzinfo=UTC),
        NS,
        "2:Scheduled",
        None,
        None,
    ),
    # fixtures_na_20261211-103835.json games[8] (the only game of ours in this list, so first AND
    # last), LaLiga: "2026-12-07T01:30:00+05:30" -> 20:00 UTC on 2026-12-06. "Atletico Madrid" 134
    # "score":5.0, "Real Betis" 146 "score":6.0, 4/"Ended". The external hint says 5-6 (hint only).
    (
        DAY_07_DEC,
        8,
        "4750769",
        LA_LIGA_KEY,
        "11",
        "Atletico Madrid",
        "134",
        "Real Betis",
        "146",
        datetime(2026, 12, 6, 20, 0, tzinfo=UTC),
        FIN,
        "4:Ended",
        5,
        6,
    ),
]


@pytest.mark.parametrize(
    "row", [pytest.param(row, id=f"{row[0][:9]}-{row[2]}") for row in HAND_CHECKED]
)
def test_hand_checked_records(row: tuple[Any, ...]) -> None:
    (name, position, game_id, league, competition, home, home_id, away, away_id) = row[:9]
    kickoff, status, raw_status, home_score, away_score = row[9:]
    # The position is the one in the raw file (read with plain json, not with the parser).
    assert _raw_games(name)[position]["id"] == int(game_id)
    found = [r for r in _parse_real(name).records if r.match_id == game_id]
    assert len(found) == 1
    assert found[0] == FixtureRecord(
        source=Source.SCORES365,
        fetched_at=FETCHED_AT,
        match_id=game_id,
        league_name=league,
        source_league_id=competition,
        kickoff=kickoff,
        home_team_name=home,
        home_source_team_id=home_id,
        away_team_name=away,
        away_source_team_id=away_id,
        status=status,
        raw_status=raw_status,
        home_score=home_score,
        away_score=away_score,
    )


def test_the_hand_checked_records_cover_both_leagues_and_the_states_the_samples_show() -> None:
    leagues = {row[3] for row in HAND_CHECKED}
    assert leagues == {PREMIER_LEAGUE_KEY, LA_LIGA_KEY}
    for league in leagues:
        assert sum(1 for row in HAND_CHECKED if row[3] == league) >= 3
    states = {row[10] for row in HAND_CHECKED}
    assert states == {NS, FIN}  # no live or cancelled game of our leagues is in a list sample


def test_the_finished_atletico_madrid_v_real_betis_game_shows_5_and_6() -> None:
    record = next(r for r in _parse_real(DAY_07_DEC).records if r.match_id == "4750769")
    assert (record.home_team_name, record.home_score) == ("Atletico Madrid", 5)
    assert (record.away_team_name, record.away_score) == ("Real Betis", 6)


def test_first_and_last_record_of_the_sample_lists() -> None:
    first_last = {
        DAY_29_NOV: ("4750774", "4750780"),  # games[10] and games[56] of the list
        DAY_07_DEC: ("4750769", "4750769"),  # one record: first and last
    }
    for name, (first, last) in first_last.items():
        records = _parse_real(name).records
        assert records[0].match_id == first
        assert records[-1].match_id == last


# ---------------------------------------------------------------- states without a sample of ours


def test_live_halftime_penalties_and_cancelled_look_as_the_table_says() -> None:
    # MADE UP: each game is a COPY of a real game object of another league (position and id
    # named) with `competitionId` changed to 7 (or 11), because the day lists hold no live,
    # half-time or cancelled game of a configured league.
    games = [
        # live_list games[14] Taichung v Leopard Cat FC, 3/"2nd Half", 1.0-1.0, 70'.
        _real_copy(DAY_29_NOV, 14, 4858042, competitionId=7),
        # live_list games[16] Hong Kong FC v Hong Kong Rangers, 3/"Halftime", 0.0-0.0.
        _real_copy(DAY_29_NOV, 16, 4803335, competitionId=11),
        # live_list games[19] Surkhon Termez v Lokomotiv Tashkent, 3/"1st Half", 0.0-1.0, 26'.
        _real_copy(DAY_29_NOV, 19, 4663604, competitionId=7),
        # live_list games[12] Velez Sarsfield v Independiente, 4/"After Penalties", 1.0-1.0.
        _real_copy(DAY_29_NOV, 12, 4898845, competitionId=11),
        # fixtures games[30] Oita Trinita v Kumamoto, 4/"Cancelled", -1.0 and -1.0.
        _real_copy(DAY_07_DEC, 30, 4905314, competitionId=7),
    ]
    records = _parse(*games).records
    assert [(r.status, r.raw_status, r.home_score, r.away_score) for r in records] == [
        (MatchStatus.LIVE, "3:2nd Half", 1, 1),
        (MatchStatus.HALF_TIME, "3:Halftime", 0, 0),
        (MatchStatus.LIVE, "3:1st Half", 0, 1),
        (MatchStatus.FINISHED, "4:After Penalties", 1, 1),
        (MatchStatus.CANCELLED, "4:Cancelled", None, None),
    ]
    assert [r.league_name for r in records] == [
        PREMIER_LEAGUE_KEY,
        LA_LIGA_KEY,
        PREMIER_LEAGUE_KEY,
        LA_LIGA_KEY,
        PREMIER_LEAGUE_KEY,
    ]
    # The kickoffs follow the same rule as for the hand-checked games: 13:30+05:30 -> 08:00 UTC,
    # 14:00+05:30 -> 08:30 UTC, 14:30+05:30 -> 09:00 UTC, 04:30+05:30 -> 23:00 UTC the day
    # before, 07:30+05:30 -> 02:00 UTC the same day (2026-12-07).
    assert [r.kickoff for r in records] == [
        datetime(2026, 11, 29, 8, 0, tzinfo=UTC),
        datetime(2026, 11, 29, 8, 30, tzinfo=UTC),
        datetime(2026, 11, 29, 9, 0, tzinfo=UTC),
        datetime(2026, 11, 28, 23, 0, tzinfo=UTC),
        datetime(2026, 12, 7, 2, 0, tzinfo=UTC),
    ]


def test_a_live_game_keeps_the_scores_and_no_minute_in_the_record() -> None:
    # The fixture record has no minute field (the minute is step 3, the live state record).
    record = _parse(_real_copy(DAY_29_NOV, 14, 4858042, competitionId=7)).records[0]
    assert "minute" not in FixtureRecord.model_fields
    assert (record.home_score, record.away_score) == (1, 1)


def test_the_status_text_in_both_languages_of_the_samples_is_finished() -> None:
    # "Final" (langId=9 capture) and "Ended" (langId=1 capture) both map to FINISHED; the
    # language is not looked at (owner decision).
    final = _real_copy(DAY_29_NOV, 10, 4750774)
    ended = _real_copy(DAY_07_DEC, 8, 4750769)
    records = _parse(final, ended).records
    assert [(r.raw_status, r.status) for r in records] == [
        ("4:Final", MatchStatus.FINISHED),
        ("4:Ended", MatchStatus.FINISHED),
    ]


# ---------------------------------------------------------------- unconfigured competitions


def test_other_competitions_are_skipped_and_counted_even_with_odd_values() -> None:
    # MADE UP: a game of competition 8888 with an unknown status, a kickoff nobody can read and
    # no teams must NOT raise: it is skipped and counted before anything else is looked at.
    odd = _made_up_game(
        competitionId=8888,
        statusGroup=77,
        statusText="Made up state",
        startTime="not a time",
        homeCompetitor=None,
        awayCompetitor=5,
    )
    ours = _made_up_game()
    result = _parse(odd, ours, copy.deepcopy(odd))
    assert [r.match_id for r in result.records] == ["9000001"]
    assert result.skipped == 2


def test_a_competition_with_the_name_premier_league_but_another_id_is_not_ours() -> None:
    # Observed in samples: competition 42 is also called "Premier League" in the display name.
    game = _made_up_game(competitionId=42, competitionDisplayName="Premier League")
    result = _parse(game)
    assert result.records == ()
    assert result.skipped == 1


def test_a_list_without_any_of_our_games_is_a_valid_empty_result() -> None:
    result = _parse(_made_up_game(competitionId=1), _made_up_game(competitionId=2))
    assert result.records == ()
    assert result.skipped == 2
    assert result.is_empty


def test_an_empty_games_list_gives_no_record_and_nothing_skipped() -> None:
    result = _parse()
    assert result.records == ()
    assert result.skipped == 0


def test_items_that_are_not_games_count_as_skipped_and_do_not_move_positions() -> None:
    # MADE UP: the reader skips a non-game item and counts it; the position of a game is its
    # index among the game entries, so the error names position 1 here.
    body = _made_up_body("marker", _made_up_game(), _made_up_game(startTime="x"))
    with pytest.raises(SourceFormatError) as error:
        parse_scores365_fixtures(_response(body))
    assert "entry 1" in str(error.value)
    ok = parse_scores365_fixtures(_response(_made_up_body("marker", _made_up_game())))
    assert len(ok.records) == 1
    assert ok.skipped == 1


def test_records_keep_the_source_order_across_both_leagues_made_up() -> None:
    games = [
        _made_up_game(id=3, competitionId=11),
        _made_up_game(id=1, competitionId=7),
        _made_up_game(id=2, competitionId=99),
        _made_up_game(id=9, competitionId=7),
    ]
    records = _parse(*games).records
    assert [r.match_id for r in records] == ["3", "1", "9"]
    assert [r.league_name for r in records] == [LA_LIGA_KEY, PREMIER_LEAGUE_KEY, PREMIER_LEAGUE_KEY]


# ---------------------------------------------------------------- errors, made up


def _assert_safe_error(error: BaseException, position: int, step: str | None = None) -> None:
    text = str(error)
    assert f"entry {position}" in text
    assert SECRET not in text
    assert SECRET not in repr(error)
    assert error.__cause__ is None
    assert error.__context__ is None
    assert isinstance(error, SourceFormatError)
    assert error.source is Source.SCORES365
    if step is not None:
        assert isinstance(error, Scores365FixtureError)
        assert error.step == step
        assert error.position == position


UNKNOWN_STATUSES = [
    pytest.param(2, "Postponed", id="postponed-text"),
    pytest.param(4, "Postponed", id="postponed-in-finished-group"),
    pytest.param(5, "Scheduled", id="unknown-group"),
    pytest.param(2, "scheduled", id="lower-case"),
    pytest.param(2, " Scheduled", id="outer-space"),
    pytest.param(3, "Extra Time", id="extra-time-not-in-samples"),
    pytest.param(3, "Penalty Shootout", id="shootout-not-in-samples"),
    pytest.param(None, "Scheduled", id="group-missing"),
    pytest.param(2, None, id="text-missing"),
    pytest.param(2.0, "Scheduled", id="float-group"),
    pytest.param("2", "Scheduled", id="text-group"),
    pytest.param(2, "", id="empty-text"),
]


@pytest.mark.parametrize(("group", "text"), UNKNOWN_STATUSES)
def test_an_unknown_status_in_a_configured_league_raises_with_the_position(
    group: object, text: object
) -> None:
    changes: dict[str, Any] = {"statusGroup": group, "statusText": text}
    changes = {key: value for key, value in changes.items() if value is not None}
    first = _made_up_game(id=1)
    second = _made_up_game(
        id=2,
        homeCompetitor={"id": 501, "name": SECRET, "score": -1.0},
        **changes,
    )
    if group is None:
        del second["statusGroup"]
    if text is None:
        del second["statusText"]
    with pytest.raises(Scores365FixtureError) as error:
        _parse(first, second)
    _assert_safe_error(error.value, 1, "status")


def test_an_unknown_status_counts_the_position_among_all_games_of_the_list() -> None:
    # The skipped game of another league still takes a position: here the bad game is entry 2.
    games = [
        _made_up_game(id=1, competitionId=999),
        _made_up_game(id=2),
        _made_up_game(id=3, statusText="Postponed"),
    ]
    with pytest.raises(Scores365FixtureError) as error:
        _parse(*games)
    _assert_safe_error(error.value, 2, "status")


def test_the_error_names_no_team_name_or_id_value() -> None:
    game = _made_up_game(
        statusText="Postponed",
        homeCompetitor={"id": 424242, "name": SECRET, "score": -1.0},
    )
    with pytest.raises(Scores365FixtureError) as error:
        _parse(game)
    assert "424242" not in str(error.value)
    _assert_safe_error(error.value, 0, "status")


BAD_KICKOFFS = [
    pytest.param("not a time", id="text"),
    pytest.param("", id="empty"),
    pytest.param("2031-05-06T19:35:00", id="no-offset"),
    pytest.param("2031-05-06T19:35:00Z", id="z"),
    pytest.param("2031-02-30T19:35:00+05:30", id="no-such-day"),
    pytest.param(1795953600, id="number"),
    pytest.param(None, id="null"),
]


@pytest.mark.parametrize("kickoff", BAD_KICKOFFS)
def test_an_unreadable_kickoff_in_a_configured_league_raises_with_the_position(
    kickoff: object,
) -> None:
    game = _made_up_game(
        startTime=kickoff, homeCompetitor={"id": 501, "name": SECRET, "score": -1.0}
    )
    with pytest.raises(SourceFormatError) as error:
        _parse(_made_up_game(id=1), game)
    _assert_safe_error(error.value, 1)
    assert "kickoff" in str(error.value)


def test_a_missing_kickoff_key_raises_with_the_position() -> None:
    game = _made_up_game(homeCompetitor={"id": 501, "name": SECRET, "score": -1.0})
    del game["startTime"]
    with pytest.raises(SourceFormatError) as error:
        _parse(game)
    _assert_safe_error(error.value, 0)


def _without(game: dict[str, Any], *path: str) -> dict[str, Any]:
    target: Any = game
    for key in path[:-1]:
        target = target[key]
    del target[path[-1]]
    return game


MISSING_FIELDS = [
    pytest.param(("competitionId",), "fields", id="competition-id"),
    pytest.param(("homeCompetitor",), "fields", id="home-team"),
    pytest.param(("awayCompetitor",), "fields", id="away-team"),
    pytest.param(("homeCompetitor", "name"), "fields", id="home-name"),
    pytest.param(("awayCompetitor", "name"), "fields", id="away-name"),
    pytest.param(("homeCompetitor", "id"), "fields", id="home-id"),
    pytest.param(("awayCompetitor", "id"), "fields", id="away-id"),
    pytest.param(("homeCompetitor", "score"), "scores", id="home-score"),
    pytest.param(("awayCompetitor", "score"), "scores", id="away-score"),
]


@pytest.mark.parametrize(("path", "step"), MISSING_FIELDS)
def test_a_missing_required_field_in_a_configured_league_raises_with_the_position(
    path: tuple[str, ...], step: str
) -> None:
    secret_game = _made_up_game(
        id=2,
        homeCompetitor={"id": 501, "name": SECRET, "score": -1.0},
        awayCompetitor={"id": 502, "name": SECRET + "2", "score": -1.0},
    )
    with pytest.raises(Scores365FixtureError) as error:
        _parse(_made_up_game(id=1), _without(secret_game, *path))
    _assert_safe_error(error.value, 1, step)


@pytest.mark.parametrize("key", ["homeCompetitor", "awayCompetitor"])
def test_a_competitor_that_is_not_an_object_raises(key: str) -> None:
    with pytest.raises(Scores365FixtureError) as error:
        _parse(_made_up_game(**{key: SECRET}))
    _assert_safe_error(error.value, 0, "fields")


def test_a_game_without_a_competition_id_is_never_dropped_silently() -> None:
    game = _without(_made_up_game(), "competitionId")
    with pytest.raises(Scores365FixtureError):
        _parse(game)


@pytest.mark.parametrize(
    "bad_id", [pytest.param("7", id="text"), pytest.param(7.5, id="float"), pytest.param(None)]
)
def test_a_competition_id_of_another_type_raises(bad_id: object) -> None:
    with pytest.raises(Scores365FixtureError) as error:
        _parse(_made_up_game(competitionId=bad_id))
    _assert_safe_error(error.value, 0, "fields")


BAD_SCORES = [
    pytest.param(2, "Scheduled", 0.5, id="half-a-goal"),
    pytest.param(2, "Scheduled", -2.0, id="below-the-mark"),
    pytest.param(2, "Scheduled", "1", id="text"),
    pytest.param(2, "Scheduled", True, id="bool"),
    pytest.param(4, "Ended", -1.0, id="no-score-mark-in-a-finished-game"),
    pytest.param(3, "1st Half", -1.0, id="no-score-mark-in-a-live-game"),
    pytest.param(3, "Halftime", -1.0, id="no-score-mark-at-half-time"),
    pytest.param(4, "After Penalties", -1.0, id="no-score-mark-after-penalties"),
]


@pytest.mark.parametrize(("group", "text", "score"), BAD_SCORES)
def test_an_unreadable_score_raises_with_the_position(group: int, text: str, score: object) -> None:
    game = _made_up_game(
        statusGroup=group,
        statusText=text,
        homeCompetitor={"id": 501, "name": SECRET, "score": score},
    )
    with pytest.raises(Scores365FixtureError) as error:
        _parse(_made_up_game(id=1), game)
    _assert_safe_error(error.value, 1, "scores")


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_a_score_that_is_not_a_finite_number_raises(literal: str) -> None:
    # json.loads accepts these three words; a made-up raw body is built as text.
    text = (
        '{"games":[{"id":1,"competitionId":7,"startTime":"2031-05-06T19:35:00+05:30",'
        '"statusGroup":4,"statusText":"Ended",'
        f'"homeCompetitor":{{"id":5,"name":"A","score":{literal}}},'
        '"awayCompetitor":{"id":6,"name":"B","score":1.0}}]}'
    )
    with pytest.raises(Scores365FixtureError) as error:
        parse_scores365_fixtures(_response(_made_up_body(raw_text=text)))
    _assert_safe_error(error.value, 0, "scores")


def test_a_huge_whole_score_does_not_crash_the_parser() -> None:
    # 10**400 is a legal JSON integer; it must be handled (here: a record, not an OverflowError).
    text = (
        '{"games":[{"id":1,"competitionId":7,"startTime":"2031-05-06T19:35:00+05:30",'
        '"statusGroup":4,"statusText":"Ended",'
        f'"homeCompetitor":{{"id":5,"name":"A","score":1{"0" * 400}}},'
        '"awayCompetitor":{"id":6,"name":"B","score":1.0}}]}'
    )
    result = parse_scores365_fixtures(_response(_made_up_body(raw_text=text)))
    assert result.records[0].home_score == 10**400


def test_the_no_score_mark_is_accepted_for_not_started_and_cancelled_games_only() -> None:
    for group, text, status in [
        (2, "Scheduled", MatchStatus.NOT_STARTED),
        (4, "Cancelled", MatchStatus.CANCELLED),
    ]:
        record = _parse(_made_up_game(statusGroup=group, statusText=text)).records[0]
        assert record.status is status
        assert (record.home_score, record.away_score) == (None, None)


def test_a_score_of_zero_is_a_zero_and_the_mark_is_never_a_zero() -> None:
    finished = _made_up_game(
        statusGroup=4,
        statusText="Ended",
        homeCompetitor={"id": 501, "name": "Madeup Home", "score": 0.0},
        awayCompetitor={"id": 502, "name": "Madeup Away", "score": 0},
    )
    record = _parse(finished).records[0]
    assert (record.home_score, record.away_score) == (0, 0)
    assert type(record.home_score) is int


def test_the_same_team_on_both_sides_raises_in_the_record_step() -> None:
    game = _made_up_game(
        homeCompetitor={"id": 501, "name": "Same FC", "score": -1.0},
        awayCompetitor={"id": 502, "name": "same fc", "score": -1.0},
    )
    with pytest.raises(Scores365FixtureError) as error:
        _parse(game)
    _assert_safe_error(error.value, 0, "record")
    same_id = _made_up_game(
        homeCompetitor={"id": 501, "name": "One", "score": -1.0},
        awayCompetitor={"id": 501, "name": "Two", "score": -1.0},
    )
    with pytest.raises(Scores365FixtureError) as other:
        _parse(same_id)
    _assert_safe_error(other.value, 0, "record")


def test_a_blank_team_name_is_refused_by_the_record_without_showing_the_name() -> None:
    game = _made_up_game(homeCompetitor={"id": 501, "name": "   ", "score": -1.0})
    with pytest.raises(Scores365FixtureError) as error:
        _parse(game)
    _assert_safe_error(error.value, 0, "record")
    assert "home_team_name" in str(error.value)


def test_a_failing_later_game_stops_the_whole_parse_with_no_partial_result() -> None:
    with pytest.raises(SourceFormatError):
        _parse(_made_up_game(id=1), _made_up_game(id=2, statusText="Postponed"))


def test_the_reader_errors_pass_through_unchanged() -> None:
    for body in (b"", b"[]", b"not json", b'{"nothing": 1}'):
        with pytest.raises(SourceFormatError) as error:
            parse_scores365_fixtures(_response(body))
        assert error.value.source is Source.SCORES365
        assert not isinstance(error.value, Scores365FixtureError)
        assert error.value.__cause__ is None
        assert error.value.__context__ is None


def test_the_entry_error_can_be_pickled_and_copied() -> None:
    with pytest.raises(Scores365FixtureError) as error:
        _parse(_made_up_game(statusText="Postponed"))
    for clone in (pickle.loads(pickle.dumps(error.value)), copy.copy(error.value)):
        assert isinstance(clone, Scores365FixtureError)
        assert (clone.position, clone.step, str(clone)) == (0, "status", str(error.value))


def test_the_error_is_a_value_error_too() -> None:
    with pytest.raises(ValueError):
        _parse(_made_up_game(statusText="Postponed"))


# ---------------------------------------------------------------- made-up field details


def test_text_values_are_kept_as_the_source_writes_them() -> None:
    game = _made_up_game(
        id=4750769,
        homeCompetitor={"id": 1, "name": "Ünïcode Ñ FC", "score": -1.0},
        awayCompetitor={"id": 2, "name": "CAPS & Co.", "score": -1.0},
    )
    record = _parse(game).records[0]
    assert record.match_id == "4750769"
    assert record.home_team_name == "Ünïcode Ñ FC"
    assert record.away_team_name == "CAPS & Co."
    assert record.home_source_team_id == "1"
    assert record.away_source_team_id == "2"


def test_another_offset_in_the_value_is_read_from_the_value() -> None:
    # MADE UP: the conversion reads the offset (step 1), the parser adds no zone of its own.
    game = _made_up_game(startTime="2031-05-06T12:00:00+00:00")
    assert _parse(game).records[0].kickoff == datetime(2031, 5, 6, 12, 0, tzinfo=UTC)


def test_a_made_up_configuration_with_another_league_changes_the_mapping() -> None:
    from dataclasses import replace

    from fanfeed.sources.scores365.request_config import Scores365League

    config = replace(
        SCORES365_REQUEST_CONFIG,
        leagues=(
            Scores365League(league_key=PREMIER_LEAGUE_KEY, competition_id="7"),
            Scores365League(league_key=LA_LIGA_KEY, competition_id="888"),
        ),
    )
    result = parse_scores365_fixtures(
        _response(_made_up_body(_made_up_game(competitionId=11), _made_up_game(competitionId=888))),
        config,
    )
    assert [r.league_name for r in result.records] == [LA_LIGA_KEY]
    assert result.skipped == 1


# ---------------------------------------------------------------- contract, determinism, network


def test_the_same_input_gives_equal_output() -> None:
    raw = _response(_sample(DAY_29_NOV).read_bytes())
    assert parse_scores365_fixtures(raw) == parse_scores365_fixtures(raw)
    other = _response(_sample(DAY_29_NOV).read_bytes())
    assert parse_scores365_fixtures(raw) == parse_scores365_fixtures(other)


def test_the_result_follows_the_contract_for_source_time_and_hash() -> None:
    body = _made_up_body(_made_up_game())
    result = parse_scores365_fixtures(_response(body))
    assert result.source is Source.SCORES365
    assert result.fetched_at == FETCHED_AT  # the time of the response, not the clock
    assert result.fetched_at.tzinfo is not None
    assert result.fetched_at.utcoffset() == timedelta(0)
    assert result.body_sha256 == body_sha256(body)
    assert re.fullmatch(r"[0-9a-f]{64}", result.body_sha256)
    assert result.records[0].fetched_at == FETCHED_AT
    changed = parse_scores365_fixtures(_response(body + b" "))
    assert changed.body_sha256 != result.body_sha256


def test_the_parser_never_touches_the_network() -> None:
    # A real list and a made-up one are parsed while every way to open a socket fails.
    body = _sample(DAY_29_NOV).read_bytes()
    with (
        patch.object(socket, "socket", side_effect=AssertionError("network used")),
        patch.object(socket, "getaddrinfo", side_effect=AssertionError("network used")),
        patch.object(socket, "create_connection", side_effect=AssertionError("network used")),
    ):
        assert len(parse_scores365_fixtures(_response(body)).records) == 10
        assert len(_parse(_made_up_game()).records) == 1


def test_the_parser_does_not_read_the_clock() -> None:
    source = (
        Path(__file__).resolve().parents[2] / "src/fanfeed/sources/scores365/fixtures_parser.py"
    ).read_text(encoding="utf-8")
    for forbidden in ("datetime.now", "utcnow", "time.time", "import time", "date.today"):
        assert forbidden not in source


def test_the_input_bytes_are_not_changed() -> None:
    body = _sample(DAY_07_DEC).read_bytes()
    before = hashlib.sha256(body).hexdigest()
    parse_scores365_fixtures(_response(body))
    assert hashlib.sha256(body).hexdigest() == before


# ---------------------------------------------------------------- time and memory


def test_the_largest_list_parses_fast_and_light() -> None:
    # Loose guard (the measured numbers are in docs/BUILD_LOG.md): the largest sample is
    # 215,977 bytes; the host has 512 MB.
    body = _sample(DAY_29_NOV).read_bytes()
    raw = _response(body)
    tracemalloc.start()
    started = time.perf_counter()
    result = parse_scores365_fixtures(raw)
    seconds = time.perf_counter() - started
    _held, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert len(result.records) == 10
    assert seconds < 2.0
    assert peak < 25 * 1024 * 1024


def test_a_big_made_up_list_stays_linear_in_time() -> None:
    games = [_made_up_game(id=i, competitionId=7 if i % 2 else 3) for i in range(1, 2001)]
    started = time.perf_counter()
    result = _parse(*games)
    assert time.perf_counter() - started < 5.0
    assert len(result.records) == 1000
    assert result.skipped == 1000
    assert math.isfinite(len(result.records))


# ---------------------------------------------------------------- the samples are unchanged


def _hashes() -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SCORES365_SAMPLES.iterdir())
        if path.is_file()
    }


def test_the_real_samples_are_unchanged_by_the_parser() -> None:
    if not SCORES365_SAMPLES.is_dir() or not list(SCORES365_SAMPLES.glob("*.json")):
        pytest.skip("tests/fixtures/scores365 holds no real samples")
    before = _hashes()
    for name in GAMES:
        _parse_real(name)
    assert _hashes() == before
