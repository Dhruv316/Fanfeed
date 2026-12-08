"""Flashscore `parse_match_events` (A13b step 2). Offline.

Real samples are only read. The expected events were read from the raw JSON of the sample (paths
`eventParticipants[i].lineup.players[j].incidents[k]` in the comments), not from the parser.
Inputs built by `_made_up` are MADE UP and say nothing about the real site.
"""

import hashlib
import json
import socket
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from fanfeed.domain.enums import CardColour, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.events_parser import parse_match_events
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import CardRecord, EventRecord, GoalRecord, SubstitutionRecord

SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "flashscore"
FINISHED = "lineups_finished_20261207-105333.json"
LIVE = "match_detail_live_20261129-164504.json"
MATCHES = {
    FINISHED: ("tUkaf7Sj", "Atl. Madrid", "Betis"),
    LIVE: ("Y1N6nuy1", "Arsenal", "Manchester City"),
}
FETCHED_AT = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
SECRET = "SECRET-BODY-TOKEN-4711"


def _sample(name: str) -> bytes:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/flashscore")
    return path.read_bytes()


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


def _parse(name: str) -> ParseResult[EventRecord]:
    match_id, home, away = MATCHES[name]
    return parse_match_events(
        _response(_sample(name)), match_id=match_id, home_team_name=home, away_team_name=away
    )


def _event(name: str, event_id: str) -> EventRecord:
    found = [record for record in _parse(name).records if record.source_event_id == event_id]
    assert len(found) == 1
    return found[0]


def _expected(
    model: type[EventRecord],
    name: str,
    event_id: str,
    minute: int,
    team: str,
    added_time: int | None = None,
    **fields: object,
) -> EventRecord:
    return model.model_validate(
        {
            "source": Source.FLASHSCORE,
            "fetched_at": FETCHED_AT,
            "match_id": MATCHES[name][0],
            "minute": minute,
            "added_time": added_time,
            "team_name": team,
            "source_event_id": event_id,
            **fields,
        }
    )


HAND_CHECKED = [
    # i=0 j=2 k=0; assist at i=0 j=10 k=0. First event of the file.
    (
        FINISHED,
        _expected(
            GoalRecord,
            FINISHED,
            "tlsZW4uT",
            6,
            "Atl. Madrid",
            player_name="Pubill M.",
            assist_player_name="Lee Kang-In",
        ),
    ),
    # i=0 j=13 k=1: reasons ["Penalty"], the only goal without an assist.
    (
        FINISHED,
        _expected(GoalRecord, FINISHED, "nw07KFBs", 81, "Atl. Madrid", player_name="Grimaldo A."),
    ),
    # i=1 j=2 k=0.
    (
        FINISHED,
        _expected(
            CardRecord,
            FINISHED,
            "U9cFzbRb",
            78,
            "Betis",
            player_name="Bartra M.",
            colour=CardColour.YELLOW,
        ),
    ),
    # i=1 j=16 k=2: added time.
    (
        FINISHED,
        _expected(
            CardRecord,
            FINISHED,
            "feemVeTh",
            90,
            "Betis",
            added_time=5,
            player_name="Ceballos D.",
            colour=CardColour.YELLOW,
        ),
    ),
    # On: i=0 j=13 k=0. Off: i=0 j=4 k=0.
    (
        FINISHED,
        _expected(
            SubstitutionRecord,
            FINISHED,
            "MHkOxPt1",
            73,
            "Atl. Madrid",
            player_on_name="Grimaldo A.",
            player_off_name="Martinez D.",
        ),
    ),
    # On: i=0 j=22 k=0. Off: i=0 j=5 k=2.
    (
        FINISHED,
        _expected(
            SubstitutionRecord,
            FINISHED,
            "G6wHdwC6",
            87,
            "Atl. Madrid",
            player_on_name="Ortiz A.",
            player_off_name="Simeone G.",
        ),
    ),
    # i=1 j=9 k=1; assist at i=1 j=19 k=1: added time.
    (
        FINISHED,
        _expected(
            GoalRecord,
            FINISHED,
            "v9lAmD23",
            90,
            "Betis",
            added_time=9,
            player_name="Ezzalzouli A.",
            assist_player_name="Antony",
        ),
    ),
    # i=1 j=22 k=1; assist at i=1 j=16 k=1. Last event of the file.
    (
        FINISHED,
        _expected(
            GoalRecord,
            FINISHED,
            "vDKLer9M",
            86,
            "Betis",
            player_name="Parrott T.",
            assist_player_name="Ceballos D.",
        ),
    ),
    # Live sample, i=0 j=4 k=0: its only incident.
    (
        LIVE,
        _expected(
            CardRecord,
            LIVE,
            "lGaQnU7F",
            12,
            "Arsenal",
            player_name="Calafiori R.",
            colour=CardColour.YELLOW,
        ),
    ),
]


