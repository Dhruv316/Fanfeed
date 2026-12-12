"""The 365Scores raw lineup reader (A17 step 4, part 2a): `read_lineups`, offline.

The lineups sit inside the two game data samples in tests/fixtures/scores365 (see
docs/BUILD_LOG.md, "365Scores fallback fields: where they sit"): the FINISHED game 4750769
(Atletico Madrid v Real Betis) and the LIVE game 4741992 (Arsenal v Manchester City). The
expected values below were read by hand from the sample files (not from the reader's output),
and the comment of each says where. Counts are made by an independent simple method: a regular
expression over the raw text, or a plain `json.loads` with a `Counter` in the test. Hand-made
inputs are MADE UP, are built inside the tests and are never saved as files.
"""

import hashlib
import json
import re
import socket
from collections import Counter
from collections.abc import Mapping
from dataclasses import FrozenInstanceError, fields
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.scores365.answer_format import AnswerHeader
from fanfeed.sources.scores365.game_detail_reader import RawGameDetail, read_game_detail
from fanfeed.sources.scores365.lineup_reader import (
    RawLineupEntry,
    RawLineupInjury,
    RawLineups,
    RawLineupSubstitution,
    RawLineupTeam,
    RawYardFormation,
    read_lineups,
)
from fanfeed.sources.scores365.request_config import build_day_url
from tests.unit.conftest import SCORES365_SAMPLES

FIXTURES = SCORES365_SAMPLES.parent
FETCHED_AT = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
SECRET = "SECRET-BODY-TOKEN-4711"

FINISHED = "match_detail_finished_20261211-103835.json"  # game 4750769
LIVE = "match_detail_live_20261129-164915.json"  # game 4741992
# Entries per sample: all lineup members minus the coach of each team.
ENTRY_COUNTS = {FINISHED: 50, LIVE: 45}
REAL = [pytest.param(name, id=name) for name in ENTRY_COUNTS]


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


def _read(name: str) -> RawLineups:
    return read_lineups(_response(_skip_without(name).read_bytes()))


def _entry_of(result: RawLineups, member_id: int) -> RawLineupEntry:
    found = [entry for entry in result.entries if entry.member_id == member_id]
    assert len(found) == 1
    return found[0]


def _members_by_json(name: str, block: str) -> list[dict[str, object]]:
    """The lineup members of one competitor block, read with plain `json.loads` (independent)."""
    game = json.loads(_skip_without(name).read_bytes())["game"]
    members = game[block]["lineups"]["members"]
    assert isinstance(members, list)
    return members


# ---------------------------------------------------------------------------------------------
# Entry counts by an independent method.
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", REAL)
def test_the_entry_count_equals_the_independent_text_count(name: str) -> None:
    text = _skip_without(name).read_text(encoding="utf-8")
    # Every lineup member holds one `"nationalId":` key and nothing else in the file has it
    # (52 in the finished sample, 47 in the live one). The coach of each team ("Management")
    # is the only non-player: its `statusText` marker is found twice in each sample.
    members = len(re.findall(r'"nationalId":', text))
    coaches = len(re.findall(r'"statusText":\s*"Management"', text))
    result = _read(name)
    assert coaches == 2
    assert len(result.entries) == members - coaches == ENTRY_COUNTS[name]
    assert result.skipped_markers == coaches == 2


@pytest.mark.parametrize("name", REAL)
def test_the_status_totals_equal_the_independent_text_counts(name: str) -> None:
    text = _skip_without(name).read_text(encoding="utf-8")
    by_text = {
        status: len(re.findall(rf'"statusText":\s*"{status}"', text))
        for status in ("Starting", "Substitute", "Missing")
    }
    result = _read(name)
    by_reader = Counter(entry.status_text for entry in result.entries)
    assert by_reader == Counter(by_text)


# ---------------------------------------------------------------------------------------------
# Per team: starters and bench, counted independently with json.loads.
# ---------------------------------------------------------------------------------------------

