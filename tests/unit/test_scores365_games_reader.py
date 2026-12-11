"""The 365Scores raw games list reader (A17 step 3): `read_games`, offline.

The real samples are the two DAY lists in tests/fixtures/scores365 (see docs/BUILD_LOG.md,
"What the 365Scores samples show"). No sample lists the games of ONE competition, so there is
nothing to test for that kind. Games are checked by hand: the expected values below were read
from the sample files themselves (not from the reader's output), and the comment of each says
where. Hand-made inputs are MADE UP, are built inside the tests and are never saved as files.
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
from fanfeed.sources.scores365.games_reader import RawGameEntry, RawGames, RawGameTeam, read_games
from fanfeed.sources.scores365.request_config import build_day_url
from tests.unit.conftest import SCORES365_SAMPLES

FIXTURES = SCORES365_SAMPLES.parent
FETCHED_AT = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
SECRET = "SECRET-BODY-TOKEN-4711"

DAY_29_NOV = "live_list_na_20261129-092659.json"  # 58 games, 2026-11-29
DAY_07_DEC = "fixtures_na_20261211-103835.json"  # 51 games, 2026-12-07
# Game counts of the two day lists as counted in A17 step 1 (json.load and Counter).
SAMPLES = {DAY_29_NOV: 58, DAY_07_DEC: 51}
REAL = [pytest.param(name, id=name) for name in SAMPLES]


def _skip_without(name: str) -> Path:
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


def _read(name: str) -> RawGames:
    return read_games(_response(_skip_without(name).read_bytes()))


def _team(
    *,
    id: int,
    name: str,
    score: float,
    is_winner: bool,
    short_name: str | None = None,
    long_name: str | None = None,
    symbolic_name: str | None = None,
    penalty_score: float | None = None,
    red_cards: int | None = None,
) -> RawGameTeam:
    return RawGameTeam(
        id=id,
        name=name,
        short_name=short_name,
        long_name=long_name,
        symbolic_name=symbolic_name,
        score=score,
        is_winner=is_winner,
        penalty_score=penalty_score,
        red_cards=red_cards,
    )


# ---------------------------------------------------------------------------------------------
# Counts: the reader against two independent, simple counts of the raw text.
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", REAL)
def test_real_day_list_entry_count_equals_independent_counts(name: str) -> None:
    text = _skip_without(name).read_text(encoding="utf-8")
    # Method 1: every game object starts with `"sportId":1,"competitionId":`. Method 2: every game
    # object (and nothing else in these lists) has one `"startTime":"` key.
    by_competition_key = len(re.findall(r'"sportId":1,"competitionId":', text))
    by_start_time = text.count('"startTime":"')
    result = _read(name)
    assert len(result.entries) == by_competition_key == by_start_time == SAMPLES[name]
    assert result.skipped_markers == 0


@pytest.mark.parametrize("name", REAL)
def test_entries_come_out_in_source_order_with_positions(name: str) -> None:
    text = _skip_without(name).read_text(encoding="utf-8")
    ids_in_file_order = [
        int(found) for found in re.findall(r'\{"id":(\d+),"sportId":1,"competitionId":', text)
    ]
    result = _read(name)
    assert [entry.position for entry in result.entries] == list(range(SAMPLES[name]))
    assert [entry.game_id for entry in result.entries] == ids_in_file_order
    assert len(set(ids_in_file_order)) == SAMPLES[name]


@pytest.mark.parametrize("name", REAL)
def test_both_day_lists_share_one_layout(name: str) -> None:
    # The first keys are the same and in the same order, and `games` is the last top-level key.
    text = _skip_without(name).read_text(encoding="utf-8")
    assert text.startswith('{"lastUpdateId":')
    assert re.match(
        r'\{"lastUpdateId":\d+,"requestedUpdateId":-1,"ttl":\d+,"summary":\{\},"sports":\[',
        text,
    )
    assert text.count('"games":[') == 1


# ---------------------------------------------------------------------------------------------
# Top-level raw values, as the file writes them (read with plain string search).
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        # Read from the first 90 characters of the file: lastUpdateId, requestedUpdateId, ttl.
        (DAY_29_NOV, AnswerHeader(last_update_id=5843455760, requested_update_id=-1, ttl=5)),
        (DAY_07_DEC, AnswerHeader(last_update_id=5855999659, requested_update_id=-1, ttl=300)),
    ],
    ids=["29-nov", "07-dec"],
)
def test_top_level_values_are_read_as_the_sample_writes_them(
    name: str, expected: AnswerHeader
) -> None:
    head = _skip_without(name).read_text(encoding="utf-8")[:90]
    assert f'"lastUpdateId":{expected.last_update_id},' in head
    assert f'"ttl":{expected.ttl},' in head
    assert _read(name).header == expected


# ---------------------------------------------------------------------------------------------
# Games checked by hand and in full. Each expected value was read from the sample file.
# ---------------------------------------------------------------------------------------------

# live_list_na_20261129-092659.json (games list, 0-based position as in the file):
#  position 10: Real Madrid v Alaves, LaLiga, finished ("Final"), 1-2, Real Madrid 1 red card.
LALIGA_FINISHED_29_NOV = RawGameEntry(
    position=10,
    game_id=4750774,
    competition_id=11,
    competition_display_name="LaLiga",
    season_num=99,
    round_num=14,
    round_name="Round",
    stage_num=1,
    stage_name=None,
    group_num=None,
    group_name=None,
    leg_num=None,
    start_time="2026-11-29T01:30:00+05:30",
    status_group=4,
    status_text="Final",
    short_status_text="Final",
    game_time_and_status_display_type=1,
    game_time=90.0,
    game_time_display="",
    just_ended=False,
    winner=0,
    win_description=None,
    lineups_status=3,
    lineups_status_text="Lineups",
    is_home_away_inverted=False,
    home_away_team_order=0,
    home=_team(
        id=131,
        name="Real Madrid",
        long_name="Real Madrid CF",
        symbolic_name="RMA",
        score=1.0,
        is_winner=False,
        red_cards=1,
    ),
    away=_team(
        id=168,
        name="Alaves",
        long_name="Deportivo Alavés",
        symbolic_name="ALA",
        score=2.0,
        is_winner=True,
        red_cards=0,
    ),
)

#  position 28: Valencia v Osasuna, LaLiga, not started ("Scheduled"), scores -1.0.
LALIGA_SCHEDULED_29_NOV = RawGameEntry(
    position=28,
    game_id=4750772,
    competition_id=11,
    competition_display_name="LaLiga",
    season_num=99,
    round_num=14,
    round_name="Round",
    stage_num=1,
    stage_name=None,
    group_num=None,
    group_name=None,
    leg_num=None,
    start_time="2026-11-29T18:30:00+05:30",
    status_group=2,
    status_text="Scheduled",
    short_status_text="Sched.",
    game_time_and_status_display_type=0,
    game_time=-1.0,
    game_time_display="",
    just_ended=False,
    winner=0,
    win_description=None,
    lineups_status=2,
    lineups_status_text="Probable Lineups",
    is_home_away_inverted=False,
    home_away_team_order=0,
    home=_team(
        id=139,
        name="Valencia",
        long_name="Valencia CF",
        symbolic_name="VAL",
        score=-1.0,
        is_winner=False,
    ),
    away=_team(id=143, name="Osasuna", symbolic_name="OSA", score=-1.0, is_winner=False),
)

#  position 46: Deportivo A Coruña v FC Barcelona, LaLiga, not started.
LALIGA_SCHEDULED_2_29_NOV = RawGameEntry(
    position=46,
    game_id=4750779,
    competition_id=11,
    competition_display_name="LaLiga",
    season_num=99,
    round_num=14,
    round_name="Round",
    stage_num=1,
    stage_name=None,
    group_num=None,
    group_name=None,
    leg_num=None,
    start_time="2026-11-29T20:45:00+05:30",
    status_group=2,
    status_text="Scheduled",
    short_status_text="Sched.",
    game_time_and_status_display_type=0,
    game_time=-1.0,
    game_time_display="",
    just_ended=False,
    winner=0,
    win_description=None,
    lineups_status=2,
    lineups_status_text="Probable Lineups",
    is_home_away_inverted=False,
    home_away_team_order=0,
    home=_team(
        id=148,
        name="Deportivo A Coruña",
        short_name="Deportivo",
        long_name="RC Deportivo de A Coruña",
        symbolic_name="DEP",
        score=-1.0,
        is_winner=False,
    ),
    away=_team(id=132, name="FC Barcelona", symbolic_name="BAR", score=-1.0, is_winner=False),
)

#  position 27: Everton v Liverpool, Premier League (competition 7), not started, with a
#  `winDescription` text.
PL_SCHEDULED_EVERTON = RawGameEntry(
    position=27,
    game_id=4741988,
    competition_id=7,
    competition_display_name="Premier League",
    season_num=132,
    round_num=12,
    round_name="Round",
    stage_num=1,
    stage_name=None,
    group_num=None,
    group_name=None,
    leg_num=None,
    start_time="2026-11-29T17:30:00+05:30",
    status_group=2,
    status_text="Scheduled",
    short_status_text="Sched.",
    game_time_and_status_display_type=0,
    game_time=-1.0,
    game_time_display="",
    just_ended=False,
    winner=0,
    win_description="Merseyside derby",
    lineups_status=2,
    lineups_status_text="Probable Lineups",
    is_home_away_inverted=False,
    home_away_team_order=0,
    home=_team(
        id=107,
        name="Everton",
        long_name="Everton FC",
        symbolic_name="EVE",
        score=-1.0,
        is_winner=False,
    ),
    away=_team(
        id=108,
        name="Liverpool",
        long_name="Liverpool FC",
        symbolic_name="LIV",
        score=-1.0,
        is_winner=False,
    ),
)

#  position 38: Sunderland v Tottenham, Premier League, not started.
PL_SCHEDULED_SUNDERLAND = RawGameEntry(
    position=38,
    game_id=4741982,
    competition_id=7,
    competition_display_name="Premier League",
    season_num=132,
    round_num=12,
    round_name="Round",
    stage_num=1,
    stage_name=None,
    group_num=None,
    group_name=None,
    leg_num=None,
    start_time="2026-11-29T19:35:00+05:30",
    status_group=2,
    status_text="Scheduled",
    short_status_text="Sched.",
    game_time_and_status_display_type=0,
    game_time=-1.0,
    game_time_display="",
    just_ended=False,
    winner=0,
    win_description=None,
    lineups_status=2,
    lineups_status_text="Probable Lineups",
    is_home_away_inverted=False,
    home_away_team_order=0,
    home=_team(
        id=117,
        name="Sunderland",
        long_name="Sunderland AFC",
        symbolic_name="SUN",
        score=-1.0,
        is_winner=False,
    ),
    away=_team(
        id=114,
        name="Tottenham",
        long_name="Tottenham Hotspur FC",
        symbolic_name="TOT",
        score=-1.0,
        is_winner=False,
    ),
)

#  position 53: Arsenal v Manchester City, Premier League, not started (at capture time).
PL_SCHEDULED_ARSENAL = RawGameEntry(
    position=53,
    game_id=4741992,
    competition_id=7,
    competition_display_name="Premier League",
    season_num=132,
    round_num=12,
    round_name="Round",
    stage_num=1,
    stage_name=None,
    group_num=None,
    group_name=None,
    leg_num=None,
    start_time="2026-11-29T22:00:00+05:30",
    status_group=2,
    status_text="Scheduled",
    short_status_text="Sched.",
    game_time_and_status_display_type=0,
    game_time=-1.0,
    game_time_display="",
    just_ended=False,
    winner=0,
    win_description=None,
    lineups_status=2,
    lineups_status_text="Probable Lineups",
    is_home_away_inverted=False,
    home_away_team_order=0,
    home=_team(
        id=104,
        name="Arsenal",
        long_name="Arsenal FC",
        symbolic_name="ARS",
        score=-1.0,
        is_winner=False,
    ),
    away=_team(
        id=110,
        name="Manchester City",
        short_name="Man City",
        long_name="Manchester City FC",
        symbolic_name="MCI",
        score=-1.0,
        is_winner=False,
    ),
)

#  position 14: Taichung v Leopard Cat FC, "Premier League" competition 7298 (NOT ours), LIVE,
#  "2nd Half", 70', 1-1. Position 16: Hong Kong FC v Hong Kong Rangers, competition 5799,
#  "Halftime"/"HT", 45', 0-0. Position 21: Slavia Praha II v Arsenal Česká Lípa, "Division 2"
#  (118), "1st Half", 12', 0-0.
LIVE_SECOND_HALF = RawGameEntry(
    position=14,
    game_id=4858042,
    competition_id=7298,
    competition_display_name="Premier League",
    season_num=18,
    round_num=8,
    round_name="Round",
    stage_num=None,
    stage_name=None,
    group_num=None,
    group_name=None,
    leg_num=None,
    start_time="2026-11-29T13:30:00+05:30",
    status_group=3,
    status_text="2nd Half",
    short_status_text="2nd Half",
    game_time_and_status_display_type=2,
    game_time=70.0,
    game_time_display="70'",
    just_ended=False,
    winner=0,
    win_description=None,
    lineups_status=None,
    lineups_status_text=None,
    is_home_away_inverted=False,
    home_away_team_order=0,
    home=_team(id=61325, name="Taichung", symbolic_name="FUT", score=1.0, is_winner=False),
    away=_team(id=74261, name="Leopard Cat FC", score=1.0, is_winner=False),
)

LIVE_HALFTIME = RawGameEntry(
    position=16,
    game_id=4803335,
    competition_id=5799,
    competition_display_name="Premier League",
    season_num=24,
    round_num=10,
    round_name="Round",
    stage_num=1,
    stage_name=None,
    group_num=None,
    group_name=None,
    leg_num=None,
    start_time="2026-11-29T14:00:00+05:30",
    status_group=3,
    status_text="Halftime",
    short_status_text="HT",
    game_time_and_status_display_type=1,
    game_time=45.0,
    game_time_display="45'",
    just_ended=False,
    winner=0,
    win_description=None,
    lineups_status=None,
    lineups_status_text=None,
    is_home_away_inverted=False,
    home_away_team_order=0,
    home=_team(id=16974, name="Hong Kong FC", symbolic_name="HKF", score=0.0, is_winner=False),
    away=_team(
        id=16957,
        name="Hong Kong Rangers",
        short_name="Bc Rangers",
        symbolic_name="BCR",
        score=0.0,
        is_winner=False,
    ),
)

LIVE_FIRST_HALF = RawGameEntry(
    position=21,
    game_id=4744085,
    competition_id=118,
    competition_display_name="Division 2",
    season_num=26,
    round_num=16,
    round_name="Round",
    stage_num=1,
    stage_name=None,
    group_num=None,
    group_name=None,
    leg_num=None,
    start_time="2026-11-29T14:45:00+05:30",
    status_group=3,
    status_text="1st Half",
    short_status_text="1st Half",
    game_time_and_status_display_type=2,
    game_time=12.0,
    game_time_display="12'",
    just_ended=False,
    winner=0,
    win_description=None,
    lineups_status=None,
    lineups_status_text=None,
    is_home_away_inverted=False,
    home_away_team_order=0,
    home=_team(
        id=66329,
        name="Slavia Praha II",
        long_name="SK Slavia Praha II",
        score=0.0,
        is_winner=False,
    ),
    away=_team(
        id=30886,
        name="Arsenal Česká Lípa",
        short_name="Arsenal Ceská",
        score=0.0,
        is_winner=False,
    ),
)

#  position 0 (the FIRST game of the file): Austria Lustenau v Rapid Vienna, Bundesliga 111.
FIRST_29_NOV = RawGameEntry(
    position=0,
    game_id=4747920,
    competition_id=111,
    competition_display_name="Bundesliga",
    season_num=86,
    round_num=14,
    round_name="Round",
    stage_num=1,
    stage_name=None,
    group_num=None,
    group_name=None,
    leg_num=None,
    start_time="2026-11-29T00:00:00+05:30",
    status_group=4,
    status_text="Final",
    short_status_text="Final",
    game_time_and_status_display_type=1,
    game_time=90.0,
    game_time_display="",
    just_ended=False,
    winner=0,
    win_description=None,
    lineups_status=3,
    lineups_status_text="Lineups",
    is_home_away_inverted=False,
    home_away_team_order=0,
    home=_team(
        id=1753,
        name="Austria Lustenau",
        short_name="SC Austria",
        symbolic_name="ALU",
        score=2.0,
        is_winner=False,
    ),
    away=_team(
        id=1738,
        name="Rapid Vienna",
        short_name="SK Rapid",
        long_name="SK Rapid Vienna",
        symbolic_name="RAP",
        score=3.0,
        is_winner=True,
    ),
)

#  position 57 (the LAST game of the file): KF Egnatia v Af Elbasani, competition 5794.
LAST_29_NOV = RawGameEntry(
    position=57,
    game_id=4770229,
    competition_id=5794,
    competition_display_name="Abissnet Superiore",
    season_num=88,
    round_num=13,
    round_name="Round",
    stage_num=1,
    stage_name=None,
    group_num=None,
    group_name=None,
    leg_num=None,
    start_time="2026-11-29T23:00:00+05:30",
    status_group=2,
    status_text="Scheduled",
    short_status_text="Sched.",
    game_time_and_status_display_type=0,
    game_time=-1.0,
    game_time_display="",
    just_ended=False,
    winner=0,
    win_description=None,
    lineups_status=None,
    lineups_status_text=None,
    is_home_away_inverted=False,
    home_away_team_order=0,
    home=_team(
        id=49773,
        name="KF Egnatia",
        long_name="Egnatia Rrogozhinë",
        symbolic_name="EGN",
        score=-1.0,
        is_winner=False,
    ),
    away=_team(id=77937, name="Af Elbasani", score=-1.0, is_winner=False),
)

#  position 12: Velez Sarsfield v Independiente, "Liga Profesional - Quarter Finals" (72),
#  finished "After Penalties", 1-1, penalties 1-3, a stage and a group number, no round number.
PENALTIES_29_NOV = RawGameEntry(
    position=12,
    game_id=4898845,
    competition_id=72,
    competition_display_name="Liga Profesional - Quarter Finals",
    season_num=228,
    round_num=None,
    round_name="Round",
    stage_num=10,
    stage_name="Quarter Finals",
    group_num=2,
    group_name=None,
    leg_num=None,
    start_time="2026-11-29T04:30:00+05:30",
    status_group=4,
    status_text="After Penalties",
    short_status_text="After Penalties",
    game_time_and_status_display_type=1,
    game_time=128.0,
    game_time_display="",
    just_ended=False,
    winner=0,
    win_description="Independiente has won 1-3 after Penalties",
    lineups_status=3,
    lineups_status_text="Lineups",
    is_home_away_inverted=False,
    home_away_team_order=0,
    home=_team(
        id=872,
        name="Velez Sarsfield",
        symbolic_name="CAVS",
        score=1.0,
        is_winner=False,
        penalty_score=1.0,
    ),
    away=_team(
        id=874,
        name="Independiente",
        symbolic_name="CAI",
        score=1.0,
        is_winner=True,
        penalty_score=3.0,
    ),
)

# fixtures_na_20261211-103835.json (games list):
#  position 8: Atletico Madrid v Real Betis, LaLiga, finished ("Ended"), 5-6.
LALIGA_FINISHED_07_DEC = RawGameEntry(
    position=8,
    game_id=4750769,
    competition_id=11,
    competition_display_name="LaLiga",
    season_num=99,
    round_num=15,
    round_name="Round",
    stage_num=1,
    stage_name=None,
    group_num=None,
    group_name=None,
    leg_num=None,
    start_time="2026-12-07T01:30:00+05:30",
    status_group=4,
    status_text="Ended",
    short_status_text="Ended",
    game_time_and_status_display_type=1,
    game_time=90.0,
    game_time_display="",
    just_ended=False,
    winner=0,
    win_description=None,
    lineups_status=3,
    lineups_status_text="Lineups",
    is_home_away_inverted=False,
    home_away_team_order=0,
    home=_team(
        id=134,
        name="Atletico Madrid",
        short_name="Atl. Madrid",
        long_name="Club Atlético de Madrid",
        symbolic_name="ATM",
        score=5.0,
        is_winner=False,
    ),
    away=_team(
        id=146,
        name="Real Betis",
        short_name="Betis",
        long_name="Real Betis Balompié",
        symbolic_name="BET",
        score=6.0,
        is_winner=True,
    ),
)

#  position 0 (the FIRST game of the file): Beitar Jerusalem v Hapoel Beer Sheva, a "Premier
#  League" with competition id 42 (the Israeli one, NOT ours: our Premier League is id 7).
FIRST_07_DEC = RawGameEntry(
    position=0,
    game_id=4739271,
    competition_id=42,
    competition_display_name="Premier League",
    season_num=89,
    round_num=13,
    round_name="Round",
    stage_num=1,
    stage_name=None,
    group_num=None,
    group_name=None,
    leg_num=None,
    start_time="2026-12-07T00:00:00+05:30",
    status_group=4,
    status_text="Ended",
    short_status_text="Ended",
    game_time_and_status_display_type=1,
    game_time=90.0,
    game_time_display="",
    just_ended=False,
    winner=0,
    win_description=None,
    lineups_status=3,
    lineups_status_text="Lineups",
    is_home_away_inverted=False,
    home_away_team_order=0,
    home=_team(
        id=559,
        name="Beitar Jerusalem",
        long_name="Beitar Jerusalem FC",
        symbolic_name="BEI",
        score=0.0,
        is_winner=False,
    ),
    away=_team(
        id=579,
        name="Hapoel Beer Sheva",
        long_name="Hapoel Be'er Sheva FC",
        symbolic_name="HBS",
        score=2.0,
        is_winner=True,
    ),
)

#  position 50 (the LAST game of the file): Al Sadd v Quwa Al Jawiya, AFC Champions League Elite
#  (623), stage 2, group 1 "West region".
LAST_07_DEC = RawGameEntry(
    position=50,
    game_id=4818353,
    competition_id=623,
    competition_display_name="AFC Champions League Elite",
    season_num=49,
    round_num=6,
    round_name="Round",
    stage_num=2,
    stage_name=None,
    group_num=1,
    group_name="West region",
    leg_num=None,
    start_time="2026-12-07T23:45:00+05:30",
    status_group=4,
    status_text="Ended",
    short_status_text="Ended",
    game_time_and_status_display_type=1,
    game_time=90.0,
    game_time_display="",
    just_ended=False,
    winner=0,
    win_description=None,
    lineups_status=3,
    lineups_status_text="Lineups",
    is_home_away_inverted=False,
    home_away_team_order=0,
    home=_team(id=6992, name="Al Sadd", symbolic_name="SAD", score=6.0, is_winner=True),
    away=_team(id=11283, name="Quwa Al Jawiya", symbolic_name="QUW", score=1.0, is_winner=False),
)

#  position 30: Oita Trinita v Kumamoto, "Club Friendlies" (321), "Cancelled"/"Canc.", scores
#  -1.0, NO `seasonNum`, no round number and no stage number.
CANCELLED_07_DEC = RawGameEntry(
    position=30,
    game_id=4905314,
    competition_id=321,
    competition_display_name="Club Friendlies",
    season_num=None,
    round_num=None,
    round_name="Round",
    stage_num=None,
    stage_name=None,
    group_num=None,
    group_name=None,
    leg_num=None,
    start_time="2026-12-07T07:30:00+05:30",
    status_group=4,
    status_text="Cancelled",
    short_status_text="Canc.",
    game_time_and_status_display_type=1,
    game_time=-1.0,
    game_time_display="",
    just_ended=False,
    winner=0,
    win_description=None,
    lineups_status=None,
    lineups_status_text=None,
    is_home_away_inverted=False,
    home_away_team_order=0,
    home=_team(id=2148, name="Oita Trinita", symbolic_name="TRI", score=-1.0, is_winner=False),
    away=_team(id=2171, name="Kumamoto", symbolic_name="ROS", score=-1.0, is_winner=False),
)

HAND_CHECKED = [
    pytest.param(DAY_29_NOV, LALIGA_FINISHED_29_NOV, id="laliga-finished-real-madrid"),
    pytest.param(DAY_29_NOV, LALIGA_SCHEDULED_29_NOV, id="laliga-scheduled-valencia"),
    pytest.param(DAY_29_NOV, LALIGA_SCHEDULED_2_29_NOV, id="laliga-scheduled-deportivo"),
    pytest.param(DAY_07_DEC, LALIGA_FINISHED_07_DEC, id="laliga-finished-atletico-betis"),
    pytest.param(DAY_29_NOV, PL_SCHEDULED_EVERTON, id="pl-scheduled-everton"),
    pytest.param(DAY_29_NOV, PL_SCHEDULED_SUNDERLAND, id="pl-scheduled-sunderland"),
    pytest.param(DAY_29_NOV, PL_SCHEDULED_ARSENAL, id="pl-scheduled-arsenal"),
    pytest.param(DAY_29_NOV, LIVE_SECOND_HALF, id="live-second-half"),
    pytest.param(DAY_29_NOV, LIVE_HALFTIME, id="live-halftime"),
    pytest.param(DAY_29_NOV, LIVE_FIRST_HALF, id="live-first-half"),
    pytest.param(DAY_29_NOV, FIRST_29_NOV, id="first-of-29-nov"),
    pytest.param(DAY_29_NOV, LAST_29_NOV, id="last-of-29-nov"),
    pytest.param(DAY_29_NOV, PENALTIES_29_NOV, id="after-penalties-29-nov"),
    pytest.param(DAY_07_DEC, FIRST_07_DEC, id="first-of-07-dec"),
    pytest.param(DAY_07_DEC, LAST_07_DEC, id="last-of-07-dec"),
    pytest.param(DAY_07_DEC, CANCELLED_07_DEC, id="cancelled-07-dec"),
]


HAND_CHECKED_ENTRIES = [
    LALIGA_FINISHED_29_NOV,
    LALIGA_SCHEDULED_29_NOV,
    LALIGA_SCHEDULED_2_29_NOV,
    LALIGA_FINISHED_07_DEC,
    PL_SCHEDULED_EVERTON,
    PL_SCHEDULED_SUNDERLAND,
    PL_SCHEDULED_ARSENAL,
    LIVE_SECOND_HALF,
    LIVE_HALFTIME,
    LIVE_FIRST_HALF,
    FIRST_29_NOV,
    LAST_29_NOV,
    PENALTIES_29_NOV,
    FIRST_07_DEC,
    LAST_07_DEC,
    CANCELLED_07_DEC,
]


@pytest.mark.parametrize(("name", "expected"), HAND_CHECKED)
def test_games_checked_by_hand_are_read_in_full(name: str, expected: RawGameEntry) -> None:
    entries = _read(name).entries
    assert entries[expected.position] == expected


def test_the_hand_checked_games_cover_what_the_samples_show() -> None:
    entries = HAND_CHECKED_ENTRIES
    ours: dict[int, set[int]] = {7: set(), 11: set()}  # competition id -> status groups by hand
    for entry in entries:
        if entry.competition_id in ours and entry.status_group is not None:
            ours[entry.competition_id].add(entry.status_group)
    # LaLiga: finished and not started. Premier League (id 7): not started only, because NO sample
    # list holds a finished or a live game of competition 7 (see docs/BUILD_LOG.md, A17 step 3).
    assert ours == {7: {2}, 11: {2, 4}}
    assert {entry.status_group for entry in entries} == {2, 3, 4}  # live ones (3) are others'
    assert sum(1 for entry in entries if entry.competition_id == 11) >= 3
    assert sum(1 for entry in entries if entry.competition_id == 7) >= 3


def test_a_sample_game_without_a_value_keeps_none_not_zero_or_empty() -> None:
    entry = _read(DAY_07_DEC).entries[30]
    assert entry.season_num is None
    assert entry.round_num is None
    assert entry.home is not None
    assert entry.home.short_name is None
    assert entry.home.red_cards is None


def test_a_score_keeps_its_decimal_point_and_the_kickoff_stays_text() -> None:
    entry = _read(DAY_07_DEC).entries[8]
    assert entry.home is not None
    assert isinstance(entry.home.score, float)
    assert isinstance(entry.start_time, str)
    assert isinstance(entry.game_id, int)
    assert not isinstance(entry.game_id, bool)


# ---------------------------------------------------------------------------------------------
# A MADE UP input in the same layout: values stay exactly as given, markers are counted.
# ---------------------------------------------------------------------------------------------

MADE_UP = (
    '{"lastUpdateId":7,"requestedUpdateId":-1,"ttl":12,"summary":{},"games":['
    # A game with odd values: spaces, upper case, leading space in the kickoff, a score without a
    # decimal point, a text where a number is expected (stageNum), an unknown key.
    '{"id":1,"competitionId":900,"competitionDisplayName":" MADE UP League ",'
    '"startTime":" 2026-01-01T10:00:00+00:00","statusGroup":2,"statusText":"  sched ",'
    '"shortStatusText":"S","gameTime":-1,"gameTimeDisplay":"","stageNum":"one","roundNum":3,'
    '"extraKey":"ignored","homeCompetitor":{"id":11,"name":" Home FC ","score":0},'
    '"awayCompetitor":{"id":12,"name":"AWAY","score":-1.0,"isWinner":false}},'
    # A marker: not an object.
    '"a made up marker",'
    # A marker: an object without an id.
    '{"title":"made up title row"},'
    # A marker: an id that is text.
    '{"id":"2","competitionId":901},'
    # A game with almost nothing, no competitors.
    '{"id":2},'
    # A game whose competitor is not an object.
    '{"id":3,"homeCompetitor":"x","awayCompetitor":{"id":31,"redCards":2,"penaltyScore":4}}'
    "]}"
)


def test_a_made_up_list_keeps_every_value_exactly_and_counts_the_markers() -> None:
    result = read_games(_response(MADE_UP.encode("utf-8")))
    assert result.header == AnswerHeader(last_update_id=7, requested_update_id=-1, ttl=12)
    assert result.skipped_markers == 3
    assert [(entry.position, entry.game_id) for entry in result.entries] == [(0, 1), (1, 2), (2, 3)]
    first, second, third = result.entries
    assert first.competition_display_name == " MADE UP League "
    assert first.start_time == " 2026-01-01T10:00:00+00:00"
    assert first.status_text == "  sched "
    assert first.game_time == -1
    assert isinstance(first.game_time, int)
    assert first.stage_num is None  # text where a number is expected: not guessed
    assert first.round_num == 3
    assert first.home == RawGameTeam(
        id=11,
        name=" Home FC ",
        short_name=None,
        long_name=None,
        symbolic_name=None,
        score=0,
        is_winner=None,
        penalty_score=None,
        red_cards=None,
    )
    assert isinstance(first.home.score, int)
    assert first.away is not None
    assert first.away.name == "AWAY"
    assert first.away.score == -1.0
    assert first.away.is_winner is False
    assert second.home is None
    assert second.away is None
    assert second.competition_id is None
    assert third.home is None
    assert third.away is not None
    assert third.away.red_cards == 2
    assert third.away.penalty_score == 4


def test_a_made_up_list_with_no_games_is_understood_and_empty() -> None:
    result = read_games(_response(b'{"lastUpdateId":1,"games":[]}'))
    assert result.entries == ()
    assert result.skipped_markers == 0
    assert result.header == AnswerHeader(last_update_id=1, requested_update_id=None, ttl=None)


# ---------------------------------------------------------------------------------------------
# Structure that is not recognised: SourceFormatError, never holding the body.
# ---------------------------------------------------------------------------------------------

UNRECOGNISED = [
    pytest.param(f"<html>{SECRET}</html>".encode(), id="html"),
    pytest.param(b"", id="empty"),
    pytest.param(f'["{SECRET}"]'.encode(), id="top-level-list"),
    pytest.param(f'"{SECRET}"'.encode(), id="top-level-text"),
    pytest.param(f'{{"lastUpdateId":1,"note":"{SECRET}"}}'.encode(), id="no-games-key"),
    pytest.param(f'{{"games":{{"x":"{SECRET}"}}}}'.encode(), id="games-is-an-object"),
    pytest.param(f'{{"games":"{SECRET}"}}'.encode(), id="games-is-text"),
    pytest.param(b'{"games":[' + b"[" * 100000 + b"]", id="nested-too-deeply"),
    pytest.param(b'{"games":[],"x":"' + SECRET.encode() + b'\xff"}', id="not-utf-8"),
]


@pytest.mark.parametrize("body", UNRECOGNISED)
def test_an_unrecognised_answer_raises_the_changed_format_error_without_the_body(
    body: bytes,
) -> None:
    with pytest.raises(SourceFormatError) as caught:
        read_games(_response(body))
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
        result = read_games(_response(MADE_UP.encode("utf-8")))
    assert len(result.entries) == 3
    assert fetcher.calls == 0


def test_the_results_are_immutable() -> None:
    result = read_games(_response(MADE_UP.encode("utf-8")))
    assert isinstance(result.entries, tuple)
    with pytest.raises(FrozenInstanceError):
        result.skipped_markers = 9  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.entries[0].game_id = 9  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.header.ttl = 9  # type: ignore[misc]


@pytest.mark.parametrize("name", REAL)
def test_reading_twice_gives_equal_results(name: str) -> None:
    response = _response(_skip_without(name).read_bytes())
    assert read_games(response) == read_games(response)


@pytest.mark.parametrize("name", REAL)
async def test_a_real_sample_through_the_replay_fetcher(name: str) -> None:
    _skip_without(name)
    fetcher = ReplayFetcher(FIXTURES, Source.SCORES365, ReplaySelection(file_name=name))
    response = await fetcher.fetch(
        FetchRequest(source=Source.SCORES365, url=build_day_url("2026-11-29"))
    )
    await fetcher.aclose()
    result = read_games(response)
    assert len(result.entries) == SAMPLES[name]
    assert result.skipped_markers == 0


def test_reading_the_real_samples_does_not_change_them() -> None:
    folder = SCORES365_SAMPLES
    if not (folder / DAY_29_NOV).is_file():
        pytest.skip("no real 365Scores samples in tests/fixtures/scores365")

    def digests() -> dict[str, str]:
        return {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.iterdir())
            if path.is_file()
        }

    before = digests()
    for name in SAMPLES:
        read_games(_response((folder / name).read_bytes()))
    assert digests() == before
