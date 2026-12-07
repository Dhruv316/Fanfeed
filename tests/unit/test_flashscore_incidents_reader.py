"""Flashscore raw incident reader (A13 step 2). Offline: nothing here touches the network.

Two kinds of input:
- the REAL samples in tests/fixtures/flashscore (read only; a test is skipped, with a reason, when
  a sample is absent). Counts are checked against counts made by plain text methods on the raw
  bytes (`bytes.count` and a regular expression), not by the reader's logic. The hand-checked
  incidents were read by the author from the raw sample (see the comment above each group) and
  every expected value is checked against the RAW TEXT of the file, not against the reader;
- JSON that is MADE UP in this file (never saved under tests/fixtures). It proves how the reader
  treats values and markers, and says nothing about the real site.

The raw files write the tick of a minute as the JSON escape `\\u0027` (for example
`"minute":"90+9\\u0027"`); the decoded value is `90+9'`, which is what the tests expect.
"""

import json
import re
import socket
import tracemalloc
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.flashscore.incidents_reader import (
    RawIncidentEntries,
    RawIncidentEntry,
    read_raw_incident_entries,
)
from fanfeed.sources.flashscore.pq_answer import read_lineup_players

SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "flashscore"
# The incident source chosen in docs/BUILD_LOG.md ("A13 step 1"): the `dlie2` answer. Match A is
# finished (41 incidents), match B was in play (1 incident).
FINISHED = "lineups_finished_20261207-105333.json"
LIVE = "match_detail_live_20261129-164504.json"
SAMPLE_NAMES = [pytest.param(FINISHED, id="finished"), pytest.param(LIVE, id="live")]
FETCHED_AT = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
SECRET = "SECRET-BODY-TOKEN-4711"
DATA_TYPENAME = "EventLineupIncidentData"


def _sample_bytes(name: str) -> bytes:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/flashscore")
    return path.read_bytes()


def _response(body: bytes) -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/pq_graphql",
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _read(name: str) -> RawIncidentEntries:
    return read_raw_incident_entries(_response(_sample_bytes(name)))


# ----------------------------------------------------------------------------------------------
# Real samples: counts by independent plain-text methods.
# ----------------------------------------------------------------------------------------------

# The counts of docs/BUILD_LOG.md ("The incident source (evidence)"), made there with grep.
EXPECTED_COUNTS = {FINISHED: 41, LIVE: 1}
# Wrapper kinds of the finished sample, as counted in step 1 (the same grep).
FINISHED_KINDS = {
    "EventIncidentGoal": 11,
    "EventIncidentAssistance": 10,
    "EventIncidentSubstitutionIn": 9,
    "EventIncidentSubstitutionOut": 9,
    "EventIncidentYellowCard": 2,
}


@pytest.mark.parametrize("name", SAMPLE_NAMES)
def test_real_sample_entry_count_equals_independent_counts(name: str) -> None:
    body = _sample_bytes(name)
    result = read_raw_incident_entries(_response(body))
    # Two separate plain counts of the raw bytes: the incident data objects, and the wrapper kind
    # words (the way step 1 counted them).
    data_objects = body.count(b'"__typename":"EventLineupIncidentData"')
    kind_words = len(re.findall(rb'"EventIncident[A-Za-z]*"', body))
    assert data_objects == kind_words == EXPECTED_COUNTS[name]
    assert len(result.entries) == data_objects
    assert result.skipped_markers == 0


def test_real_sample_kinds_equal_independent_kind_counts() -> None:
    body = _sample_bytes(FINISHED)
    result = read_raw_incident_entries(_response(body))
    by_text: dict[str, int] = {}
    for word in re.findall(rb'"(EventIncident[A-Za-z]*)"', body):
        by_text[word.decode("ascii")] = by_text.get(word.decode("ascii"), 0) + 1
    by_reader: dict[str, int] = {}
    for entry in result.entries:
        by_reader[entry.typename] = by_reader.get(entry.typename, 0) + 1
    assert by_text == FINISHED_KINDS
    assert by_reader == FINISHED_KINDS