# Observed (read by hand in the samples, then checked against the independent count below):
# every team has 11 starters. Bench: 12 and 12 (finished), 9 and 9 (live). Missing: 2 and 2
# (finished), 3 and 2 (live).
TEAM_COUNTS = {
    (FINISHED, "home"): (11, 12, 2),
    (FINISHED, "away"): (11, 12, 2),
    (LIVE, "home"): (11, 9, 3),
    (LIVE, "away"): (11, 9, 2),
}


@pytest.mark.parametrize(("name", "side"), list(TEAM_COUNTS))
def test_starters_and_bench_per_team_equal_the_independent_count(name: str, side: str) -> None:
    block = "homeCompetitor" if side == "home" else "awayCompetitor"
    statuses = Counter(member["statusText"] for member in _members_by_json(name, block))
    independent = (statuses["Starting"], statuses["Substitute"], statuses["Missing"])
    result = _read(name)
    mine = [entry.status_text for entry in result.entries if entry.side == side]
    reader = (mine.count("Starting"), mine.count("Substitute"), mine.count("Missing"))
    assert reader == independent == TEAM_COUNTS[(name, side)]
    assert reader[0] == 11  # observed, not assumed: 11 starters in every team of the samples
    assert len(mine) == sum(reader)  # no other status value in the samples


@pytest.mark.parametrize("name", REAL)
def test_status_numbers_and_texts_go_together(name: str) -> None:
    pairs = {(entry.status_id, entry.status_text) for entry in _read(name).entries}
    # Observed in samples: 1 "Starting", 2 "Substitute", 3 "Missing" (4 is the skipped coach).
    assert pairs == {(1, "Starting"), (2, "Substitute"), (3, "Missing")}


# ---------------------------------------------------------------------------------------------
# Source order, positions, sides.
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", REAL)
def test_entries_come_out_in_source_order_with_positions_from_zero(name: str) -> None:
    result = _read(name)
    assert [entry.position for entry in result.entries] == list(range(ENTRY_COUNTS[name]))
    # The independent order: the home block's members, then the away block's, in file order,
    # without the coach (status 4).
    expected = [
        member["id"]
        for block in ("homeCompetitor", "awayCompetitor")
        for member in _members_by_json(name, block)
        if member["status"] != 4
    ]
    assert [entry.member_id for entry in result.entries] == expected


@pytest.mark.parametrize("name", REAL)
def test_each_entry_carries_its_team_side_and_team_id(name: str) -> None:
    result = _read(name)
    home = len(
        [m for m in _members_by_json(name, "homeCompetitor") if m["status"] != 4],
    )
    assert [e.side for e in result.entries] == ["home"] * home + ["away"] * (
        ENTRY_COUNTS[name] - home
    )
    # Read by hand: game.homeCompetitor.id and game.awayCompetitor.id of each sample.
    ids = (134, 146) if name == FINISHED else (104, 110)
    for entry in result.entries:
        assert entry.team_id == (ids[0] if entry.side == "home" else ids[1])


@pytest.mark.parametrize("name", REAL)
def test_every_entry_has_a_name_and_a_shirt_number_from_game_members(name: str) -> None:
    for entry in _read(name).entries:
        assert isinstance(entry.name, str)
        assert isinstance(entry.jersey_number, int)
        # Observed: the lineup member's own competitorId is 0 on every member of both samples.
        assert entry.member_competitor_id == 0


# ---------------------------------------------------------------------------------------------
# Team-level and top-level values, read by hand.
# ---------------------------------------------------------------------------------------------


def test_the_finished_team_values_and_header() -> None:
    result = _read(FINISHED)
    # match_detail_finished_20261211-103835.json: game.homeCompetitor.lineups,
    # game.awayCompetitor.lineups, and the top-level keys.
    assert result.game_id == 4750769
    assert result.teams == (
        RawLineupTeam("home", 134, "Confirmed", "4-4-2", True),
        RawLineupTeam("away", 146, "Confirmed", "4-2-3-1", True),
    )
    assert result.header == AnswerHeader(last_update_id=5855999689, requested_update_id=-1, ttl=300)


