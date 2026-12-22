"""Flashscore lineups parser and availability rule (A13d). Offline: no network.

Two kinds of input:
- the REAL samples in tests/fixtures/flashscore (read only; a test is skipped, with a reason, when
  a sample is absent). Counts are checked against counts made by plain text methods on the raw
  file. The hand-checked records were read by the author from the raw files (see the comments);
- JSON that is MADE UP in this file (derived from a real sample in memory or written out, never
  saved under tests/fixtures). It proves how the parser treats odd shapes, not the real site.
"""

import copy
import hashlib
import json
import re
import socket
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import LineupRole, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.lineup_availability import classify_lineup_availability
from fanfeed.sources.flashscore.lineup_mapping import (
    GROUP_ROWS,
    ROLE_ROWS,
    lookup_group,
    lookup_role,
)
from fanfeed.sources.flashscore.lineups_parser import parse_lineups
from fanfeed.sources.flashscore.lineups_reader import read_raw_lineup_entries
from fanfeed.sources.parsing import LineupAvailability, ParseResult, build_result
from fanfeed.sources.records import LineupEntryRecord
from fanfeed.sources.scores365.lineups_parser import parse_scores365_lineups

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
SCORES365 = ROOT / "tests" / "fixtures" / "scores365"
FETCHED_AT = datetime(2026, 12, 20, 21, 0, tzinfo=UTC)

OFFICIAL = "lineups_not_started_20261220-153544.json"  # Arsenal v Manchester Utd, official
FINISHED = "lineups_finished_20261207-105333.json"  # Atletico Madrid v Betis, finished
LIVE = "match_detail_live_20261129-164504.json"  # Arsenal v Manchester City, in play
PREDICTED = "lineups_lineup_unpublished_20261219-151852.json"  # Liverpool v Tottenham, predicted
MISSING_QUERY = "match_detail_live_20261129-164505.json"  # dmpe2: `lineup` without `players`
SAMPLE_NAMES = {
    OFFICIAL: ("Arsenal", "Manchester Utd"),
    FINISHED: ("Atl. Madrid", "Betis"),
    LIVE: ("Arsenal", "Manchester City"),
    PREDICTED: ("Liverpool", "Tottenham"),
    MISSING_QUERY: ("Arsenal", "Manchester City"),
}
OFFICIAL_SAMPLES = (OFFICIAL, FINISHED, LIVE)
# SHA-256 of the real samples this build reads (taken before and after the build).
SAMPLE_HASHES = {
    OFFICIAL: "23cb2382c8bbb99e06505a6ec538d587e0bf43905c88cc8496e0bee7f9d4adb3",
    FINISHED: "86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850",
    LIVE: "f59d787f8e2a9aac5abbdac81d0f5464aac4f54916a2048ad13d01ac50323e11",
    PREDICTED: "d241fcb53235400b29db2416e894eee0beb99f7e9462051aa544a04be215c4ff",
}
MATCH = "byL7b0nn"


def _bytes(name: str) -> bytes:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/flashscore")
    return path.read_bytes()


def _response(body: bytes, status: int = 200, headers: dict[str, str] | None = None) -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/pq_graphql",
        status=status,
        headers={"content-type": "application/json"} if headers is None else headers,
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _parse(raw: RawResponse, names: tuple[str, str]) -> ParseResult[LineupEntryRecord]:
    return parse_lineups(raw, match_id=MATCH, home_team_name=names[0], away_team_name=names[1])


def _parse_sample(name: str) -> ParseResult[LineupEntryRecord]:
    return _parse(_response(_bytes(name)), SAMPLE_NAMES[name])


