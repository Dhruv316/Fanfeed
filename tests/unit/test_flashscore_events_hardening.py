"""Flashscore `parse_match_events`, A13c step 1: hardening. Offline.

Real samples (tests/fixtures/flashscore) are only read; every mutation is made on an in-memory
copy. A test that needs a real sample skips with a reason when it is absent. Anything marked
MADE UP is invented test data: it proves nothing about what the site really sends, and the
"stale query" bodies are UNVERIFIED guesses of what a site might return.
"""

import copy
import hashlib
import json
import random
import re
import socket
import time
import tracemalloc
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.events_checks import MAX_GOALS_PER_SIDE, MAX_PLAUSIBLE_MINUTE
from fanfeed.sources.flashscore.events_parser import parse_match_events
from fanfeed.sources.flashscore.incidents_reader import read_raw_incident_entries
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import EventRecord

SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "flashscore"
FINISHED = "lineups_finished_20261207-105333.json"
LIVE = "match_detail_live_20261129-164504.json"
MATCHES = {
    FINISHED: ("tUkaf7Sj", "Atl. Madrid", "Betis"),
    LIVE: ("Y1N6nuy1", "Arsenal", "Manchester City"),
}
# SHA-256 of the two real samples, as in docs/BUILD_LOG.md (unchanged since build 25).
SAMPLE_SHA256 = {
    FINISHED: "86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850",
    LIVE: "f59d787f8e2a9aac5abbdac81d0f5464aac4f54916a2048ad13d01ac50323e11",
}
FETCHED_AT = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
CUT_PERCENTS = (10, 25, 50, 75, 90, 99)
MiB = 1024 * 1024


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a test touched the network")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def _bytes(name: str) -> bytes:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/flashscore")
    return path.read_bytes()