def test_the_live_team_values_and_header() -> None:
    result = _read(LIVE)
    # match_detail_live_20261129-164915.json: game.homeCompetitor.lineups,
    # game.awayCompetitor.lineups, and the top-level keys.
    assert result.game_id == 4741992
    assert result.teams == (
        RawLineupTeam("home", 104, "Confirmed", "4-2-3-1", True),
        RawLineupTeam("away", 110, "Confirmed", "4-2-3-1", True),
    )
    assert result.header == AnswerHeader(last_update_id=5844034240, requested_update_id=-1, ttl=5)


# ---------------------------------------------------------------------------------------------
# Entries checked by hand and in full. Each was read from the sample file (game.members for the
# name and the shirt number, the lineup member for the rest), not from the reader's output.
# ---------------------------------------------------------------------------------------------


def test_finished_home_goalkeeper_is_the_first_entry() -> None:
    entry = _read(FINISHED).entries[0]
    # match_detail_finished_20261211-103835.json: game.homeCompetitor.lineups.members[0] (the
    # first lineup member of the file) and game.members[] with id 325326.
    assert entry == RawLineupEntry(
        position=0,
        side="home",
        team_id=134,
        member_id=325326,
        member_competitor_id=0,
        name="Jan Oblak",
        short_name="Oblak",
        jersey_number=13,
        athlete_id=5739,
        status_id=1,
        status_text="Starting",
        player_position_id=1,
        player_position_name="Goalkeeper",
        formation_id=1,
        formation_name="Goalkeeper",
        formation_short_name="Goalkeeper",
        yard_formation=RawYardFormation(line=1, field_position=1, field_line=0, field_side=50),
        ranking=4.6,
        substitution=None,
        injury=None,
    )


def test_finished_home_starter() -> None:
    entry = _read(FINISHED).entries[5]
    # match_detail_finished_20261211-103835.json: game.homeCompetitor.lineups.members[5] and
    # game.members[] with id 49550597.
    assert entry == RawLineupEntry(
        position=5,
        side="home",
        team_id=134,
        member_id=49550597,
        member_competitor_id=0,
        name="Álex Baena",
        short_name="Baena",
        jersey_number=10,
        athlete_id=78052,
        status_id=1,
        status_text="Starting",
        player_position_id=4,
        player_position_name="Attacker",
        formation_id=11,
        formation_name="Left Forward",
        formation_short_name="Left Forward",
        yard_formation=RawYardFormation(line=3, field_position=6, field_line=66, field_side=0),
        ranking=6.4,
        substitution=None,
        injury=None,
    )


def test_finished_home_bench_player_who_came_on() -> None:
    entry = _read(FINISHED).entries[12]
    # match_detail_finished_20261211-103835.json: game.homeCompetitor.lineups.members[12] and
    # game.members[] with id 67212231.
    assert entry == RawLineupEntry(
        position=12,
        side="home",
        team_id=134,
        member_id=67212231,
        member_competitor_id=0,
        name="Rodrigo Mendoza",
        short_name="Mendoza",
        jersey_number=4,
        athlete_id=122895,
        status_id=2,
        status_text="Substitute",
        player_position_id=3,
        player_position_name="Midfielder",
        formation_id=8,
        formation_name="Central Midfield",
        formation_short_name="Central Midfield",
        yard_formation=RawYardFormation(
            line=4, field_position=23, field_line=None, field_side=None
        ),
        ranking=5.9,
        substitution=RawLineupSubstitution(
            player_id=47057705, time=56.0, type=1, status=8, event_order=9
        ),
        injury=None,
    )
    assert isinstance(entry.substitution, RawLineupSubstitution)
    assert isinstance(entry.substitution.time, float)


def test_finished_away_goalkeeper() -> None:
    entry = _read(FINISHED).entries[25]
    # match_detail_finished_20261211-103835.json: game.awayCompetitor.lineups.members[0] (the
    # 26th entry: the 25 home entries come first) and game.members[] with id 18094605.
    assert entry == RawLineupEntry(
        position=25,
        side="away",
        team_id=146,
        member_id=18094605,
        member_competitor_id=0,
        name="Álvaro Vallés",
        short_name="Vallés",
        jersey_number=1,
        athlete_id=70183,
        status_id=1,
        status_text="Starting",
        player_position_id=1,
        player_position_name="Goalkeeper",
        formation_id=1,
        formation_name="Goalkeeper",
        formation_short_name="Goalkeeper",
        yard_formation=RawYardFormation(line=1, field_position=1, field_line=0, field_side=50),
        ranking=4.6,
        substitution=None,
        injury=None,
    )