@pytest.mark.parametrize(("name", "expected"), HAND_CHECKED)
def test_hand_checked_event(name: str, expected: EventRecord) -> None:
    assert expected.source_event_id is not None
    assert _event(name, expected.source_event_id) == expected


@pytest.mark.parametrize("name", [FINISHED, LIVE])
def test_counts_equal_an_independent_count_of_the_raw_text(name: str) -> None:
    body = _sample(name)
    result = _parse(name)
    counts = Counter(type(record) for record in result.records)
    assert counts[GoalRecord] == body.count(b'"EventIncidentGoal"')
    assert counts[CardRecord] == body.count(b'"EventIncidentYellowCard"')
    assert counts[SubstitutionRecord] == body.count(b'"EventIncidentSubstitutionIn"')
    assert counts[SubstitutionRecord] == body.count(b'"EventIncidentSubstitutionOut"')
    assists = [r for r in result.records if isinstance(r, GoalRecord) and r.assist_player_name]
    assert len(assists) == body.count(b'"EventIncidentAssistance"')
    assert result.skipped == 0
    assert result.warnings == ()


def test_goals_per_team_equal_the_score_in_the_samples() -> None:
    # The page title of the same match says 5-6 (match_detail_finished_20261207-105303.html).
    assert b"Betis 5-6" in _sample("match_detail_finished_20261207-105303.html")
    goals = Counter(r.team_name for r in _parse(FINISHED).records if isinstance(r, GoalRecord))
    assert goals == {"Atl. Madrid": 5, "Betis": 6}


def test_events_are_in_source_order() -> None:
    body = _sample(FINISHED)
    records = _parse(FINISHED).records
    places = [body.index(f'"id":"{r.source_event_id}"'.encode()) for r in records]
    assert places == sorted(places)
    assert records[0].source_event_id == "tlsZW4uT"
    assert records[-1].source_event_id == "vDKLer9M"


def test_minutes_never_decrease_within_one_players_list() -> None:
    # The file is ordered by team and player, so minutes are only ordered inside one player.
    answer = json.loads(_sample(FINISHED))
    for team in answer["data"]["findEventById"]["eventParticipants"]:
        for player in team["lineup"]["players"]:
            texts = [item["incident"]["minute"].rstrip("'") for item in player["incidents"]]
            clocks = [tuple(int(part) for part in text.split("+")) for text in texts]
            assert clocks == sorted(clocks)


def test_same_input_gives_equal_output_without_the_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def _no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("the parser reached for the network")

    monkeypatch.setattr(socket, "socket", _no_network)
    monkeypatch.setattr(socket, "create_connection", _no_network)
    first = _parse(FINISHED)
    assert first == _parse(FINISHED)
    assert first.fetched_at.utcoffset() == timedelta(0)
    assert first.body_sha256 == hashlib.sha256(_sample(FINISHED)).hexdigest()


def test_the_real_samples_are_unchanged_by_the_parser() -> None:
    before = {name: hashlib.sha256(_sample(name)).hexdigest() for name in MATCHES}
    for name in MATCHES:
        _parse(name)
    assert {name: hashlib.sha256(_sample(name)).hexdigest() for name in MATCHES} == before