def _json(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(_bytes(name))
    return loaded


def _parse_json(
    body: dict[str, Any], names: tuple[str, str] = ("Arsenal", "Manchester Utd")
) -> ParseResult[LineupEntryRecord]:
    return _parse(_response(json.dumps(body).encode()), names)


def _participants(body: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = body["data"]["findEventById"]["eventParticipants"]
    return found


def _independent_player_counts(name: str) -> tuple[int, int]:
    """Players per team by a plain text method: every player has exactly one `"number":"` key."""
    text = _bytes(name).decode("utf-8")
    chunks = re.split(r'"__typename":"EventParticipant","id":"', text)[1:3]
    assert len(chunks) == 2
    return chunks[0].count('"number":"'), chunks[1].count('"number":"')


def _independent_group_sizes(name: str, group_type: str) -> list[int]:
    text = _bytes(name).decode("utf-8")
    pattern = rf'"groupType":"{group_type}"[^\]]*?"playerIds":\[([^\]]*)\]'
    return [len(m.split(",")) for m in re.findall(pattern, text)]


def _team_records(
    result: ParseResult[LineupEntryRecord], team: str, role: LineupRole
) -> list[LineupEntryRecord]:
    return [r for r in result.records if r.team_name == team and r.role is role]


# ---------- availability on the real samples ----------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (OFFICIAL, LineupAvailability.OFFICIAL),
        (FINISHED, LineupAvailability.OFFICIAL),
        (LIVE, LineupAvailability.OFFICIAL),
        (PREDICTED, LineupAvailability.PREDICTED),
        (MISSING_QUERY, LineupAvailability.ABSENT),
    ],
)
def test_availability_rule_and_parse_result_on_every_sample(
    name: str, expected: LineupAvailability
) -> None:
    raw = _response(_bytes(name))
    assert classify_lineup_availability(read_raw_lineup_entries(raw)) is expected
    assert _parse_sample(name).availability is expected


def test_predicted_sample_gives_no_records() -> None:
    result = _parse_sample(PREDICTED)
    assert result.availability is LineupAvailability.PREDICTED
    assert result.records == ()
    assert result.is_empty
    # The 22 predicted players and the 2 coaches are counted as left out, never silently dropped.
    assert result.skipped == 22 + 2
    assert any("predicted lineup" in line for line in result.warnings)


# ---------- official samples: counts ----------


@pytest.mark.parametrize("name", OFFICIAL_SAMPLES)
def test_record_counts_per_team_and_role_equal_the_independent_count(name: str) -> None:
    result = _parse_sample(name)
    home, away = SAMPLE_NAMES[name]
    totals = _independent_player_counts(name)
    starters = _independent_group_sizes(name, "STARTERS")
    bench = _independent_group_sizes(name, "SUBSTITUTES")
    assert starters == [11, 11]
    for team, total, n_starters, n_bench in zip((home, away), totals, starters, bench, strict=True):
        assert len(_team_records(result, team, LineupRole.STARTER)) == n_starters == 11
        assert len(_team_records(result, team, LineupRole.BENCH)) == n_bench
        assert n_starters + n_bench == total
    assert len(result.records) == sum(totals)


@pytest.mark.parametrize("name", OFFICIAL_SAMPLES)
def test_records_plus_left_out_entries_equal_the_reader_entry_count(name: str) -> None:
    raw = _response(_bytes(name))
    reading = read_raw_lineup_entries(raw)
    result = _parse_sample(name)
    left_out = result.skipped - reading.skipped_non_players
    assert len(result.records) + left_out == len(reading.entries)
    assert left_out == 0
    assert result.skipped == reading.skipped_non_players == 2  # the two coaches
    # Source order: the record sequence follows the reader's entry sequence.
    assert [r.source_player_id for r in result.records] == [e.player_id for e in reading.entries]


@pytest.mark.parametrize("name", OFFICIAL_SAMPLES)
def test_every_record_is_complete_and_consistent(name: str) -> None:
    result = _parse_sample(name)
    assert result.source is Source.FLASHSCORE and result.fetched_at == FETCHED_AT
    assert result.body_sha256 == hashlib.sha256(_bytes(name)).hexdigest()
    for record in result.records:
        assert record.match_id == MATCH
        assert record.shirt_number is not None and record.source_player_id is not None
        assert record.fetched_at == FETCHED_AT
        # Only goalkeepers have a position (the only position word the source gives).
        assert record.position in (None, "Goalkeeper")
    # One starting goalkeeper per team (A13a, row 0 of the formation).
    for team in SAMPLE_NAMES[name][:2]:
        keepers = [r for r in _team_records(result, team, LineupRole.STARTER) if r.position]
        assert len(keepers) == 1