def test_finished_away_starter_without_a_role_object() -> None:
    entry = _read(FINISHED).entries[30]
    # match_detail_finished_20261211-103835.json: game.awayCompetitor.lineups.members[5] and
    # game.members[] with id 3143139. This member has NO `formation` object in the sample.
    assert entry == RawLineupEntry(
        position=30,
        side="away",
        team_id=146,
        member_id=3143139,
        member_competitor_id=0,
        name="Marc Roca",
        short_name="Roca",
        jersey_number=21,
        athlete_id=44842,
        status_id=1,
        status_text="Starting",
        player_position_id=3,
        player_position_name="Midfielder",
        formation_id=None,
        formation_name=None,
        formation_short_name=None,
        yard_formation=RawYardFormation(line=3, field_position=6, field_line=50, field_side=20),
        ranking=6.8,
        substitution=None,
        injury=None,
    )


def test_finished_last_entry_is_a_missing_player_with_an_injury() -> None:
    result = _read(FINISHED)
    entry = result.entries[-1]
    # match_detail_finished_20261211-103835.json: game.awayCompetitor.lineups.members[24] (the
    # last player; members[25] is the coach and is skipped) and game.members[] with id 35134894.
    assert entry == RawLineupEntry(
        position=49,
        side="away",
        team_id=146,
        member_id=35134894,
        member_competitor_id=0,
        name="Iker Losada",
        short_name="Losada",
        jersey_number=14,
        athlete_id=69719,
        status_id=3,
        status_text="Missing",
        player_position_id=3,
        player_position_name="Midfielder",
        formation_id=9,
        formation_name="Attacking Midfield",
        formation_short_name="Attacking Midfield",
        yard_formation=None,
        ranking=None,
        substitution=None,
        injury=RawLineupInjury(
            category_id=3, reason="Contusion", expected_return="Doubtful for the match"
        ),
    )


def test_live_home_goalkeeper_is_the_first_entry() -> None:
    entry = _read(LIVE).entries[0]
    # match_detail_live_20261129-164915.json: game.homeCompetitor.lineups.members[0] and
    # game.members[] with id 537419.
    assert entry == RawLineupEntry(
        position=0,
        side="home",
        team_id=104,
        member_id=537419,
        member_competitor_id=0,
        name="David Raya",
        short_name="Raya",
        jersey_number=1,
        athlete_id=3941,
        status_id=1,
        status_text="Starting",
        player_position_id=1,
        player_position_name="Goalkeeper",
        formation_id=1,
        formation_name="Goalkeeper",
        formation_short_name="Goalkeeper",
        yard_formation=RawYardFormation(line=1, field_position=1, field_line=0, field_side=50),
        ranking=6.5,
        substitution=None,
        injury=None,
    )


def test_live_away_starter() -> None:
    entry = _read(LIVE).entries[26]
    # match_detail_live_20261129-164915.json: game.awayCompetitor.lineups.members[3] (the 27th
    # entry: the 23 home entries come first) and game.members[] with id 67820202.
    assert entry == RawLineupEntry(
        position=26,
        side="away",
        team_id=110,
        member_id=67820202,
        member_competitor_id=0,
        name="Abdukodir Khusanov",
        short_name="Khusanov",
        jersey_number=45,
        athlete_id=132042,
        status_id=1,
        status_text="Starting",
        player_position_id=2,
        player_position_name="Defender",
        formation_id=5,
        formation_name="Centre Back",
        formation_short_name="Centre Back",
        yard_formation=RawYardFormation(line=2, field_position=4, field_line=25, field_side=66),
        ranking=6.8,
        substitution=None,
        injury=None,
    )