def test_real_sample_players_found_equal_an_independent_count() -> None:
    # The shared helper (reused by the lineups adapter later) hands out every player: one
    # `"incidents":[` list per player in the raw text. 23 + 23 and 20 + 20.
    for name, players in ((FINISHED, 46), (LIVE, 40)):
        body = _sample_bytes(name)
        slots = read_lineup_players(_response(body))
        assert body.count(b'"incidents":[') == len(slots) == players
        sides = [slot.participant.side for slot in slots]
        assert sides == ["HOME"] * (players // 2) + ["AWAY"] * (players // 2)


@pytest.mark.parametrize("name", SAMPLE_NAMES)
def test_real_sample_entries_come_out_in_source_order(name: str) -> None:
    body = _sample_bytes(name)
    result = read_raw_incident_entries(_response(body))
    assert [entry.position for entry in result.entries] == list(range(len(result.entries)))
    # Source order, checked on the raw text: the place of each incident's own data object
    # (`"incident":{..."id":"..."`, so a link to the id in `linkedIncidents` or the copy in
    # `usedSubstitutions` does not match) grows from entry to entry.
    offsets = []
    for entry in result.entries:
        needle = f'"incident":{{"__typename":"{DATA_TYPENAME}","id":"{entry.id}"'.encode()
        assert body.count(needle) == 1
        offsets.append(body.index(needle))
    assert offsets == sorted(offsets)
    assert len(set(offsets)) == len(offsets)


def test_real_sample_is_not_sorted_by_time() -> None:
    # Observed in step 1: the file is ordered by team and player, not by minute. A reader that
    # sorted would hide that; the first entries of the finished sample show it (6', 73', 31').
    entries = _read(FINISHED).entries
    assert [entry.minute for entry in entries[:3]] == ["6'", "73'", "31'"]


# ----------------------------------------------------------------------------------------------
# Real samples: incidents checked by hand and in full.
# ----------------------------------------------------------------------------------------------


def _escaped_minute(minute: str) -> str:
    # How the raw file writes the tick: as the JSON escape \u0027.
    return minute.replace("'", "\\u0027")


def _raw_text_of(entry: RawIncidentEntry) -> list[str]:
    """The pieces of raw text (as in the sample file) that must exist for an expected entry.

    Written from the expected values only (never from the reader's output). In the sample the
    incident object is `"id":..,"playerId":..,"minute":..,"reasons":[..],"isHidden":..`, followed
    by the wrapper keys, the player is `"id":X,"participantId":X`, and the participant is
    `"id":P,"type":{"__typename":"ParticipantType","side":S}`.
    """
    assert entry.id is not None
    assert entry.player_id is not None
    assert entry.minute is not None
    assert entry.reasons is not None
    reasons = json.dumps(list(entry.reasons), separators=(",", ":"))
    hidden = "true" if entry.is_hidden else "false"
    tail = "}"
    if entry.linked_incidents is not None:
        linked = json.dumps(list(entry.linked_incidents), separators=(",", ":"))
        tail = f'}},"linkedIncidents":{linked}}}'
    elif entry.player_in_id is not None:
        tail = f'}},"playerInId":"{entry.player_in_id}"}}'
    elif entry.player_out_id is not None:
        tail = f'}},"playerOutId":"{entry.player_out_id}"}}'
    incident = (
        f'{{"__typename":"{entry.typename}","incident":{{"__typename":"{DATA_TYPENAME}",'
        f'"id":"{entry.id}","playerId":"{entry.player_id}",'
        f'"minute":"{_escaped_minute(entry.minute)}","reasons":{reasons},'
        f'"isHidden":{hidden}{tail}'
    )
    player = f'"id":"{entry.holder_id}","participantId":"{entry.holder_id}"'
    names = f'"fieldName":"{entry.holder_field_name}","listName":"{entry.holder_list_name}"'
    participant_type = '{"__typename":"ParticipantType","side":"' + str(entry.participant_side)
    side = f'"id":"{entry.participant_id}","type":{participant_type}"}}'
    return [incident, player, names, side]


def _entry(position: int, **values: Any) -> RawIncidentEntry:
    """An expected entry. Keys that a kind of incident does not have stay None."""
    base: dict[str, Any] = {
        "linked_incidents": None,
        "player_in_id": None,
        "player_out_id": None,
        "data_typename": DATA_TYPENAME,
        "reasons": (),
        "is_hidden": False,
    }
    return RawIncidentEntry(position=position, **(base | values))


# Read by hand from lineups_finished_20261207-105333.json (finished match A, Atletico Madrid v
# Betis, 5-6). Where each one sits: `data.findEventById.eventParticipants[i].lineup.players[j]
# .incidents[k]`, with i = 0 for HOME (participant id Kl4IpL2n) and i = 1 for AWAY (652QraXb).
# `position` is the place in the walk (participants, then players, then incidents).
HAND_CHECKED_FINISHED = [
    # FIRST entry of the sample. i=0 (HOME), player j=2 Pubill (id 8EZ7QILP), k=0: a goal at 6'
    # with a linked assist (its own id first, then the assist's id).
    _entry(
        0,
        participant_id="Kl4IpL2n",
        participant_side="HOME",
        holder_id="8EZ7QILP",
        holder_field_name="Pubill",
        holder_list_name="Pubill M.",
        typename="EventIncidentGoal",
        linked_incidents=("tlsZW4uT", "A1hxtrIq"),
        id="tlsZW4uT",
        player_id="8EZ7QILP",
        minute="6'",
    ),
    # The ASSIST of that goal. i=0, player j=10 Lee Kang-In (id YTVIJfxO): hidden (true), the same
    # minute as the goal, the same `linkedIncidents` list as the goal.
    _entry(
        10,
        participant_id="Kl4IpL2n",
        participant_side="HOME",
        holder_id="YTVIJfxO",
        holder_field_name="Lee",
        holder_list_name="Lee Kang-In",
        typename="EventIncidentAssistance",
        linked_incidents=("tlsZW4uT", "A1hxtrIq"),
        id="A1hxtrIq",
        player_id="YTVIJfxO",
        minute="6'",
        is_hidden=True,
    ),
    # A SUBSTITUTION OUT with a reason. i=0, player j=5 Simeone G. (id IJTJu41i), 87': `playerInId`
    # names the incoming player. Reason text `Injury`.
    _entry(
        4,
        participant_id="Kl4IpL2n",
        participant_side="HOME",
        holder_id="IJTJu41i",
        holder_field_name="Simeone",
        holder_list_name="Simeone G.",
        typename="EventIncidentSubstitutionOut",
        player_in_id="rNpy1dNg",
        id="pMu9basf",
        player_id="IJTJu41i",
        minute="87'",
        reasons=("Injury",),
    ),
    # A SUBSTITUTION IN. i=0, player j=13 Grimaldo A. (id 6cAIrW5Q), 73': `playerOutId` names the
    # outgoing player.
    _entry(
        12,
        participant_id="Kl4IpL2n",
        participant_side="HOME",
        holder_id="6cAIrW5Q",
        holder_field_name="Grimaldo",
        holder_list_name="Grimaldo A.",
        typename="EventIncidentSubstitutionIn",
        player_out_id="6JSlzy9n",
        id="MHkOxPt1",
        player_id="6cAIrW5Q",
        minute="73'",
    ),
    # The PENALTY GOAL (the only one in the sample). i=0, same player Grimaldo, 81', reason
    # `Penalty`; its `linkedIncidents` holds an id (GMBAM2sS) that is not an incident of this file.
    _entry(
        13,
        participant_id="Kl4IpL2n",
        participant_side="HOME",
        holder_id="6cAIrW5Q",
        holder_field_name="Grimaldo",
        holder_list_name="Grimaldo A.",
        typename="EventIncidentGoal",
        linked_incidents=("GMBAM2sS", "nw07KFBs"),
        id="nw07KFBs",
        player_id="6cAIrW5Q",
        minute="81'",
        reasons=("Penalty",),
    ),
    # A YELLOW CARD. i=1 (AWAY), player j=2 Bartra M. (id 8K4WA9Gh), 78', reason `Tripping`. A card
    # has no `linkedIncidents`, `playerInId` or `playerOutId`.
    _entry(
        21,
        participant_id="652QraXb",
        participant_side="AWAY",
        holder_id="8K4WA9Gh",
        holder_field_name="Bartra",
        holder_list_name="Bartra M.",
        typename="EventIncidentYellowCard",
        id="U9cFzbRb",
        player_id="8K4WA9Gh",
        minute="78'",
        reasons=("Tripping",),
    ),
    # A GOAL IN ADDED TIME. i=1, player j=9 Ezzalzouli A. (id YRiVcQ3T), minute `90+9'` (written
    # `90+9\u0027` in the raw file), linked to its assist.
    _entry(
        30,
        participant_id="652QraXb",
        participant_side="AWAY",
        holder_id="YRiVcQ3T",
        holder_field_name="Ezzalzouli",
        holder_list_name="Ezzalzouli A.",
        typename="EventIncidentGoal",
        linked_incidents=("v9lAmD23", "CMnIoiXF"),
        id="v9lAmD23",
        player_id="YRiVcQ3T",
        minute="90+9'",
    ),
    # A YELLOW CARD IN ADDED TIME. i=1, player j=16 Ceballos D. (id zPYmze7F), minute `90+5'`.
    _entry(
        36,
        participant_id="652QraXb",
        participant_side="AWAY",
        holder_id="zPYmze7F",
        holder_field_name="Ceballos",
        holder_list_name="Ceballos D.",
        typename="EventIncidentYellowCard",
        id="feemVeTh",
        player_id="zPYmze7F",
        minute="90+5'",
        reasons=("Tripping",),
    ),
    # The LAST entry of the sample. i=1, player j=22 Parrott T. (id K6H9Uptn), a goal at 86'.
    _entry(
        40,
        participant_id="652QraXb",
        participant_side="AWAY",
        holder_id="K6H9Uptn",
        holder_field_name="Parrott",
        holder_list_name="Parrott T.",
        typename="EventIncidentGoal",
        linked_incidents=("vDKLer9M", "xMPQTSK5"),
        id="vDKLer9M",
        player_id="K6H9Uptn",
        minute="86'",
    ),
]

# Read by hand from match_detail_live_20261129-164504.json (match B, Arsenal v Manchester City,
# in play, stage 12): the only incident. i=0 (HOME, participant id z7HrWQ3j), player j=4
# Calafiori R. (id CEwq7x7l), a yellow card at 12', reason `Holding`.
HAND_CHECKED_LIVE = [
    _entry(
        0,
        participant_id="z7HrWQ3j",
        participant_side="HOME",
        holder_id="CEwq7x7l",
        holder_field_name="Calafiori",
        holder_list_name="Calafiori R.",
        typename="EventIncidentYellowCard",
        id="lGaQnU7F",
        player_id="CEwq7x7l",
        minute="12'",
        reasons=("Holding",),
    ),
]


FINISHED_SET = HAND_CHECKED_FINISHED
LIVE_SET = HAND_CHECKED_LIVE


def test_real_finished_sample_hand_checked_incidents_in_full() -> None:
    entries = _read(FINISHED).entries
    assert len(HAND_CHECKED_FINISHED) >= 5
    for expected in HAND_CHECKED_FINISHED:
        assert entries[expected.position] == expected


def test_real_live_sample_hand_checked_incident_in_full() -> None:
    entries = _read(LIVE).entries
    assert entries == tuple(HAND_CHECKED_LIVE)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        *[pytest.param(FINISHED, item, id=f"finished-{item.position}") for item in FINISHED_SET],
        *[pytest.param(LIVE, item, id=f"live-{item.position}") for item in LIVE_SET],
    ],
)
def test_hand_written_expected_values_are_in_the_raw_text(
    name: str, expected: RawIncidentEntry
) -> None:
    # The expected values above were typed from the sample. This proves it from the raw bytes,
    # without the reader: each piece of text built from the expected values is in the file.
    body = _sample_bytes(name).decode("utf-8")
    incident, player, names, side = _raw_text_of(expected)
    assert body.count(incident) == 1
    assert body.count(player) == 1
    assert body.count(names) >= 1
    assert body.count(side) == 1
    # And the incident really sits inside that player: the player's id comes before the
    # incident, and no other player starts in between.
    start = body.index(player)
    at = body.index(incident)
    assert start < at
    assert body.count('"participantId":', start + len(player), at) == 0


