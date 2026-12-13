"""365Scores lineup mapping and `parse_scores365_lineups` (A17b step 3). Offline.

REAL samples (tests/fixtures/scores365, read only): the game data of the FINISHED game 4750769
(Atletico Madrid v Real Betis) and of the LIVE game 4741992 (Arsenal v Manchester City). Both
hold the lineups under `game.homeCompetitor.lineups` and `game.awayCompetitor.lineups`. Anything
marked MADE UP is invented test data built inside a test and never saved as a file.

How the independent counts were made: plain `json.loads`, then for each side the members of
`lineups.members` grouped by `status` (1 Starting, 2 Substitute, 3 Missing, 4 Management). They do
not use the readers, the mapping or the parser. The hand-checked entries were read from the raw
sample (file, side and `members` index in each comment), not from the parser's output.
"""

import dataclasses
import hashlib
import json
import socket
import time
import tracemalloc
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import LineupRole, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import LineupEntryRecord
from fanfeed.sources.scores365 import lineups_parser
from fanfeed.sources.scores365.event_side import Scores365SideError
from fanfeed.sources.scores365.game_detail_reader import read_game_detail
from fanfeed.sources.scores365.lineup_mapping import LINEUP_STATUS_ROWS, lookup_lineup_status
from fanfeed.sources.scores365.lineup_reader import read_lineups
from fanfeed.sources.scores365.lineups_parser import Scores365LineupError, parse_scores365_lineups
from tests.unit.conftest import SCORES365_SAMPLES

FETCHED_AT = datetime(2031, 5, 6, 7, 8, 9, tzinfo=UTC)  # MADE UP: proves no clock is read
SECRET = "SECRET-BODY-TOKEN-4711"

FINISHED = "match_detail_finished_20261211-103835.json"
LIVE = "match_detail_live_20261129-164915.json"
ATLETICO = "Atletico Madrid"
BETIS = "Real Betis"
ARSENAL = "Arsenal"
CITY = "Manchester City"
SIDES = ("homeCompetitor", "awayCompetitor")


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


def _real(name: str) -> RawResponse:
    return _response(_sample(name).read_bytes())


def _raw_top(name: str) -> dict[str, Any]:
    top = json.loads(_sample(name).read_bytes())
    assert isinstance(top, dict)
    return top


def _body(top: dict[str, Any]) -> RawResponse:
    return _response(json.dumps(top).encode("utf-8"))


def _members(top: dict[str, Any], side: str) -> list[dict[str, Any]]:
    members = top["game"][side]["lineups"]["members"]
    assert isinstance(members, list)
    return members


def _independent_counts(name: str) -> dict[str, Counter[int]]:
    """Per side, the raw `status` counts of the lineup members (plain json)."""
    top = _raw_top(name)
    return {side: Counter(m["status"] for m in _members(top, side)) for side in SIDES}


def _by_id(result: ParseResult[LineupEntryRecord], player_id: str) -> LineupEntryRecord:
    found = [r for r in result.records if r.source_player_id == player_id]
    assert len(found) == 1
    return found[0]


# ------------------------------------------------------------- mapping table


def test_status_rows_are_immutable_and_unique() -> None:
    assert [row.status_id for row in LINEUP_STATUS_ROWS] == [1, 2, 3, 4]
    row = LINEUP_STATUS_ROWS[0]
    with pytest.raises(dataclasses.FrozenInstanceError):
        row.status_id = 9  # type: ignore[misc]


@pytest.mark.parametrize(
    ("status_id", "status_text", "role"),
    [
        (1, "Starting", LineupRole.STARTER),  # finished home members[0], Jan Oblak
        (2, "Substitute", LineupRole.BENCH),  # finished home members[12], Rodrigo Mendoza
        (3, "Missing", None),  # finished home members[24], Alexander Sorloth
        (4, "Management", None),  # finished home members[25], the coach
    ],
)
def test_one_mapped_value_per_row_from_a_sample(
    status_id: int, status_text: str, role: LineupRole | None
) -> None:
    row = lookup_lineup_status(status_id)
    assert row is not None
    assert (row.status_text, row.role) == (status_text, role)
    top = _raw_top(FINISHED)
    seen = {(m["status"], m["statusText"]) for m in _members(top, "homeCompetitor")}
    assert (status_id, status_text) in seen  # the pair is really in the sample