def test_live_last_entry() -> None:
    entry = _read(LIVE).entries[-1]
    # match_detail_live_20261129-164915.json: game.awayCompetitor.lineups.members[21] (the last
    # player; members[22] is the coach) and game.members[] with id 13600912.
    assert entry == RawLineupEntry(
        position=44,
        side="away",
        team_id=110,
        member_id=13600912,
        member_competitor_id=0,
        name="Antoine Semenyo",
        short_name="Semenyo",
        jersey_number=42,
        athlete_id=65603,
        status_id=3,
        status_text="Missing",
        player_position_id=4,
        player_position_name="Attacker",
        formation_id=14,
        formation_name="Right Forward",
        formation_short_name="Right Forward",
        yard_formation=None,
        ranking=None,
        substitution=None,
        injury=RawLineupInjury(
            category_id=1, reason="Leg injury", expected_return="Early December 2026"
        ),
    )


# ---------------------------------------------------------------------------------------------
# The same player ids in the lineups and in the events of the finished sample.
# ---------------------------------------------------------------------------------------------

# Read by hand in match_detail_finished_20261211-103835.json, `game.events[n]`:
# (n, playerId, side of competitorId, extraPlayers[0] or None).
# [0] goal, competitorId 134 (home): playerId 64497047, extraPlayers [5533521]
# [6] substitution, 134: playerId 79718 (comes on), extraPlayers [63125761] (goes off)
# [16] yellow card, 146 (away): playerId 158746, no extraPlayers
# [21] goal, 146: playerId 62694855, extraPlayers [6438371]
EVENT_PLAYERS = [
    (0, 64497047, "home", 5533521),
    (6, 79718, "home", 63125761),
    (16, 158746, "away", None),
    (21, 62694855, "away", 6438371),
]


@pytest.mark.parametrize(("n", "player_id", "side", "extra_id"), EVENT_PLAYERS)
def test_event_player_ids_are_lineup_entries_of_the_same_team(
    n: int, player_id: int, side: str, extra_id: int | None
) -> None:
    result = _read(FINISHED)
    assert _entry_of(result, player_id).side == side, f"event {n}"
    if extra_id is not None:
        assert _entry_of(result, extra_id).side == side, f"event {n}"


def test_the_player_status_of_four_event_players() -> None:
    result = _read(FINISHED)
    # Read by hand in the same file: the lineup member of each player. The incoming substitute
    # of event [6] is a "Substitute" (2) and the player who goes off a "Starting" one (1).
    assert _entry_of(result, 79718).status_id == 2
    assert _entry_of(result, 63125761).status_id == 1
    assert _entry_of(result, 64497047).status_id == 1
    assert _entry_of(result, 5533521).status_id == 1


# ---------------------------------------------------------------------------------------------
# Hand-made input (MADE UP), the same layout as the samples.
# ---------------------------------------------------------------------------------------------


def _made_up_body() -> bytes:
    """A MADE UP game: two teams, two or three players each, plus a coach and a stray marker."""

    def member(
        member_id: int, status: int, text: str, pos: int, extra: dict[str, object]
    ) -> dict[str, object]:
        values: dict[str, object] = {
            "status": status,
            "statusText": text,
            "position": {"id": pos, "name": "Made Up Position"},
            "competitorId": 0,
            "id": member_id,
        }
        values.update(extra)
        return values

    game = {
        "id": 900001,
        "homeCompetitor": {
            "id": 7001,
            "lineups": {
                "status": "Made Up Status",
                "formation": "1-2-0",
                "hasFieldPositions": False,
                "members": [
                    member(1, 1, "Starting", 1, {"ranking": 7, "yardFormation": {"line": 1}}),
                    member(2, 2, "Substitute", 3, {"ranking": 5.5}),
                    "stray text marker",
                    member(3, 4, "Management", 0, {}),
                    member(4, 1, "Starting", 2, {}),
                ],
            },
        },
        "awayCompetitor": {
            "id": 7002,
            "lineups": {
                "status": "Probable",
                "formation": "",
                "hasFieldPositions": True,
                "members": [
                    member(5, 2, "Substitute", 4, {"substitution": {"playerId": 6, "time": 61}}),
                    member(6, 1, "Starting", 4, {}),
                    member(7, 3, "Missing", 2, {"injury": {"categoryId": 9, "reason": "  Odd "}}),
                    {"status": 1, "statusText": "no id here"},
                ],
            },
        },
        "members": [
            {"id": 1, "name": "  MADE up One ", "shortName": "One", "jerseyNumber": 99},
            {"id": 2, "name": "Made Two", "jerseyNumber": 2, "athleteId": 22},
            {"id": 4, "name": "Made Four", "shortName": "Four", "jerseyNumber": 4},
            {"id": 5, "name": "Made Five", "jerseyNumber": 5},
            {"id": 6, "name": "Made Six", "jerseyNumber": 6},
            {"id": 7, "name": "Made Seven", "jerseyNumber": 7},
        ],
    }
    answer = {"lastUpdateId": 1, "requestedUpdateId": -1, "ttl": 5, "game": game}
    return json.dumps(answer).encode("utf-8")