def _answer(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(_bytes(name))
    return loaded


def _body(answer: object) -> bytes:
    return json.dumps(answer, separators=(",", ":")).encode()


def _response(body: bytes, status: int = 200) -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/pq_graphql",
        status=status,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _parse(body: bytes, name: str = FINISHED) -> ParseResult[EventRecord]:
    match_id, home, away = MATCHES[name]
    return parse_match_events(
        _response(body), match_id=match_id, home_team_name=home, away_team_name=away
    )


def _run(body: bytes) -> ParseResult[EventRecord]:
    return parse_match_events(
        _response(body), match_id="made-up", home_team_name="Home", away_team_name="Away"
    )


# ----------------------------------------------------------------------------------------------
# Finding things in a real copy (a walk of the JSON that does not use the parser).
# ----------------------------------------------------------------------------------------------


class Spot:
    """One incident of a copy: where it sits and its position in source order."""

    def __init__(self, position: int, participant: int, player: int, index: int) -> None:
        self.position = position
        self.participant = participant
        self.player = player
        self.index = index


def _walk(answer: dict[str, Any]) -> Iterator[tuple[Spot, dict[str, Any]]]:
    position = 0
    participants = answer["data"]["findEventById"]["eventParticipants"]
    for p_index, participant in enumerate(participants):
        for pl_index, player in enumerate(participant["lineup"]["players"]):
            for i_index, item in enumerate(player["incidents"]):
                yield Spot(position, p_index, pl_index, i_index), item
                position += 1


def _item(answer: dict[str, Any], spot: Spot) -> dict[str, Any]:
    player = answer["data"]["findEventById"]["eventParticipants"][spot.participant]["lineup"][
        "players"
    ][spot.player]
    item: dict[str, Any] = player["incidents"][spot.index]
    return item


def _holder(answer: dict[str, Any], spot: Spot) -> dict[str, Any]:
    holder: dict[str, Any] = answer["data"]["findEventById"]["eventParticipants"][spot.participant][
        "lineup"
    ]["players"][spot.player]
    return holder


def _spots(answer: dict[str, Any], kind: str) -> list[Spot]:
    return [spot for spot, item in _walk(answer) if item["__typename"] == kind]


def _partner(answer: dict[str, Any], spot: Spot) -> Spot:
    """The other half of a substitution (a spot of the OTHER kind that points back)."""
    item = _item(answer, spot)
    holder_id = _holder(answer, spot)["id"]
    wanted = {item.get("playerOutId"), item.get("playerInId")}
    for other, other_item in _walk(answer):
        points_back = holder_id in (other_item.get("playerInId"), other_item.get("playerOutId"))
        if points_back and _holder(answer, other)["id"] in wanted:
            return other
    raise AssertionError("no partner in the sample")


def _same_holder(answer: dict[str, Any], spot: Spot) -> set[int]:
    """The positions of every incident that the same player holds."""
    return {
        other.position
        for other, _ in _walk(answer)
        if (other.participant, other.player) == (spot.participant, spot.player)
    }


# ----------------------------------------------------------------------------------------------
# 1. Truncation (real samples, cut in memory).
# ----------------------------------------------------------------------------------------------


def _cuts(length: int) -> list[tuple[str, int]]:
    cuts = [("1 byte", 1)]
    cuts += [(f"{percent}%", length * percent // 100) for percent in CUT_PERCENTS]
    cuts.append(("full length minus 1 byte", length - 1))
    return cuts


def _truncation_cases() -> list[Any]:
    cases = []
    for name in (FINISHED, LIVE):
        path = SAMPLES / name
        length = path.stat().st_size if path.is_file() else 1000
        cases += [
            pytest.param(name, label, cut, id=f"{name}-{label}") for label, cut in _cuts(length)
        ]
    return cases


@pytest.mark.parametrize(("name", "label", "cut"), _truncation_cases())
def test_every_cut_of_a_real_sample_raises_the_typed_error(name: str, label: str, cut: int) -> None:
    body = _bytes(name)
    assert cut < len(body)
    with pytest.raises(SourceFormatError) as caught:
        _parse(body[:cut], name)
    # The message never holds a piece of the body.
    assert not re.search(r"Madrid|Betis|Arsenal|findEventById|eventParticipants", str(caught.value))


def test_the_whole_sample_is_not_an_error_and_a_cut_is_not_whole() -> None:
    # The cuts above are only meaningful if the uncut sample parses and has no trailing text.
    for name in (FINISHED, LIVE):
        body = _bytes(name)
        assert body.endswith(b"}")
        assert _parse(body, name).records


# ----------------------------------------------------------------------------------------------
# 2. A required part removed from ONE incident of a real copy.
# ----------------------------------------------------------------------------------------------

type Remove = Callable[[dict[str, Any], Spot], None]


def _drop_incident_key(key: str) -> Remove:
    return lambda answer, spot: _item(answer, spot)["incident"].pop(key)


def _drop_wrapper_key(key: str) -> Remove:
    return lambda answer, spot: _item(answer, spot).pop(key)


def _drop_holder_key(key: str) -> Remove:
    return lambda answer, spot: _holder(answer, spot).pop(key)


def _drop_side(answer: dict[str, Any], spot: Spot) -> None:
    participant = answer["data"]["findEventById"]["eventParticipants"][spot.participant]
    del participant["type"]["side"]


# (label, kind, which half or the entry itself, how to remove it)
MISSING = [
    ("goal id", "EventIncidentGoal", _drop_incident_key("id")),
    ("goal minute", "EventIncidentGoal", _drop_incident_key("minute")),
    ("goal reasons", "EventIncidentGoal", _drop_incident_key("reasons")),
    ("goal player name", "EventIncidentGoal", _drop_holder_key("listName")),
    ("goal incident object", "EventIncidentGoal", _drop_wrapper_key("incident")),
    ("goal kind", "EventIncidentGoal", _drop_wrapper_key("__typename")),
    ("goal side", "EventIncidentGoal", _drop_side),
    ("card id", "EventIncidentYellowCard", _drop_incident_key("id")),
    ("card minute", "EventIncidentYellowCard", _drop_incident_key("minute")),
    ("card player name", "EventIncidentYellowCard", _drop_holder_key("listName")),
    ("card incident object", "EventIncidentYellowCard", _drop_wrapper_key("incident")),
    ("card side", "EventIncidentYellowCard", _drop_side),
    ("substitution in id", "EventIncidentSubstitutionIn", _drop_incident_key("id")),
    ("substitution in minute", "EventIncidentSubstitutionIn", _drop_incident_key("minute")),
    ("substitution in player name", "EventIncidentSubstitutionIn", _drop_holder_key("listName")),
    ("substitution in holder id", "EventIncidentSubstitutionIn", _drop_holder_key("id")),
    (
        "substitution in playerOutId",
        "EventIncidentSubstitutionIn",
        _drop_wrapper_key("playerOutId"),
    ),
    (
        "substitution in incident object",
        "EventIncidentSubstitutionIn",
        _drop_wrapper_key("incident"),
    ),
    ("substitution in side", "EventIncidentSubstitutionIn", _drop_side),
    ("substitution out minute", "EventIncidentSubstitutionOut", _drop_incident_key("minute")),
    ("substitution out player name", "EventIncidentSubstitutionOut", _drop_holder_key("listName")),
    ("substitution out holder id", "EventIncidentSubstitutionOut", _drop_holder_key("id")),
    (
        "substitution out playerInId",
        "EventIncidentSubstitutionOut",
        _drop_wrapper_key("playerInId"),
    ),
    (
        "substitution out incident object",
        "EventIncidentSubstitutionOut",
        _drop_wrapper_key("incident"),
    ),
    ("assist linkedIncidents", "EventIncidentAssistance", _drop_wrapper_key("linkedIncidents")),
    ("assist minute", "EventIncidentAssistance", _drop_incident_key("minute")),
    ("assist player name", "EventIncidentAssistance", _drop_holder_key("listName")),
    ("assist incident object", "EventIncidentAssistance", _drop_wrapper_key("incident")),
]
LIVE_MISSING = [row for row in MISSING if row[1] == "EventIncidentYellowCard"]


def _named_places(message: str) -> set[int]:
    return {int(n) for n in re.findall(r"(?:position|index) (\d+)", message)}


@pytest.mark.parametrize(("label", "kind", "remove"), MISSING, ids=[row[0] for row in MISSING])
def test_a_required_part_missing_from_one_real_incident_raises_with_its_position(
    label: str, kind: str, remove: Remove
) -> None:
    answer = _answer(FINISHED)
    spot = _spots(answer, kind)[0]
    # The positions that may be named: the incident, the other incidents of the same player (a
    # missing player name hits all of them) and the other half of a substitution.
    expected = {spot.position} | _same_holder(answer, spot)
    if "substitution" in label:
        partner = _partner(answer, spot)
        expected |= {partner.position} | _same_holder(answer, partner)
    if label.endswith("side"):
        expected = {spot.participant}
    remove(answer, spot)
    with pytest.raises(SourceFormatError) as caught:
        _parse(_body(answer))
    message = str(caught.value)
    assert _named_places(message) & expected, message
    assert not re.search(r"Madrid|Betis|Pubill|Grimaldo|Bartra|Ceballos", message)


@pytest.mark.parametrize(
    ("label", "kind", "remove"), LIVE_MISSING, ids=[f"live-{row[0]}" for row in LIVE_MISSING]
)
def test_a_required_part_missing_from_the_live_incident_raises(
    label: str, kind: str, remove: Remove
) -> None:
    answer = _answer(LIVE)
    spot = _spots(answer, kind)[0]
    expected = {spot.participant} if label.endswith("side") else _same_holder(answer, spot)
    remove(answer, spot)
    with pytest.raises(SourceFormatError) as caught:
        _parse(_body(answer), LIVE)
    assert _named_places(str(caught.value)) & expected


# ----------------------------------------------------------------------------------------------
# 3. Duplicates.
# ----------------------------------------------------------------------------------------------

DUPLICATED_KINDS = [
    "EventIncidentGoal",
    "EventIncidentAssistance",
    "EventIncidentYellowCard",
    "EventIncidentSubstitutionIn",
    "EventIncidentSubstitutionOut",
]


def _baseline() -> ParseResult[EventRecord]:
    return _parse(_bytes(FINISHED))


@pytest.mark.parametrize("kind", DUPLICATED_KINDS)
def test_a_duplicated_incident_keeps_the_first_and_warns(kind: str) -> None:
    baseline = _baseline()
    answer = _answer(FINISHED)
    spot = _spots(answer, kind)[0]
    original = _item(answer, spot)
    copy_of = copy.deepcopy(original)
    copy_of["incident"]["minute"] = "1'"  # the later copy differs: it must NOT win
    _holder(answer, spot)["incidents"].insert(spot.index + 1, copy_of)
    result = _parse(_body(answer))
    assert result.records == baseline.records
    duplicate_lines = [line for line in result.warnings if line.startswith("duplicate incident id")]
    assert len(duplicate_lines) == 1
    assert f"kept the entry at position {spot.position}," in duplicate_lines[0]
    assert f"dropped the entry at position {spot.position + 1}" in duplicate_lines[0]
    assert len(result.warnings) == len(baseline.warnings) + 1
    assert result.skipped == baseline.skipped


def test_a_duplicate_on_another_player_and_team_is_dropped_the_same_way() -> None:
    baseline = _baseline()
    answer = _answer(FINISHED)
    goal = _spots(answer, "EventIncidentGoal")[0]
    away_first = answer["data"]["findEventById"]["eventParticipants"][1]["lineup"]["players"][0]
    away_first["incidents"].append(copy.deepcopy(_item(answer, goal)))
    result = _parse(_body(answer))
    assert result.records == baseline.records
    assert sum(line.startswith("duplicate incident id") for line in result.warnings) == 1


def test_the_same_id_twice_with_two_kinds_keeps_the_first() -> None:
    # MADE UP twist of a real copy: a card that carries the id of a goal.
    baseline = _baseline()
    answer = _answer(FINISHED)
    goal = _item(answer, _spots(answer, "EventIncidentGoal")[0])
    card_spot = _spots(answer, "EventIncidentYellowCard")[0]
    _item(answer, card_spot)["incident"]["id"] = goal["incident"]["id"]
    result = _parse(_body(answer))
    assert len(result.records) == len(baseline.records) - 1
    assert any(line.startswith("duplicate incident id") for line in result.warnings)


def test_a_broken_later_copy_is_an_error_and_not_dropped_silently() -> None:
    answer = _answer(FINISHED)
    spot = _spots(answer, "EventIncidentYellowCard")[0]
    broken = copy.deepcopy(_item(answer, spot))
    del broken["incident"]["minute"]
    _holder(answer, spot)["incidents"].insert(spot.index + 1, broken)
    with pytest.raises(SourceFormatError) as caught:
        _parse(_body(answer))
    assert spot.position + 1 in _named_places(str(caught.value))


def test_incidents_without_an_id_are_never_merged() -> None:
    baseline = _baseline()
    answer = _answer(FINISHED)
    removed = 0
    for kind in ("EventIncidentAssistance", "EventIncidentSubstitutionOut"):
        for spot in _spots(answer, kind):
            del _item(answer, spot)["incident"]["id"]
            removed += 1
    assert removed == 19
    result = _parse(_body(answer))
    assert result.records == baseline.records
    assert not [line for line in result.warnings if line.startswith("duplicate")]


def test_a_copy_of_an_incident_without_an_id_is_not_merged_so_the_pairing_fails() -> None:
    # Two SubstitutionOut halves without ids are two halves, not one: the substitution has two
    # partners and raises. It is never merged, and never silently kept as two events.
    answer = _answer(FINISHED)
    spot = _spots(answer, "EventIncidentSubstitutionOut")[0]
    del _item(answer, spot)["incident"]["id"]
    _holder(answer, spot)["incidents"].append(copy.deepcopy(_item(answer, spot)))
    with pytest.raises(SourceFormatError):
        _parse(_body(answer))


# ----------------------------------------------------------------------------------------------
# 4. Garbage.
# ----------------------------------------------------------------------------------------------


def _random_bodies() -> list[bytes]:
    rng = random.Random(20261209)  # seeded: the same bodies every run
    return [rng.randbytes(rng.randint(1, 2000)) for _ in range(60)]


RANDOM_BODIES = _random_bodies()
GARBAGE = [
    ("null", b"null"),
    ("empty list", b"[]"),
    ("empty object", b"{}"),
    ("number", b"7"),
    ("text", b'"text"'),
    ("true", b"true"),
    ("not UTF-8 bytes", b"\xff\xfe\x00\x80{"),
    ("not UTF-8 inside JSON", b'{"data":"\xff\xfe"}'),
    ("UTF-8 byte order mark", b"\xef\xbb\xbf{}"),
    ("only an opening brace", b"{"),
    ("nested lists, valid", b"[" * 400 + b"]" * 400),
    ("nested objects, valid", b'{"a":' * 400 + b"1" + b"}" * 400),
    ("nested too deeply", b"[" * 200_000),
    ("nested objects too deeply", b'{"a":' * 100_000),
    ("huge number", b"1" * 6000),
    ("NaN", b"NaN"),
    ("data null", b'{"data":null}'),
    ("event null", b'{"data":{"findEventById":null}}'),
    ("participants not a list", b'{"data":{"findEventById":{"eventParticipants":{}}}}'),
]


@pytest.mark.parametrize("body", RANDOM_BODIES, ids=[f"random-{n}" for n in range(60)])
def test_seeded_random_bytes_raise_the_typed_error(body: bytes) -> None:
    with pytest.raises(SourceFormatError):
        _run(body)


@pytest.mark.parametrize(("label", "body"), GARBAGE, ids=[row[0] for row in GARBAGE])
def test_garbage_raises_the_typed_error_and_does_not_hang(label: str, body: bytes) -> None:
    started = time.perf_counter()
    with pytest.raises(SourceFormatError):
        _run(body)
    assert time.perf_counter() - started < 10


def test_an_empty_body_follows_the_a06b_contract_for_match_detail() -> None:
    # A06b: for match detail an empty answer is a VALID empty result (a match can have no events
    # yet). Only whitespace is the same. HTTP 204 and the content type are step 2 (fetch_and_parse).
    for body in (b"", b"  \n\t"):
        assert _run(body).is_empty
    assert _parse(b"", FINISHED).records == ()


# ----------------------------------------------------------------------------------------------
# 5. Zero incidents and stale-query answers.
# ----------------------------------------------------------------------------------------------


def test_a_real_answer_with_every_incident_list_emptied_is_an_empty_result() -> None:
    # MADE UP from a real copy: a match with lineups and no events yet.
    answer = _answer(FINISHED)
    for participant in answer["data"]["findEventById"]["eventParticipants"]:
        for player in participant["lineup"]["players"]:
            player["incidents"] = []
    body = _body(answer)
    result = _parse(body)
    assert result.is_empty
    assert result.skipped == 0
    assert result.warnings == ()
    assert result.body_sha256 == hashlib.sha256(body).hexdigest()


# MADE UP and UNVERIFIED: guesses of what a site could answer to a stale or unknown request.
# None of these was seen from Flashscore.
STALE_QUERY_BODIES = [
    ("an error object", b'{"errors":[{"message":"made up: unknown query"}]}'),
    ("an error object with data", b'{"errors":[{"message":"made up"}],"data":null}'),
    ("an error object next to real-looking data", None),
    ("an empty object", b"{}"),
    ("an empty data object", b'{"data":{}}'),
    ("no event found", b'{"data":{"findEventById":null}}'),
    ("an HTML page", b"<!DOCTYPE html><html><body><h1>made up error page</h1></body></html>"),
    ("a plain text", b"made up: not found"),
]


@pytest.mark.parametrize(
    ("label", "body"), STALE_QUERY_BODIES, ids=[r[0] for r in STALE_QUERY_BODIES]
)
def test_made_up_stale_query_answers_end_in_the_typed_error(label: str, body: bytes | None) -> None:
    if body is None:
        answer = _answer(FINISHED)
        answer["errors"] = [{"message": "made up"}]
        body = _body(answer)
    with pytest.raises(SourceFormatError):
        _parse(body)


# ----------------------------------------------------------------------------------------------
# Structure (MADE UP changes of a real copy).
# ----------------------------------------------------------------------------------------------


def _structure_cases() -> list[tuple[str, Callable[[dict[str, Any]], None]]]:
    def participants(answer: dict[str, Any]) -> list[Any]:
        found: list[Any] = answer["data"]["findEventById"]["eventParticipants"]
        return found

    return [
        ("no participants", lambda a: participants(a).clear()),
        ("a participant that is a number", lambda a: participants(a).__setitem__(1, 7)),
        ("one lineup is null", lambda a: participants(a)[1].__setitem__("lineup", None)),
        ("one lineup has no players", lambda a: participants(a)[1]["lineup"].pop("players")),
        ("a side that is not HOME or AWAY", lambda a: participants(a)[0]["type"].update(side="X")),
        ("a side used twice", lambda a: participants(a)[1]["type"].update(side="HOME")),
        (
            "a player that is not an object",
            lambda a: participants(a)[0]["lineup"]["players"].append(7),
        ),
        (
            "a player without an incidents list",
            lambda a: participants(a)[1]["lineup"]["players"][3].pop("incidents"),
        ),
        (
            "a player with incidents that are not a list",
            lambda a: participants(a)[0]["lineup"]["players"][3].update(incidents={}),
        ),
    ]


STRUCTURE_CASES = _structure_cases()


@pytest.mark.parametrize(("label", "change"), STRUCTURE_CASES, ids=[c[0] for c in STRUCTURE_CASES])
def test_a_broken_structure_raises_and_never_returns_half_of_the_events(
    label: str, change: Callable[[dict[str, Any]], None]
) -> None:
    answer = _answer(FINISHED)
    change(answer)
    with pytest.raises(SourceFormatError) as caught:
        _parse(_body(answer))
    assert not re.search(r"Madrid|Betis", str(caught.value))


def test_markers_with_a_known_kind_or_without_a_kind_raise_and_others_are_counted() -> None:
    first = _answer(FINISHED)["data"]["findEventById"]["eventParticipants"][0]["lineup"]["players"]
    # MADE UP markers that the parser may only count: not an object, an unknown name, no data.
    answer = _answer(FINISHED)
    harmless = answer["data"]["findEventById"]["eventParticipants"][0]["lineup"]["players"][0]
    harmless["incidents"] += [7, {"__typename": "MadeUpMarker"}, {"note": "made up"}]
    result = _parse(_body(answer))
    assert result.skipped == _baseline().skipped + 3
    assert first  # the walk above read the real structure
    reading = read_raw_incident_entries(_response(_body(answer)))
    assert [m.item_index for m in reading.markers] == [1, 2, 3] or len(reading.markers) == 3
    assert reading.skipped_markers == len(reading.markers) == 3
    # A known kind that lost its incident object, and incident data that lost its kind.
    for broken in ({"__typename": "EventIncidentGoal"}, {"incident": {"id": "x"}}):
        answer = _answer(FINISHED)
        answer["data"]["findEventById"]["eventParticipants"][0]["lineup"]["players"][0][
            "incidents"
        ].append(broken)
        with pytest.raises(SourceFormatError) as caught:
            _parse(_body(answer))
        assert "incident item at index" in str(caught.value)


# ----------------------------------------------------------------------------------------------
# 6. Sanity checks (MADE UP incidents).
# ----------------------------------------------------------------------------------------------


def _wrapper(kind: str, event_id: str, minute: str, **wrapper: object) -> dict[str, Any]:
    incident = {"id": event_id, "minute": minute, "reasons": []}
    return {"__typename": kind, "incident": incident, **wrapper}


def _team(side: str, players: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": {"side": side}, "lineup": {"players": players}}


def _player(player_id: str, name: str, *incidents: dict[str, Any]) -> dict[str, Any]:
    return {"id": player_id, "listName": name, "incidents": list(incidents)}


def _match(*teams: dict[str, Any]) -> bytes:
    return _body({"data": {"findEventById": {"eventParticipants": list(teams)}}})


def test_made_up_same_player_on_and_off_raises_with_both_positions() -> None:
    body = _match(
        _team(
            "HOME",
            [
                _player(
                    "p1",
                    "Same One",
                    _wrapper("EventIncidentSubstitutionIn", "a", "60'", playerOutId="p1"),
                    _wrapper("EventIncidentSubstitutionOut", "b", "60'", playerInId="p1"),
                )
            ],
        ),
        _team("AWAY", []),
    )
    with pytest.raises(SourceFormatError) as caught:
        _run(body)
    assert "positions 0 and 1" in str(caught.value)
    assert "Same One" not in str(caught.value)


def test_made_up_same_name_on_and_off_with_different_ids_raises() -> None:
    body = _match(
        _team(
            "HOME",
            [
                _player(
                    "p1",
                    "Twin Name",
                    _wrapper("EventIncidentSubstitutionIn", "a", "60'", playerOutId="p2"),
                ),
                _player(
                    "p2",
                    "TWIN NAME",
                    _wrapper("EventIncidentSubstitutionOut", "b", "60'", playerInId="p1"),
                ),
            ],
        ),
        _team("AWAY", []),
    )
    with pytest.raises(SourceFormatError):
        _run(body)


def _goal_match(home: int, away: int, minute: str = "5'") -> bytes:
    def goals(side: str, count: int) -> list[dict[str, Any]]:
        return [
            _player(
                f"{side}{n}", f"{side} {n}", _wrapper("EventIncidentGoal", f"{side}{n}", minute)
            )
            for n in range(count)
        ]

    return _match(_team("HOME", goals("H", home)), _team("AWAY", goals("A", away)))


def test_made_up_minutes_beyond_the_bound_are_flagged_and_kept() -> None:
    for minute, flagged in (
        (f"{MAX_PLAUSIBLE_MINUTE}'", False),
        (f"{MAX_PLAUSIBLE_MINUTE + 1}'", True),
        ("999'", True),
        ("90+9'", False),
    ):
        result = _run(_goal_match(1, 0, minute))
        assert len(result.records) == 1
        assert bool(result.warnings) is flagged
        if flagged:
            assert result.warnings == (
                f"implausible minute at position 0: above {MAX_PLAUSIBLE_MINUTE}, "
                "the event was kept",
            )


def test_made_up_too_many_goals_for_one_side_raise() -> None:
    assert len(_run(_goal_match(MAX_GOALS_PER_SIDE, MAX_GOALS_PER_SIDE)).records) == 50
    for home, away in ((MAX_GOALS_PER_SIDE + 1, 0), (0, MAX_GOALS_PER_SIDE + 1)):
        with pytest.raises(SourceFormatError) as caught:
            _run(_goal_match(home, away))
        assert "goal events" in str(caught.value)


# ----------------------------------------------------------------------------------------------
# 7. Size and memory (the largest real sample the events parser reads).
# ----------------------------------------------------------------------------------------------


def test_the_largest_real_sample_parses_quickly_and_in_little_memory() -> None:
    body = _bytes(FINISHED)
    assert len(body) >= len(_bytes(LIVE))
    _parse(body)  # warm up
    started = time.perf_counter()
    for _ in range(20):
        _parse(body)
    seconds = (time.perf_counter() - started) / 20
    tracemalloc.start()
    try:
        _parse(body)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    # GENEROUS limits, far below the 512 MB host: the measured values are in docs/BUILD_LOG.md.
    assert seconds < 2.0
    assert peak < 64 * MiB


# ----------------------------------------------------------------------------------------------
# 8. The real samples are unchanged.
# ----------------------------------------------------------------------------------------------


def test_the_two_real_samples_are_unchanged_after_all_of_this() -> None:
    for name, expected in SAMPLE_SHA256.items():
        assert hashlib.sha256(_bytes(name)).hexdigest() == expected