# ---------- hand-checked records ----------

# Read by the author from lineups_not_started_20261220-153544.json: for each player the
# `listName`, `number`, `id` and `playerRoles` in `eventParticipants[i].lineup.players[k]`, and the
# group (STARTERS = players 0 to 10, SUBSTITUTES = 11 to 19, as the `groups` list says).
# (team, listName, role, number, position, id)
HAND_CHECKED = [
    # home players[0]: the starting goalkeeper, roles only "(G)"
    ("Arsenal", "Raya D.", LineupRole.STARTER, 1, "Goalkeeper", "nkVV0IXb"),
    # home players[1]: an outfield starter, no roles
    ("Arsenal", "White B.", LineupRole.STARTER, 4, None, "pvGdJANj"),
    # home players[3]: a one-word name
    ("Arsenal", "Gabriel", LineupRole.STARTER, 6, None, "tEcnVXMS"),
    # home players[5]: a two-digit shirt number
    ("Arsenal", "Rice D.", LineupRole.STARTER, 41, None, "zkQ8Cm6n"),
    # home players[8]: the captain (roles only "(C)": no position)
    ("Arsenal", "Odegaard M.", LineupRole.STARTER, 8, None, "ID32TGhp"),
    # home players[10]: the last starter
    ("Arsenal", "Havertz K.", LineupRole.STARTER, 29, None, "rH8BZWiI"),
    # home players[11]: the first bench player, a goalkeeper (roles "(G)")
    ("Arsenal", "Arrizabalaga K.", LineupRole.BENCH, 13, "Goalkeeper", "Yq2dyUwN"),
    # home players[19]: the last bench player
    ("Arsenal", "Gyokeres V.", LineupRole.BENCH, 14, None, "zaBZ1xIk"),
    # away players[0]: the starting goalkeeper
    ("Manchester Utd", "Lammens S.", LineupRole.STARTER, 1, "Goalkeeper", "UFssg7X4"),
    # away players[5]: a name without an initial
    ("Manchester Utd", "Andrey Santos", LineupRole.STARTER, 17, None, "vDrVnIrd"),
    # away players[8]: the away captain
    ("Manchester Utd", "Fernandes B.", LineupRole.STARTER, 8, None, "GYvAMDm2"),
    # away players[10]: the last away starter
    ("Manchester Utd", "Rashford M.", LineupRole.STARTER, 9, None, "COnT2Lh0"),
    # away players[11]: the away bench goalkeeper
    ("Manchester Utd", "Darlow K.", LineupRole.BENCH, 12, "Goalkeeper", "tCXYzajG"),
    # away players[19]: the last away bench player
    ("Manchester Utd", "Lacey S.", LineupRole.BENCH, 31, None, "vBZ4SZZQ"),
]


@pytest.mark.parametrize(("team", "name", "role", "number", "position", "player_id"), HAND_CHECKED)
def test_hand_checked_records_of_the_official_lineup(
    team: str, name: str, role: LineupRole, number: int, position: str | None, player_id: str
) -> None:
    result = _parse_sample(OFFICIAL)
    found = [r for r in result.records if r.player_name == name]
    assert len(found) == 1
    record = found[0]
    assert record == LineupEntryRecord(
        source=Source.FLASHSCORE,
        fetched_at=FETCHED_AT,
        match_id=MATCH,
        team_name=team,
        player_name=name,
        role=role,
        shirt_number=number,
        position=position,
        source_player_id=player_id,
    )


def test_the_first_and_last_records_are_in_source_order() -> None:
    result = _parse_sample(OFFICIAL)
    assert [r.player_name for r in result.records[:2]] == ["Raya D.", "White B."]
    assert result.records[19].player_name == "Gyokeres V."  # last of the home block
    assert result.records[20].player_name == "Lammens S."  # first of the away block
    assert result.records[-1].player_name == "Lacey S."