def test_hand_checked_set_covers_the_required_kinds_and_both_ends() -> None:
    kinds = {item.typename for item in HAND_CHECKED_FINISHED}
    assert {"EventIncidentGoal", "EventIncidentAssistance", "EventIncidentYellowCard"} <= kinds
    assert {"EventIncidentSubstitutionIn", "EventIncidentSubstitutionOut"} <= kinds
    assert any(item.minute is not None and "+" in item.minute for item in HAND_CHECKED_FINISHED)
    assert any(item.reasons == ("Penalty",) for item in HAND_CHECKED_FINISHED)
    positions = {item.position for item in HAND_CHECKED_FINISHED}
    assert 0 in positions
    assert 40 in positions  # the last of the 41 entries


def test_real_samples_hold_no_own_goal_or_red_card() -> None:
    # Observed in step 1: no sample holds an own goal, a red card, a second yellow card or a
    # missed penalty, so the reader has nothing hand-checked for them (their incident names are
    # UNVERIFIED). The reader keeps any wrapper name as text; it does not know the kinds.
    for name in (FINISHED, LIVE):
        kinds = {entry.typename for entry in _read(name).entries}
        assert not {word for word in kinds if "Own" in word or "Red" in word}


def test_real_sample_entries_are_immutable_and_use_tuples() -> None:
    result = _read(FINISHED)
    assert isinstance(result.entries, tuple)
    entry = result.entries[0]
    assert isinstance(entry.reasons, tuple)
    assert isinstance(entry.linked_incidents, tuple)
    with pytest.raises(FrozenInstanceError):
        entry.minute = "7'"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.skipped_markers = 5  # type: ignore[misc]