@pytest.mark.parametrize("status_id", [0, 5, -1, 99])
def test_a_status_no_sample_shows_has_no_row(status_id: int) -> None:
    assert lookup_lineup_status(status_id) is None


# ------------------------------------------------------------- real: counts


@pytest.mark.parametrize(
    ("name", "home", "away", "expected"),
    [
        # Counted by hand from the raw file: starters, bench, missing, coach per side.
        (FINISHED, ATLETICO, BETIS, {"homeCompetitor": (11, 12), "awayCompetitor": (11, 12)}),
        (LIVE, ARSENAL, CITY, {"homeCompetitor": (11, 9), "awayCompetitor": (11, 9)}),
    ],
)
def test_starter_and_bench_counts_equal_an_independent_count(
    name: str, home: str, away: str, expected: dict[str, tuple[int, int]]
) -> None:
    result = parse_scores365_lineups(_real(name))
    names = {"homeCompetitor": home, "awayCompetitor": away}
    counts = _independent_counts(name)
    for side in SIDES:
        mine = Counter(r.role for r in result.records if r.team_name == names[side])
        assert mine[LineupRole.STARTER] == counts[side][1] == expected[side][0] == 11
        assert mine[LineupRole.BENCH] == counts[side][2] == expected[side][1]


@pytest.mark.parametrize("name", [FINISHED, LIVE])
def test_records_plus_skipped_entries_equal_the_readers_entry_count(name: str) -> None:
    result = parse_scores365_lineups(_real(name))
    lineups = read_lineups(_real(name))
    not_entries = result.skipped - lineups.skipped_markers
    assert len(result.records) + not_entries == len(lineups.entries)
    counts = _independent_counts(name)
    missing = sum(c[3] for c in counts.values())
    coaches = sum(c[4] for c in counts.values())
    assert (not_entries, lineups.skipped_markers) == (missing, coaches)
    assert result.skipped == missing + coaches
    assert len(result.warnings) == 1 + missing  # one coach line, one line per missing player