def test_players_who_came_on_are_bench_and_substituted_starters_stay_starters() -> None:
    # Read from lineups_finished_20261207-105333.json: `usedSubstitutions` of Atl. Madrid has
    # "56'" playerId bBHauDIC (Alvarez J., 19) in for Lee Kang-In (YTVIJfxO, 7), and "73'"
    # playerId 6cAIrW5Q (Grimaldo A., 22) in for Martinez D.; both Alvarez and Grimaldo are in
    # the SUBSTITUTES group, Lee Kang-In is in STARTERS. Oblak J. (13) has roles (G) and (C).
    result = _parse_sample(FINISHED)
    by_name = {r.player_name: r for r in result.records if r.team_name == "Atl. Madrid"}
    assert (by_name["Alvarez J."].role, by_name["Alvarez J."].shirt_number) == (
        LineupRole.BENCH,
        19,
    )
    assert by_name["Alvarez J."].source_player_id == "bBHauDIC"
    assert (by_name["Grimaldo A."].role, by_name["Grimaldo A."].shirt_number) == (
        LineupRole.BENCH,
        22,
    )
    assert by_name["Grimaldo A."].source_player_id == "6cAIrW5Q"
    assert by_name["Lee Kang-In"].role is LineupRole.STARTER
    assert by_name["Lee Kang-In"].source_player_id == "YTVIJfxO"
    oblak = by_name["Oblak J."]
    assert (oblak.role, oblak.shirt_number, oblak.position) == (
        LineupRole.STARTER,
        13,
        "Goalkeeper",
    )


# ---------- the mapping tables: one test per row ----------


def test_group_rows_are_exactly_the_observed_ones() -> None:
    assert [(row.group_type, row.role) for row in GROUP_ROWS] == [
        ("STARTERS", LineupRole.STARTER),
        ("SUBSTITUTES", LineupRole.BENCH),
        ("PREDICTED_STARTERS", None),
    ]
    assert lookup_group("SOMETHING_ELSE") is None


def test_role_rows_are_exactly_the_observed_ones() -> None:
    assert [(r.suffix, r.title, r.is_position) for r in ROLE_ROWS] == [
        ("(G)", "Goalkeeper", True),
        ("(C)", "Captain", False),
    ]
    assert lookup_role("(G)", "Goalkeeper") is not None
    assert lookup_role("(G)", "Keeper") is None
    assert lookup_role(None, "Goalkeeper") is None


def test_row_starters_group_gives_starter() -> None:
    # `groupType` "STARTERS" copied from the official sample (players 0 to 10).
    assert _parse_sample(OFFICIAL).records[0].role is LineupRole.STARTER


def test_row_substitutes_group_gives_bench() -> None:
    # `groupType` "SUBSTITUTES" copied from the official sample (players 11 to 19).
    assert _parse_sample(OFFICIAL).records[11].role is LineupRole.BENCH


def test_row_predicted_starters_gives_no_record() -> None:
    # `groupType` "PREDICTED_STARTERS" copied from the predicted sample.
    assert _parse_sample(PREDICTED).records == ()


def test_row_goalkeeper_role_is_the_position() -> None:
    # `{"suffix":"(G)","title":"Goalkeeper"}` copied from the official sample.
    assert _parse_sample(OFFICIAL).records[0].position == "Goalkeeper"


def test_row_captain_role_is_not_a_position() -> None:
    # `{"suffix":"(C)","title":"Captain"}` copied from the official sample (Odegaard M.).
    record = next(r for r in _parse_sample(OFFICIAL).records if r.player_name == "Odegaard M.")
    assert record.position is None


def test_unknown_role_title_keeps_its_raw_text_with_a_warning() -> None:
    body = _json(OFFICIAL)
    player = _participants(body)[0]["lineup"]["players"][1]
    player["playerRoles"] = [{"suffix": "(X)", "title": "Made Up Wing Back"}]
    result = _parse_json(body)
    assert result.records[1].position == "Made Up Wing Back"
    assert any(
        "position 1" in line and "unrecognised player role" in line for line in result.warnings
    )
    assert "Made Up Wing Back" not in " ".join(result.warnings)