def test_real_sample_reading_is_repeatable() -> None:
    body = _sample_bytes(FINISHED)
    first = read_raw_incident_entries(_response(body))
    second = read_raw_incident_entries(_response(body))
    assert first == second


def test_real_sample_reading_stays_small() -> None:
    # Measured in this build: about 0.3 MiB traced peak for the finished sample (68 KB). The limit
    # is far above that, so only a reader that copied the answer many times would trip it.
    body = _sample_bytes(FINISHED)
    raw = _response(body)
    tracemalloc.start()
    try:
        read_raw_incident_entries(raw)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 10 * 1024 * 1024


# ----------------------------------------------------------------------------------------------
# MADE UP input (never a real sample, proves nothing about the site).
# ----------------------------------------------------------------------------------------------


def _made_up_answer(participants: list[Any]) -> bytes:
    """MADE UP: an answer in the layout of the `dlie2` sample, with the given participants."""
    answer = {"data": {"findEventById": {"eventParticipants": participants}}}
    return json.dumps(answer).encode("utf-8")


def _made_up_participant(side: str, players: list[Any]) -> dict[str, Any]:
    return {
        "id": f"made-up-{side}",
        "type": {"side": side},
        "lineup": {"players": players},
    }


def _made_up_player(player_id: str, incidents: list[Any] | None) -> dict[str, Any]:
    player: dict[str, Any] = {"id": player_id, "fieldName": "Field", "listName": "List N."}
    if incidents is not None:
        player["incidents"] = incidents
    return player