@pytest.mark.parametrize("name", [FINISHED, LIVE])
def test_records_come_in_source_order_with_the_required_fields(name: str) -> None:
    result = parse_scores365_lineups(_real(name))
    top = _raw_top(name)
    expected_ids = [
        str(m["id"]) for side in SIDES for m in _members(top, side) if m["status"] in (1, 2)
    ]
    assert [r.source_player_id for r in result.records] == expected_ids
    for record in result.records:
        assert LineupEntryRecord.model_validate(record.model_dump()) == record
        assert record.shirt_number is not None
        assert record.position in {"Goalkeeper", "Defender", "Midfielder", "Attacker"}
        assert record.match_id == str(top["game"]["id"])
    first_side = {r.team_name for r in result.records[: len(expected_ids) // 2]}
    assert len(first_side) == 1  # the home entries come first


@pytest.mark.parametrize("name", [FINISHED, LIVE])
def test_the_position_vocabulary_is_the_raw_text_and_not_mapped(name: str) -> None:
    result = parse_scores365_lineups(_real(name))
    top = _raw_top(name)
    raw = Counter(
        m["position"]["name"]
        for side in SIDES
        for m in _members(top, side)
        if m["status"] in (1, 2)
    )
    assert Counter(r.position for r in result.records) == raw


# ------------------------------------------------------------- real: hand-checked entries


def _expect(
    result: ParseResult[LineupEntryRecord],
    player_id: str,
    team: str,
    name: str,
    shirt: int,
    position: str,
    role: LineupRole,
) -> None:
    record = _by_id(result, player_id)
    assert (record.team_name, record.player_name, record.shirt_number) == (team, name, shirt)
    assert (record.position, record.role, record.source_player_id) == (position, role, player_id)
    assert record.source is Source.SCORES365
    assert record.fetched_at == FETCHED_AT


def test_hand_checked_entries_of_the_finished_match() -> None:
    result = parse_scores365_lineups(_real(FINISHED))
    match = "4750769"
    assert {r.match_id for r in result.records} == {match}
    # match_detail_finished_20261211-103835.json, homeCompetitor.lineups.members[0]: goalkeeper,
    # the FIRST record of the sample.
    _expect(result, "325326", ATLETICO, "Jan Oblak", 13, "Goalkeeper", LineupRole.STARTER)
    assert result.records[0].source_player_id == "325326"
    # members[5] of the home lineup: a starter, "Attacker".
    _expect(result, "49550597", ATLETICO, "Álex Baena", 10, "Attacker", LineupRole.STARTER)
    # members[12] of the home lineup: a bench player (status 2).
    _expect(result, "67212231", ATLETICO, "Rodrigo Mendoza", 4, "Midfielder", LineupRole.BENCH)
    # awayCompetitor.lineups.members[0]: the other team's goalkeeper.
    _expect(result, "18094605", BETIS, "Álvaro Vallés", 1, "Goalkeeper", LineupRole.STARTER)
    # away members[5]: a starter with no `formation` object (the position is still there).
    _expect(result, "3143139", BETIS, "Marc Roca", 21, "Midfielder", LineupRole.STARTER)
    # away members[22]: the LAST bench player (members[23] and [24] are Missing, [25] the coach),
    # so the LAST record of the sample.
    _expect(result, "30465820", BETIS, "Rodrigo Riquelme", 17, "Attacker", LineupRole.BENCH)
    assert result.records[-1].source_player_id == "30465820"
    assert len(result.records) == 46


def test_hand_checked_entries_of_the_live_match() -> None:
    result = parse_scores365_lineups(_real(LIVE))
    assert {r.match_id for r in result.records} == {"4741992"}
    # match_detail_live_20261129-164915.json, homeCompetitor.lineups.members[0]: goalkeeper,
    # the FIRST record.
    _expect(result, "537419", ARSENAL, "David Raya", 1, "Goalkeeper", LineupRole.STARTER)
    assert result.records[0].source_player_id == "537419"
    # awayCompetitor.lineups.members[3]: a starter of the other team.
    _expect(result, "67820202", CITY, "Abdukodir Khusanov", 45, "Defender", LineupRole.STARTER)
    # home members[19]: a bench player of the home team.
    _expect(result, "3287853", ARSENAL, "Viktor Gyökeres", 14, "Attacker", LineupRole.BENCH)
    # away members[19]: the LAST bench player (members[20] to [21] Missing, [22] the coach), the
    # LAST record.
    _expect(result, "76945914", CITY, "Allan Elias", 37, "Attacker", LineupRole.BENCH)
    assert result.records[-1].source_player_id == "76945914"
    assert len(result.records) == 40


def test_missing_players_and_coaches_are_not_records() -> None:
    result = parse_scores365_lineups(_real(FINISHED))
    ids = {r.source_player_id for r in result.records}
    # finished home members[24] Alexander Sorloth (392549) and away members[24] Iker Losada
    # (35134894) are status 3 "Missing"; they are not lineup entries.
    assert not ids & {"392549", "35134894"}
    # The coach of the live game (status 4, member 82034, Mikel Arteta) is not a record either.
    live_ids = {r.source_player_id for r in parse_scores365_lineups(_real(LIVE)).records}
    assert "82034" not in live_ids


# ------------------------------------------------------------- unrecognised and broken entries


def test_an_unrecognised_status_is_skipped_and_counted_made_up() -> None:
    top = _raw_top(FINISHED)
    members = _members(top, "homeCompetitor")
    members[3]["status"] = 7  # MADE UP: a status no sample shows
    result = parse_scores365_lineups(_body(top))
    baseline = parse_scores365_lineups(_real(FINISHED))
    assert len(result.records) == len(baseline.records) - 1
    assert result.skipped == baseline.skipped + 1
    assert any("unrecognised status (status id 7)" in line for line in result.warnings)
    assert all(SECRET not in line for line in result.warnings)


def test_a_status_text_that_contradicts_the_status_raises_with_the_position() -> None:
    top = _raw_top(FINISHED)
    _members(top, "homeCompetitor")[2]["statusText"] = SECRET  # MADE UP
    with pytest.raises(Scores365LineupError) as caught:
        parse_scores365_lineups(_body(top))
    assert caught.value.position == 2
    assert caught.value.step == "marker"
    assert "entry 2" in str(caught.value)
    assert SECRET not in str(caught.value)
    assert isinstance(caught.value, SourceFormatError)


def test_a_player_without_a_name_raises_with_the_position() -> None:
    top = _raw_top(FINISHED)
    player_id = _members(top, "homeCompetitor")[4]["id"]
    for member in top["game"]["members"]:
        if member.get("id") == player_id:
            del member["name"]
    with pytest.raises(Scores365LineupError) as caught:
        parse_scores365_lineups(_body(top))
    assert (caught.value.position, caught.value.step) == (4, "fields")


def test_a_refused_record_raises_without_the_value() -> None:
    top = _raw_top(FINISHED)
    player_id = _members(top, "awayCompetitor")[1]["id"]
    for member in top["game"]["members"]:
        if member.get("id") == player_id:
            member["jerseyNumber"] = 0  # MADE UP: a shirt number the model refuses
            member["name"] = SECRET
    with pytest.raises(Scores365LineupError) as caught:
        parse_scores365_lineups(_body(top))
    # The reader's position counts the 25 home entries (2 of them Missing, the coach is not an
    # entry), so away members[1] is entry 26.
    assert (caught.value.position, caught.value.step) == (26, "record")
    assert "shirt_number" in str(caught.value)
    assert SECRET not in str(caught.value)
    assert caught.value.__context__ is None


def test_a_side_that_is_neither_home_nor_away_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = _real(FINISHED)
    real = read_lineups(raw)
    bad = dataclasses.replace(real.entries[2], side="middle")  # type: ignore[arg-type]
    broken = dataclasses.replace(real, entries=(*real.entries[:2], bad, *real.entries[3:]))
    monkeypatch.setattr(lineups_parser, "read_lineups", lambda _raw: broken)
    with pytest.raises(Scores365LineupError) as caught:
        parse_scores365_lineups(raw)
    assert (caught.value.position, caught.value.step) == (2, "side")


def test_a_side_that_does_not_match_the_team_id_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = _real(FINISHED)
    real = read_lineups(raw)
    away_id = real.entries[-1].team_id
    bad = dataclasses.replace(real.entries[1], team_id=away_id)  # a "home" entry with the away id
    broken = dataclasses.replace(real, entries=(real.entries[0], bad, *real.entries[2:]))
    monkeypatch.setattr(lineups_parser, "read_lineups", lambda _raw: broken)
    with pytest.raises(Scores365LineupError) as caught:
        parse_scores365_lineups(raw)
    assert (caught.value.position, caught.value.step) == (1, "side")


# ------------------------------------------------------------- team side


def test_given_names_equal_to_the_payload_names_are_accepted() -> None:
    plain = parse_scores365_lineups(_real(FINISHED))
    given = parse_scores365_lineups(_real(FINISHED), home_team_name=ATLETICO, away_team_name=BETIS)
    assert plain.records == given.records


def test_swapped_given_names_disagree_with_the_payload_and_raise_with_the_position() -> None:
    with pytest.raises(Scores365SideError) as caught:
        parse_scores365_lineups(_real(FINISHED), home_team_name=BETIS, away_team_name=ATLETICO)
    assert caught.value.position == 0
    assert BETIS not in str(caught.value)


def test_without_payload_names_the_given_names_are_used_and_swapping_swaps_the_teams() -> None:
    top = _raw_top(FINISHED)
    for side in SIDES:  # MADE UP: a game data whose competitors carry no name
        del top["game"][side]["name"]
    raw = _body(top)
    straight = parse_scores365_lineups(raw, home_team_name="HOME-X", away_team_name="AWAY-Y")
    swapped = parse_scores365_lineups(raw, home_team_name="AWAY-Y", away_team_name="HOME-X")
    assert straight.records[0].team_name == "HOME-X"
    assert straight.records[-1].team_name == "AWAY-Y"
    assert swapped.records[0].team_name == "AWAY-Y"
    assert swapped.records[-1].team_name == "HOME-X"
    with pytest.raises(Scores365SideError):
        parse_scores365_lineups(raw)  # no payload name and no given name


# ------------------------------------------------------------- empty and unpublished (MADE UP)


def test_a_game_without_lineups_gives_an_empty_result_made_up() -> None:
    top = _raw_top(FINISHED)
    for side in SIDES:  # MADE UP: no sample shows an unpublished lineup
        del top["game"][side]["lineups"]
    result = parse_scores365_lineups(_body(top))
    assert result.records == () and result.skipped == 0 and result.warnings == ()
    assert result.source is Source.SCORES365 and result.fetched_at == FETCHED_AT


def test_a_lineup_with_no_members_gives_an_empty_result_made_up() -> None:
    top = _raw_top(LIVE)
    for side in SIDES:
        top["game"][side]["lineups"]["members"] = []
    assert parse_scores365_lineups(_body(top)).is_empty


def test_an_unreadable_structure_raises_the_typed_error_without_the_body() -> None:
    with pytest.raises(SourceFormatError) as caught:
        parse_scores365_lineups(_response(SECRET.encode()))
    assert SECRET not in str(caught.value)


# ------------------------------------------------------------- purity, hash, time, samples


@pytest.mark.parametrize("name", [FINISHED, LIVE])
def test_same_input_same_output_utc_and_body_hash(name: str) -> None:
    raw = _real(name)
    first = parse_scores365_lineups(raw)
    assert first == parse_scores365_lineups(raw)
    assert first.fetched_at == FETCHED_AT and first.fetched_at.utcoffset() is not None
    assert first.body_sha256 == hashlib.sha256(raw.body).hexdigest()
    assert all(r.fetched_at == FETCHED_AT and r.source is Source.SCORES365 for r in first.records)


def test_the_parser_never_touches_the_network() -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the lineups parser reached for the network")

    raw = _real(FINISHED)
    with patch.object(socket, "socket", refuse), patch.object(socket, "create_connection", refuse):
        assert parse_scores365_lineups(raw).records


@pytest.mark.parametrize("name", [FINISHED, LIVE])
def test_the_earlier_readers_still_give_the_same_results(name: str) -> None:
    raw = _real(name)
    parse_scores365_lineups(raw)
    detail = read_game_detail(raw)
    lineups = read_lineups(raw)
    assert read_game_detail(raw) == detail and read_lineups(raw) == lineups
    assert lineups.skipped_markers == 2
    assert len(lineups.entries) == {FINISHED: 50, LIVE: 45}[name]


def test_time_and_memory_of_the_largest_lineup_sample_stay_small() -> None:
    raw = _real(FINISHED)
    parse_scores365_lineups(raw)  # warm-up
    start = time.perf_counter()
    for _ in range(20):
        parse_scores365_lineups(raw)
    per_run = (time.perf_counter() - start) / 20
    tracemalloc.start()
    result = parse_scores365_lineups(raw)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert len(result.records) == 46
    assert per_run < 5.0 and peak < 32 * 1024 * 1024


def test_the_real_samples_are_unchanged_by_the_parse() -> None:
    paths = [_sample(FINISHED), _sample(LIVE)]
    before = [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
    for name in (FINISHED, LIVE):
        parse_scores365_lineups(_real(name))
    assert [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths] == before