def test_captain_and_goalkeeper_together_give_goalkeeper() -> None:
    # Atl. Madrid players[0] has roles (G) then (C); reversed order must give the same position.
    body = _json(FINISHED)
    roles = _participants(body)[0]["lineup"]["players"][0]["playerRoles"]
    assert [r["suffix"] for r in roles] == ["(G)", "(C)"]
    roles.reverse()
    assert _parse_json(body, ("Atl. Madrid", "Betis")).records[0].position == "Goalkeeper"


def test_a_missing_shirt_number_or_roles_key_is_allowed() -> None:
    body = _json(OFFICIAL)
    player = _participants(body)[0]["lineup"]["players"][1]
    del player["number"]
    del player["playerRoles"]
    record = _parse_json(body).records[1]
    assert record.shirt_number is None and record.position is None
    assert record.player_name == "White B."


def test_a_shirt_number_that_is_not_a_whole_number_raises_with_the_position() -> None:
    body = _json(OFFICIAL)
    _participants(body)[0]["lineup"]["players"][2]["number"] = "7x"
    with pytest.raises(SourceFormatError) as caught:
        _parse_json(body)
    assert "position 2" in str(caught.value) and "7x" not in str(caught.value)


def test_a_group_less_player_and_a_two_role_player_raise_with_the_position() -> None:
    body = _json(OFFICIAL)
    block = _participants(body)[0]["lineup"]
    block["groups"][0]["playerIds"].remove(block["players"][3]["id"])
    with pytest.raises(SourceFormatError, match="position 3"):
        _parse_json(body)
    body = _json(OFFICIAL)
    block = _participants(body)[0]["lineup"]
    block["groups"][1]["playerIds"].append(block["players"][4]["id"])
    with pytest.raises(SourceFormatError, match="position 4"):
        _parse_json(body)


def test_an_unknown_group_type_is_never_guessed() -> None:
    body = _json(OFFICIAL)
    block = _participants(body)[0]["lineup"]
    block["groups"][1]["groupType"] = "MADE_UP_GROUP"
    with pytest.raises(SourceFormatError, match="position 11"):
        _parse_json(body)


def test_a_missing_or_blank_player_name_raises_naming_the_position_only() -> None:
    for broken in (None, "  "):
        body = _json(OFFICIAL)
        player = _participants(body)[1]["lineup"]["players"][2]  # entry position 22
        if broken is None:
            del player["listName"]
        else:
            player["listName"] = broken
        with pytest.raises(SourceFormatError) as caught:
            _parse_json(body)
        assert "position 22" in str(caught.value)
        assert "Maguire" not in str(caught.value)


# ---------- team names ----------


def test_both_sides_map_to_the_right_team_name() -> None:
    result = _parse_sample(OFFICIAL)
    assert {r.team_name for r in result.records[:20]} == {"Arsenal"}
    assert {r.team_name for r in result.records[20:]} == {"Manchester Utd"}


def _without_payload_names(body: dict[str, Any]) -> dict[str, Any]:
    for participant in _participants(body):
        del participant["name"]
    return body


def test_swapped_names_give_swapped_team_names() -> None:
    # Made up: the payload names are removed, so only the caller's names decide the team.
    body = _without_payload_names(_json(OFFICIAL))
    straight = _parse_json(body, ("HOME-X", "AWAY-Y"))
    swapped = _parse_json(body, ("AWAY-Y", "HOME-X"))
    assert {r.team_name for r in straight.records[:20]} == {"HOME-X"}
    assert {r.team_name for r in swapped.records[:20]} == {"AWAY-Y"}
    assert {r.team_name for r in swapped.records[20:]} == {"HOME-X"}
    assert [r.player_name for r in straight.records] == [r.player_name for r in swapped.records]