def _made_up_incident(kind: str, incident_id: str, minute: str, **wrapper: Any) -> dict[str, Any]:
    return {
        "__typename": kind,
        "incident": {
            "__typename": "MadeUpData",
            "id": incident_id,
            "playerId": "p-" + incident_id,
            "minute": minute,
            "reasons": ["  Odd Reason "],
            "isHidden": False,
        },
        **wrapper,
    }


def test_made_up_values_stay_exactly_as_given_and_markers_are_counted() -> None:
    marker_object = {"__typename": "MadeUpMarker", "note": "not an incident"}
    home = _made_up_participant(
        "HOME",
        [
            _made_up_player(
                "h1",
                [
                    _made_up_incident(
                        "eventincidentGOAL", "i-1", " 90+1' ", linkedIncidents=["i-1"]
                    ),
                    marker_object,
                    _made_up_incident("EventIncidentSubstitutionOut", "i-2", "ß’", playerInId="x"),
                ],
            ),
            _made_up_player("h2", []),
        ],
    )
    away = _made_up_participant(
        "AWAY",
        [_made_up_player("a1", [7, _made_up_incident("EventIncidentYellowCard", "i-3", "5'")])],
    )
    result = read_raw_incident_entries(_response(_made_up_answer([home, away])))
    assert result.skipped_markers == 2  # the marker object and the number 7
    assert [entry.position for entry in result.entries] == [0, 1, 2]
    first, second, third = result.entries
    # No trimming, no case change, no mapping: text exactly as given.
    assert first.typename == "eventincidentGOAL"
    assert first.minute == " 90+1' "
    assert first.reasons == ("  Odd Reason ",)
    assert first.linked_incidents == ("i-1",)
    assert first.data_typename == "MadeUpData"
    assert (first.participant_id, first.participant_side) == ("made-up-HOME", "HOME")
    assert (first.holder_id, first.holder_field_name, first.holder_list_name) == (
        "h1",
        "Field",
        "List N.",
    )
    assert second.minute == "ß’"
    assert second.player_in_id == "x"
    assert second.linked_incidents is None
    assert third.typename == "EventIncidentYellowCard"
    assert third.participant_side == "AWAY"
    assert third.holder_id == "a1"
    assert third.player_id == "p-i-3"
    assert third.is_hidden is False