# ----------------------------------------------------------------------------------------------
# MADE UP input from here on.
# ----------------------------------------------------------------------------------------------


def _item(kind: str, event_id: str, minute: str = "5'", **wrapper: object) -> dict[str, Any]:
    incident = {"id": event_id, "minute": minute, "reasons": []}
    return {"__typename": kind, "incident": incident, **wrapper}


def _made_up(*home: dict[str, Any], side: str = "HOME", name: str | None = None) -> bytes:
    """MADE UP: one participant, one player per item."""
    players = [
        {"id": f"p{n}", "listName": f"Player {n}", "note": SECRET, "incidents": [item]}
        for n, item in enumerate(home)
    ]
    participant: dict[str, Any] = {"type": {"side": side}, "lineup": {"players": players}}
    if name is not None:
        participant["name"] = name
    return json.dumps({"data": {"findEventById": {"eventParticipants": [participant]}}}).encode()


def _run(body: bytes, home: str = "Home", away: str = "Away") -> ParseResult[EventRecord]:
    return parse_match_events(
        _response(body), match_id="made-up", home_team_name=home, away_team_name=away
    )


def test_made_up_unrecognised_kind_and_reason_are_skipped_and_counted() -> None:
    result = _run(
        _made_up(
            _item("EventIncidentMadeUp", "a"),
            {
                "__typename": "EventIncidentGoal",
                "incident": {"id": "b", "minute": "7'", "reasons": ["Made up"]},
            },
            _item("EventIncidentAssistance", "c", linkedIncidents=["b", "c"]),
            _item("EventIncidentYellowCard", "d"),
        )
    )
    assert [r.source_event_id for r in result.records] == ["d"]
    assert result.skipped == 3
    assert len(result.warnings) == 3
    assert not any(SECRET in line or "MadeUp" in line for line in result.warnings)


@pytest.mark.parametrize(
    "broken",
    [
        _item("EventIncidentYellowCard", "x", minute=SECRET),
        {"__typename": "EventIncidentYellowCard", "incident": {"minute": "5'"}},
        _item("EventIncidentSubstitutionIn", "x", playerOutId="nobody"),
        _item("EventIncidentSubstitutionOut", "x", playerInId="nobody"),
        _item("EventIncidentAssistance", "x", linkedIncidents=["nothing", "x"]),
        {"__typename": "EventIncidentGoal", "incident": {"id": "x", "minute": "5'"}},
    ],
    ids=["minute", "id", "sub-in", "sub-out", "assist", "reasons"],
)
def test_made_up_broken_known_kind_raises_with_its_position(broken: dict[str, Any]) -> None:
    body = _made_up(_item("EventIncidentYellowCard", "ok"), broken)
    with pytest.raises(SourceFormatError) as caught:
        _run(body)
    assert "position 1" in str(caught.value)
    assert SECRET not in str(caught.value)
    assert caught.value.__context__ is None


def test_made_up_unknown_side_raises() -> None:
    with pytest.raises(SourceFormatError, match="position 0"):
        _run(_made_up(_item("EventIncidentYellowCard", "a"), side="MIDDLE"))


def test_team_name_that_disagrees_with_the_sample_raises() -> None:
    with pytest.raises(SourceFormatError, match="participant at position 0"):
        parse_match_events(
            _response(_sample(FINISHED)),
            match_id="tUkaf7Sj",
            home_team_name="Betis",
            away_team_name="Atl. Madrid",
        )


def test_made_up_without_names_swapped_parameters_swap_the_team() -> None:
    body = _made_up(_item("EventIncidentYellowCard", "a"))
    assert _run(body, "One", "Two").records[0].team_name == "One"
    assert _run(body, "Two", "One").records[0].team_name == "Two"


def test_no_content_answer_is_a_valid_empty_result() -> None:
    result = parse_match_events(
        _response(b"", status=204), match_id="m", home_team_name="A", away_team_name="B"
    )
    assert result.is_empty