def test_payload_and_parameter_disagreement_raises() -> None:
    raw = _response(_bytes(OFFICIAL))
    with pytest.raises(SourceFormatError, match="position 0") as caught:
        _parse(raw, ("Manchester Utd", "Arsenal"))
    assert "does not match" in str(caught.value)
    with pytest.raises(SourceFormatError, match="position 1"):
        _parse(raw, ("Arsenal", "Chelsea"))


def test_disagreement_raises_for_a_predicted_answer_too() -> None:
    with pytest.raises(SourceFormatError, match="does not match"):
        _parse(_response(_bytes(PREDICTED)), ("Tottenham", "Liverpool"))


def test_an_unknown_side_raises_naming_the_position() -> None:
    body = _json(OFFICIAL)
    _participants(body)[1]["type"]["side"] = "NEUTRAL"
    with pytest.raises(SourceFormatError) as caught:
        _parse_json(body)
    assert "position 20" in str(caught.value) and "NEUTRAL" not in str(caught.value)


def test_blank_names_or_match_id_are_a_caller_error() -> None:
    raw = _response(_bytes(OFFICIAL))
    with pytest.raises(ValueError, match="must not be blank"):
        parse_lineups(raw, match_id=" ", home_team_name="A", away_team_name="B")
    with pytest.raises(ValueError, match="must not be blank"):
        parse_lineups(raw, match_id="m", home_team_name="", away_team_name="B")


# ---------- absent, and shapes that cannot be decided (all made up) ----------


def _absent_body() -> dict[str, Any]:
    """MADE UP: two participants (taken from the official sample) with no lineup key at all."""
    body = _json(OFFICIAL)
    for participant in _participants(body):
        del participant["lineup"]
    return body


def test_made_up_participants_without_a_lineup_key_are_not_a_lineup_answer() -> None:
    # A13d said absent. A13e: two real samples of other queries look like this (team statistics,
    # form and table), so without any lineup key the answer is not a lineup answer: typed error.
    with pytest.raises(SourceFormatError, match="not a lineup answer"):
        _parse_json(_absent_body())


def test_made_up_lineup_block_without_players_is_absent() -> None:
    body = _json(OFFICIAL)
    for participant in _participants(body):
        participant["lineup"] = {"__typename": "Lineup", "coaches": {"players": []}}
    assert _parse_json(body).availability is LineupAvailability.ABSENT
    body = _json(OFFICIAL)
    for participant in _participants(body):
        participant["lineup"]["players"] = []
    assert _parse_json(body).availability is LineupAvailability.ABSENT


def test_made_up_null_lineup_is_absent() -> None:
    body = _json(OFFICIAL)
    for participant in _participants(body):
        participant["lineup"] = None
    assert _parse_json(body).availability is LineupAvailability.ABSENT


def test_empty_answers_are_absent() -> None:
    for raw in (_response(b"", status=204), _response(b"  \n"), _response(b"")):
        result = _parse(raw, ("Arsenal", "Manchester Utd"))
        assert result.availability is LineupAvailability.ABSENT and result.records == ()


def test_no_participants_raises_the_typed_error() -> None:
    body = _json(OFFICIAL)
    body["data"]["findEventById"]["eventParticipants"] = []
    with pytest.raises(SourceFormatError, match="cannot be decided"):
        _parse_json(body)


def test_participants_in_different_states_raise_naming_positions() -> None:
    body = _json(OFFICIAL)
    del _participants(body)[1]["lineup"]
    with pytest.raises(SourceFormatError) as caught:
        _parse_json(body)
    text = str(caught.value)
    assert "cannot be decided" in text and "position 0 is official" in text
    assert "position 1 is absent" in text
    assert "Arsenal" not in text and "Raya" not in text