def test_made_up_missing_keys_are_none_not_empty_and_extra_keys_are_ignored() -> None:
    incident = {"__typename": "EventIncidentGoal", "incident": {"id": "only-id"}, "extra": 1}
    body = _made_up_answer([_made_up_participant("HOME", [_made_up_player("h1", [incident])])])
    (entry,) = read_raw_incident_entries(_response(body)).entries
    assert entry.id == "only-id"
    assert entry.minute is None
    assert entry.reasons is None
    assert entry.is_hidden is None
    assert entry.player_id is None
    assert entry.data_typename is None
    assert entry.linked_incidents is None


def test_made_up_value_of_another_type_gives_none_for_now() -> None:
    # A13c will tell "missing" from "wrong type"; until then both are None (see the module text).
    incident = _made_up_incident("EventIncidentGoal", "i-1", "5'")
    incident["incident"]["minute"] = 45
    incident["incident"]["isHidden"] = "false"
    incident["incident"]["reasons"] = ["ok", 3]
    body = _made_up_answer([_made_up_participant("HOME", [_made_up_player("h1", [incident])])])
    (entry,) = read_raw_incident_entries(_response(body)).entries
    assert entry.minute is None
    assert entry.is_hidden is None
    assert entry.reasons is None
    assert entry.id == "i-1"


def test_made_up_answers_without_incidents_give_an_empty_result() -> None:
    no_lineup = {"id": "made-up-HOME", "type": {"side": "HOME"}, "lineup": None}
    players_without_list = _made_up_participant("AWAY", [_made_up_player("a1", None), "text"])
    for participants in ([], [no_lineup], [players_without_list]):
        result = read_raw_incident_entries(_response(_made_up_answer(participants)))
        assert result == RawIncidentEntries(entries=(), skipped_markers=0)