def test_made_up_input_values_stay_exactly_as_given_and_markers_are_counted() -> None:
    result = read_lineups(_response(_made_up_body()))
    assert result.game_id == 900001
    assert result.skipped_markers == 3  # the stray text, the coach (status 4), the no-id item
    assert result.header == AnswerHeader(last_update_id=1, requested_update_id=-1, ttl=5)
    assert result.teams == (
        RawLineupTeam("home", 7001, "Made Up Status", "1-2-0", False),
        RawLineupTeam("away", 7002, "Probable", "", True),
    )
    assert [(e.position, e.side, e.member_id, e.status_id) for e in result.entries] == [
        (0, "home", 1, 1),
        (1, "home", 2, 2),
        (2, "home", 4, 1),
        (3, "away", 5, 2),
        (4, "away", 6, 1),
        (5, "away", 7, 3),
    ]
    first, second, third = result.entries[0], result.entries[1], result.entries[2]
    # Not trimmed, not case-changed; the whole number 7 stays an int; no `ranking` stays None.
    assert first.name == "  MADE up One "
    assert first.jersey_number == 99
    assert first.ranking == 7
    assert isinstance(first.ranking, int)
    assert first.yard_formation == RawYardFormation(
        line=1, field_position=None, field_line=None, field_side=None
    )
    assert second.ranking == 5.5
    assert (second.short_name, second.athlete_id) == (None, 22)
    assert third.ranking is None
    assert third.formation_id is None
    away_bench = result.entries[3]
    assert away_bench.substitution == RawLineupSubstitution(
        player_id=6, time=61, type=None, status=None, event_order=None
    )
    assert isinstance(away_bench.substitution.time if away_bench.substitution else None, int)
    assert result.entries[5].injury == RawLineupInjury(
        category_id=9, reason="  Odd ", expected_return=None
    )


def test_a_member_without_a_game_members_entry_keeps_its_lineup_values() -> None:
    # MADE UP: the lineup player 3 below has no entry in `game.members`.
    body = json.dumps(
        {
            "game": {
                "id": 5,
                "homeCompetitor": {
                    "id": 1,
                    "lineups": {"members": [{"id": 3, "status": 1, "statusText": "Starting"}]},
                },
                "members": [],
            }
        }
    ).encode("utf-8")
    entry = read_lineups(_response(body)).entries[0]
    assert (entry.member_id, entry.name, entry.jersey_number, entry.short_name) == (
        3,
        None,
        None,
        None,
    )
    assert entry.status_text == "Starting"


def test_competitors_without_lineups_give_no_entries_and_no_error() -> None:
    # MADE UP. A game whose lineups are not published is NOT OBSERVED in the samples; nothing
    # special is done for it: no team values, no entries, no error. UNVERIFIED for the real site.
    body = b'{"game":{"id":5,"homeCompetitor":{"id":1},"awayCompetitor":{"id":2}}}'
    result = read_lineups(_response(body))
    assert result.teams == ()
    assert result.entries == ()
    assert result.skipped_markers == 0


# ---------------------------------------------------------------------------------------------
# Structures that cannot be recognised at all.
# ---------------------------------------------------------------------------------------------