def test_a_predicted_block_next_to_an_official_one_makes_the_answer_predicted() -> None:
    # Made up: a predicted block grafted on an official participant (a shape no sample shows).
    # A13d let the official block win; A13e reverses it: a predicted marker anywhere means the
    # safest result, not official and no records.
    body = _json(OFFICIAL)
    predicted = _json(PREDICTED)
    first = _participants(body)[0]
    first["predictedLineup"] = copy.deepcopy(_participants(predicted)[0]["predictedLineup"])
    result = _parse_json(body)
    assert result.availability is LineupAvailability.PREDICTED
    assert result.records == ()
    # 2 coaches, the coach of the grafted block, and 40 official and 11 predicted players.
    assert result.skipped == 2 + 1 + 40 + 11
    assert any("predicted lineup" in line for line in result.warnings)


def test_a_body_that_is_not_the_expected_structure_raises() -> None:
    for body in (b"not json", b"[]", b'{"data": {}}', b'{"data":{"findEventById":{}}}'):
        with pytest.raises(SourceFormatError):
            _parse(_response(body), ("A", "B"))
    with pytest.raises(SourceFormatError, match="content type"):
        _parse(_response(_bytes(OFFICIAL), headers={"content-type": "text/html"}), ("A", "B"))


# ---------- purity ----------


def test_the_parser_never_touches_the_network_and_is_deterministic() -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("the parser must not use the network")

    raw = _response(_bytes(OFFICIAL))
    with patch.object(socket, "socket", refuse), patch.object(socket, "create_connection", refuse):
        first = _parse(raw, SAMPLE_NAMES[OFFICIAL])
        second = _parse(raw, SAMPLE_NAMES[OFFICIAL])
    assert first == second
    assert first.records == second.records and first.warnings == second.warnings
    assert first.fetched_at == FETCHED_AT and first.fetched_at.utcoffset() is not None


# ---------- the optional availability field ----------


def test_parse_result_availability_defaults_to_none_and_guards_predicted() -> None:
    record = _parse_sample(OFFICIAL).records[0]
    plain = build_result(_response(b"{}"), [record])
    assert plain.availability is None  # every earlier parser is unchanged
    with pytest.raises(ValueError, match="no records"):
        build_result(_response(b"{}"), [record], availability=LineupAvailability.PREDICTED)
    with pytest.raises(ValueError, match="no records"):
        build_result(_response(b"{}"), [record], availability=LineupAvailability.ABSENT)
    official = build_result(_response(b"{}"), [record], availability=LineupAvailability.OFFICIAL)
    assert official.availability is LineupAvailability.OFFICIAL


# Digest of the 365Scores lineups parser output (records, skipped, warnings, body hash) on its
# two real samples, computed with the build 45 code before this build touched `parsing.py`.
SCORES365_DIGESTS = {
    "match_detail_finished_20261211-103835.json": (
        46,
        "076a62c627566ad741f94eeca6a0172f1daa4e94e3549fb0d506136d8f57cab7",
    ),
    "match_detail_live_20261129-164915.json": (
        40,
        "7204a1deab3896b85d663342f079c43d6822cd9089b23c79b6a5d1356eb269ca",
    ),
}


@pytest.mark.parametrize("name", sorted(SCORES365_DIGESTS))
def test_scores365_lineups_parser_output_is_unchanged(name: str) -> None:
    path = SCORES365 / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/scores365")
    raw = RawResponse(
        source=Source.SCORES365,
        url="https://made-up.invalid/",
        status=200,
        headers={"content-type": "application/json"},
        body=path.read_bytes(),
        fetched_at=datetime(2031, 5, 6, tzinfo=UTC),
        elapsed_ms=0,
    )
    result = parse_scores365_lineups(raw)
    count, digest = SCORES365_DIGESTS[name]
    assert len(result.records) == count
    assert result.availability is None
    shown = (result.records, result.skipped, result.warnings, result.body_sha256)
    assert hashlib.sha256(repr(shown).encode()).hexdigest() == digest


# ---------- the real samples stay as they are ----------


@pytest.mark.parametrize("name", sorted(SAMPLE_HASHES))
def test_the_real_samples_are_unchanged(name: str) -> None:
    before = hashlib.sha256(_bytes(name)).hexdigest()
    _parse_sample(name)
    assert before == hashlib.sha256(_bytes(name)).hexdigest() == SAMPLE_HASHES[name]