MADE_UP_BAD_BODIES = [
    pytest.param(b"", id="empty"),
    pytest.param(f"this is not json {SECRET}".encode(), id="not-json"),
    pytest.param(b"\xff\xfe" + SECRET.encode(), id="not-utf8"),
    pytest.param(b"[" * 200_000, id="nested-too-deeply"),
    pytest.param(f'["{SECRET}"]'.encode(), id="list-at-top"),
    pytest.param(f'"{SECRET}"'.encode(), id="text-at-top"),
    pytest.param(f'{{"errors":[{{"message":"{SECRET}"}}]}}'.encode(), id="error-object"),
    pytest.param(f'{{"data":{{"other":"{SECRET}"}}}}'.encode(), id="no-event"),
    pytest.param(b'{"data":{"findEventById":null}}', id="event-is-null"),
    pytest.param(
        f'{{"data":{{"findEventById":{{"x":"{SECRET}"}}}}}}'.encode(), id="no-participants"
    ),
    pytest.param(
        f'{{"data":{{"findEventById":{{"eventParticipants":"{SECRET}"}}}}}}'.encode(),
        id="participants-not-a-list",
    ),
]


@pytest.mark.parametrize("body", MADE_UP_BAD_BODIES)
def test_made_up_unrecognised_input_raises_changed_format_without_the_body(body: bytes) -> None:
    with pytest.raises(SourceFormatError) as caught:
        read_raw_incident_entries(_response(body))
    error = caught.value
    assert error.source is Source.FLASHSCORE
    assert "format changed" in str(error)
    assert SECRET not in str(error)
    assert SECRET not in repr(error)
    assert SECRET not in repr(error.args)
    # Raised outside the `except` block that caught the decode error, so nothing that holds the
    # body is reachable from the error.
    assert error.__cause__ is None
    assert error.__context__ is None


def test_real_html_page_is_not_recognised() -> None:
    # A real sample of another kind (a page, not JSON): the structure is not recognised.
    page = _sample_bytes("match_detail_finished_20261207-105303.html")
    with pytest.raises(SourceFormatError):
        read_raw_incident_entries(_response(page))


# ----------------------------------------------------------------------------------------------
# No network.
# ----------------------------------------------------------------------------------------------


class _FailingFetcher:
    """A fetcher that fails the test if it is ever called."""

    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        raise AssertionError("the reader must never fetch anything")

    async def aclose(self) -> None:
        return None


def test_the_reader_never_touches_the_network() -> None:
    # The reader takes no fetcher, so this proves two things: a fetcher that fails if called is
    # never called, and no socket is opened or resolved while the reader runs.
    fetcher = _FailingFetcher()
    goal = _made_up_incident("EventIncidentGoal", "i-1", "5'")
    body = _made_up_answer([_made_up_participant("HOME", [_made_up_player("h1", [goal])])])
    with (
        patch.object(socket, "socket", side_effect=AssertionError("network used")),
        patch.object(socket, "getaddrinfo", side_effect=AssertionError("network used")),
        patch.object(socket, "create_connection", side_effect=AssertionError("network used")),
    ):
        result = read_raw_incident_entries(_response(body))
    assert len(result.entries) == 1
    assert fetcher.calls == 0


@pytest.mark.parametrize("name", SAMPLE_NAMES)
def test_real_sample_reading_never_touches_the_network(name: str) -> None:
    body = _sample_bytes(name)
    fetcher = _FailingFetcher()
    with (
        patch.object(socket, "socket", side_effect=AssertionError("network used")),
        patch.object(socket, "getaddrinfo", side_effect=AssertionError("network used")),
        patch.object(socket, "create_connection", side_effect=AssertionError("network used")),
    ):
        result = read_raw_incident_entries(_response(body))
    assert len(result.entries) == EXPECTED_COUNTS[name]
    assert fetcher.calls == 0