UNRECOGNISED = [
    pytest.param(f"<html>{SECRET}</html>".encode(), id="html"),
    pytest.param(b"", id="empty"),
    pytest.param(f'["{SECRET}"]'.encode(), id="top-level-list"),
    pytest.param(f'"{SECRET}"'.encode(), id="top-level-text"),
    pytest.param(f'{{"lastUpdateId":1,"note":"{SECRET}"}}'.encode(), id="no-game-key"),
    pytest.param(f'{{"game":["{SECRET}"]}}'.encode(), id="game-is-a-list"),
    pytest.param(f'{{"game":{{"x":"{SECRET}"}}}}'.encode(), id="game-without-id"),
    pytest.param(f'{{"game":{{"id":"{SECRET}"}}}}'.encode(), id="game-id-is-text"),
    pytest.param(f'{{"game":{{"id":1,"note":"{SECRET}"}}}}'.encode(), id="no-competitors"),
    pytest.param(
        f'{{"game":{{"id":1,"homeCompetitor":"{SECRET}","awayCompetitor":[]}}}}'.encode(),
        id="competitors-are-not-objects",
    ),
    pytest.param(b'{"game":{"id":1},"x":"' + SECRET.encode() + b'\xff"}', id="not-utf-8"),
]


@pytest.mark.parametrize("body", UNRECOGNISED)
def test_an_unrecognisable_answer_raises_the_changed_format_error_without_the_body(
    body: bytes,
) -> None:
    with pytest.raises(SourceFormatError) as caught:
        read_lineups(_response(body))
    assert SECRET not in str(caught.value)
    assert SECRET not in repr(caught.value)
    assert caught.value.__context__ is None


# ---------------------------------------------------------------------------------------------
# read_game_detail is unchanged.
# ---------------------------------------------------------------------------------------------


def test_the_game_detail_result_has_no_lineup_fields() -> None:
    assert [f.name for f in fields(RawGameDetail)] == [
        "game",
        "events",
        "header",
        "skipped_markers",
    ]


@pytest.mark.parametrize(("name", "events"), [(FINISHED, 22), (LIVE, 4)])
def test_read_game_detail_still_gives_the_same_result(name: str, events: int) -> None:
    raw = _response(_skip_without(name).read_bytes())
    detail = read_game_detail(raw)
    assert len(detail.events) == events
    assert detail.skipped_markers == 0
    assert detail.game.game_id == (4750769 if name == FINISHED else 4741992)
    # Reading the lineups first or after does not change it.
    before = read_game_detail(raw)
    read_lineups(raw)
    assert read_game_detail(raw) == before == detail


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
        result = read_lineups(_response(_made_up_body()))
    assert len(result.entries) == 6
    assert fetcher.calls == 0


def test_the_results_are_immutable() -> None:
    result = read_lineups(_response(_made_up_body()))
    assert isinstance(result.entries, tuple)
    assert isinstance(result.teams, tuple)
    with pytest.raises(FrozenInstanceError):
        result.skipped_markers = 9  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.entries[0].name = "x"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.teams[0].formation = "x"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.header.ttl = 9  # type: ignore[misc]


@pytest.mark.parametrize("name", REAL)
def test_reading_twice_gives_equal_results(name: str) -> None:
    response = _response(_skip_without(name).read_bytes())
    assert read_lineups(response) == read_lineups(response)


@pytest.mark.parametrize("name", REAL)
async def test_a_real_sample_through_the_replay_fetcher(name: str) -> None:
    _skip_without(name)
    fetcher = ReplayFetcher(FIXTURES, Source.SCORES365, ReplaySelection(file_name=name))
    response = await fetcher.fetch(
        FetchRequest(source=Source.SCORES365, url=build_day_url("2026-11-29"))
    )
    await fetcher.aclose()
    result = read_lineups(response)
    assert len(result.entries) == ENTRY_COUNTS[name]
    assert result.skipped_markers == 2


def test_reading_the_real_samples_does_not_change_them() -> None:
    folder = SCORES365_SAMPLES
    if not (folder / FINISHED).is_file():
        pytest.skip("no real 365Scores samples in tests/fixtures/scores365")

    def digests() -> Mapping[str, str]:
        return {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.iterdir())
            if path.is_file()
        }

    before = digests()
    for name in ENTRY_COUNTS:
        read_lineups(_response((folder / name).read_bytes()))
    assert digests() == before
