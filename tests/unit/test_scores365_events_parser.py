"""365Scores `parse_scores365_match_events` (A17b step 2). Offline.

REAL samples (tests/fixtures/scores365, read only): the game data of the FINISHED game 4750769
(Atletico Madrid v Real Betis, 22 events) and of the LIVE game 4741992 (Arsenal v Manchester City,
4 events). Everything marked MADE UP is invented test data built inside the tests, never saved as
a file.

How the independent counts were made: plain `json.loads` over `game.events` (and, as a second way,
`str.count` over the raw text), grouped by `eventType.id` and `eventType.subTypeId`. They do not
use the readers, the mapping table or the parser. The step 1 tests (the table, the minute, the
team side) are in `test_scores365_event_mapping.py` and are not repeated here.

Hand-checked events were read from the raw sample (file and place in each comment), not taken from
the parser's output.
"""

import copy
import hashlib
import json
import pickle
import socket
import time
import tracemalloc
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import CardColour, EventType, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.fetch_and_parse import parse_response
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import CardRecord, EventRecord, GoalRecord, SubstitutionRecord
from fanfeed.sources.scores365.event_minute import read_event_minute
from fanfeed.sources.scores365.event_side import Scores365SideError
from fanfeed.sources.scores365.events_parser import (
    Scores365EventError,
    parse_scores365_match_events,
)
from fanfeed.sources.scores365.game_minute import Scores365MinuteError
from tests.unit.conftest import SCORES365_SAMPLES

FETCHED_AT = datetime(2031, 5, 6, 7, 8, 9, tzinfo=UTC)  # MADE UP: proves no clock is read
SECRET = "SECRET-BODY-TOKEN-4711"

FINISHED = "match_detail_finished_20261211-103835.json"
LIVE = "match_detail_live_20261129-164915.json"
ATLETICO = "Atletico Madrid"
BETIS = "Real Betis"
ARSENAL = "Arsenal"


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


def _parse_real(
    name: str, home: str | None = None, away: str | None = None
) -> ParseResult[EventRecord]:
    body = _sample(name).read_bytes()
    return parse_scores365_match_events(_response(body), home_team_name=home, away_team_name=away)


def _raw_game(name: str) -> dict[str, Any]:
    """The `game` object of a real game data answer, read with plain json."""
    game = json.loads(_sample(name).read_bytes())["game"]
    assert isinstance(game, dict)
    return game


def _raw_events(name: str) -> list[dict[str, Any]]:
    events = _raw_game(name)["events"]
    assert isinstance(events, list)
    return events


# ---------------------------------------------------------------- expected records


def _goal(
    match: str,
    minute: int,
    team: str,
    player: str,
    player_id: str,
    assist: str | None = None,
    assist_id: str | None = None,
    added: int | None = None,
) -> GoalRecord:
    return GoalRecord(
        source=Source.SCORES365,
        fetched_at=FETCHED_AT,
        match_id=match,
        minute=minute,
        added_time=added,
        team_name=team,
        player_name=player,
        source_player_id=player_id,
        assist_player_name=assist,
        assist_source_player_id=assist_id,
    )


def _card(
    match: str,
    minute: int,
    team: str,
    player: str,
    player_id: str,
    added: int | None = None,
) -> CardRecord:
    return CardRecord(
        source=Source.SCORES365,
        fetched_at=FETCHED_AT,
        match_id=match,
        minute=minute,
        added_time=added,
        team_name=team,
        player_name=player,
        source_player_id=player_id,
        colour=CardColour.YELLOW,
    )


def _sub(
    match: str, minute: int, team: str, on: tuple[str, str], off: tuple[str, str]
) -> SubstitutionRecord:
    return SubstitutionRecord(
        source=Source.SCORES365,
        fetched_at=FETCHED_AT,
        match_id=match,
        minute=minute,
        team_name=team,
        player_on_name=on[0],
        player_on_source_id=on[1],
        player_off_name=off[0],
        player_off_source_id=off[1],
    )


# ---------------------------------------------------------------- REAL: counts and score


def _independent_counts(events: list[dict[str, Any]]) -> Counter[str]:
    """Record counts per kind that the parser must give, counted from the raw entries.

    A goal is `eventType.id` 1 with sub type 1 or 3; a card is id 2 (sub type -1) unless the
    entry says `notInPlay`; a substitution is id 1000. Everything else (here: the VAR entry
    `Goal Disallowed`, id 11) and the coach card are not records.
    """
    counts: Counter[str] = Counter()
    for event in events:
        kind = event["eventType"]
        key = (kind["id"], kind["subTypeId"])
        if key in {(1, 1), (1, 3)}:
            counts["goal"] += 1
        elif key == (2, -1) and not event.get("notInPlay"):
            counts["card"] += 1
        elif key == (1000, -1):
            counts["substitution"] += 1
    return counts


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (FINISHED, {"goal": 11, "card": 2, "substitution": 9}),
        (LIVE, {"card": 2}),
    ],
)
def test_event_counts_per_kind_equal_an_independent_count(
    name: str, expected: dict[str, int]
) -> None:
    result = _parse_real(name)
    by_kind = Counter(record.type.value for record in result.records)
    assert by_kind == Counter(_independent_counts(_raw_events(name)))
    assert by_kind == Counter(expected)  # also written down from reading the raw text by hand


def test_event_counts_equal_a_second_count_over_the_raw_text() -> None:
    text = _sample(FINISHED).read_text(encoding="utf-8")
    goals = text.count('"eventType":{"id":1,"name":"Goal","subTypeId":')
    cards = text.count('"eventType":{"id":2,"name":"Yellow Card"')
    subs = text.count('"eventType":{"id":1000,"name":"Substitution"')
    result = _parse_real(FINISHED)
    by_kind = Counter(record.type for record in result.records)
    assert (goals, cards, subs) == (11, 2, 9)
    assert (by_kind[EventType.GOAL], by_kind[EventType.CARD], by_kind[EventType.SUBSTITUTION]) == (
        goals,
        cards,
        subs,
    )


@pytest.mark.parametrize(
    ("name", "teams", "hint"),
    [
        # EXTERNAL HINT (not from the repo, a hint only): the finished match ended Atletico
        # Madrid 5, Real Betis 6. The sample's own score is checked first.
        (FINISHED, (ATLETICO, BETIS), (5, 6)),
        (LIVE, (ARSENAL, "Manchester City"), (0, 0)),
    ],
)
def test_goal_events_per_team_equal_the_score_of_the_same_sample(
    name: str, teams: tuple[str, str], hint: tuple[int, int]
) -> None:
    game = _raw_game(name)
    # The score as the sample writes it (floats such as 5.0), read with plain json.
    score = (int(game["homeCompetitor"]["score"]), int(game["awayCompetitor"]["score"]))
    assert (game["homeCompetitor"]["name"], game["awayCompetitor"]["name"]) == teams
    goals = Counter(r.team_name for r in _parse_real(name).records if isinstance(r, GoalRecord))
    assert (goals[teams[0]], goals[teams[1]]) == score == hint
    # No mismatch was found in either sample: the finished sample has no own goal in it.


def test_no_event_is_silently_dropped() -> None:
    for name in (FINISHED, LIVE):
        result = _parse_real(name)
        assert len(result.records) + result.skipped == len(_raw_events(name))
        assert len(result.warnings) == result.skipped


# ---------------------------------------------------------------- REAL: hand-checked events

FINISHED_ID = "4750769"


@pytest.mark.parametrize(
    ("index", "expected"),
    [
        # match_detail_finished_20261211-103835.json, game.events[0] (order 1), the FIRST event of
        # the match: eventType 1/1 "Goal"/"Field Goal", competitorId 134 (homeCompetitor, Atletico
        # Madrid), gameTime 6.0, addedTime 0, playerId 64497047 (members: "Marc Pubill"),
        # extraPlayers [5533521] ("Lee Kang-in").
        (
            0,
            _goal(
                FINISHED_ID,
                6,
                ATLETICO,
                "Marc Pubill",
                "64497047",
                "Lee Kang-in",
                "5533521",
            ),
        ),
        # game.events[2] (order 3): 1/1 goal, competitorId 146 (awayCompetitor, Real Betis),
        # gameTime 39.0, playerId 106049 ("Isco"), extraPlayers [435115] ("Hector Bellerin").
        (2, _goal(FINISHED_ID, 39, BETIS, "Isco", "106049", "Hector Bellerin", "435115")),
        # game.events[6] (order 7): 1000/-1 "Substitution", competitorId 134, gameTime 56.0,
        # playerId 79718 ("Koke") comes on, extraPlayers [63125761] ("Pablo Barrios") goes off.
        (
            6,
            _sub(
                FINISHED_ID,
                56,
                ATLETICO,
                ("Koke", "79718"),
                ("Pablo Barrios", "63125761"),
            ),
        ),
        # game.events[16] (order 17): 2/-1 "Yellow Card", competitorId 146, gameTime 78.0,
        # playerId 158746 ("Marc Bartra"), no extraPlayers key.
        (16, _card(FINISHED_ID, 78, BETIS, "Marc Bartra", "158746")),
        # game.events[17] (order 18): 1/3 "Goal"/"Penalty", competitorId 134, gameTime 81.0,
        # playerId 527341 ("Alex Grimaldo"), NO extraPlayers key: the assist stays empty.
        (17, _goal(FINISHED_ID, 81, ATLETICO, "Alex Grimaldo", "527341")),
        # game.events[18] (order 19): 1/1 goal, competitorId 146, gameTime 86.0, playerId
        # 30121643 ("Troy Parrott"), extraPlayers [584859] ("Dani Ceballos").
        (
            18,
            _goal(
                FINISHED_ID,
                86,
                BETIS,
                "Troy Parrott",
                "30121643",
                "Dani Ceballos",
                "584859",
            ),
        ),
        # game.events[20] (order 21): 2/-1 yellow card, competitorId 146, gameTime 90.0,
        # addedTime 5 (display "90'"), playerId 584859 ("Dani Ceballos"): minute 90, added 5.
        (20, _card(FINISHED_ID, 90, BETIS, "Dani Ceballos", "584859", added=5)),
        # game.events[21] (order 22), the LAST event of the match: 1/1 goal, competitorId 146,
        # gameTime 90.0, addedTime 9, playerId 62694855 ("Abde Ezzalzouli"), extraPlayers
        # [6438371] ("Antony").
        (
            21,
            _goal(
                FINISHED_ID,
                90,
                BETIS,
                "Abde Ezzalzouli",
                "62694855",
                "Antony",
                "6438371",
                added=9,
            ),
        ),
    ],
)
def test_hand_checked_events_of_the_finished_match(index: int, expected: EventRecord) -> None:
    result = _parse_real(FINISHED)
    assert len(result.records) == 22  # no entry of this sample is skipped: index = position
    assert result.records[index] == expected


def test_hand_checked_events_of_the_live_match() -> None:
    # match_detail_live_20261129-164915.json, game.events: [0] 11/25 "Goal Disallowed"/"Var"
    # (no playerId), [1] 2/-1 yellow card playerId 50424606 ("Riccardo Calafiori"), competitorId
    # 104 (homeCompetitor, Arsenal), gameTime 12.0; [2] yellow card playerId 562084 ("Mikel
    # Merino"), 13.0; [3] yellow card playerId 82034 ("Mikel Arteta"), 14.0, `notInPlay` true.
    result = _parse_real(LIVE)
    assert result.records == (
        _card("4741992", 12, ARSENAL, "Riccardo Calafiori", "50424606"),
        _card("4741992", 13, ARSENAL, "Mikel Merino", "562084"),
    )
    assert result.skipped == 2
    assert result.warnings == (
        "skipped entry at position 0: a kind seen in a sample and not mapped"
        " (type id 11, sub type id 25)",
        "skipped entry at position 3: a card marked not in play",
    )


def test_the_only_goal_without_an_assist_is_the_penalty() -> None:
    # In the raw sample 10 of the 11 goals have an `extraPlayers` key; the one without is the
    # penalty goal (events[17]). The parser must leave the assist empty there and nowhere else.
    raw = _raw_events(FINISHED)
    without = [e["order"] for e in raw if e["eventType"]["id"] == 1 and not e.get("extraPlayers")]
    assert without == [18]
    goals = [r for r in _parse_real(FINISHED).records if isinstance(r, GoalRecord)]
    empty = [g for g in goals if g.assist_player_name is None]
    assert [(g.player_name, g.assist_source_player_id) for g in empty] == [("Alex Grimaldo", None)]


def test_no_source_event_id_is_invented() -> None:
    # No sample event has an incident id (keys: addedTime, competitorId, eventType, extraPlayers,
    # gameTime, gameTimeAndStatusDisplayType, gameTimeDisplay, isMajor, num, order, playerId,
    # stageId, statusId, notInPlay). `order` and `num` are positions, not ids.
    keys = {key for name in (FINISHED, LIVE) for e in _raw_events(name) for key in e}
    assert not {key for key in keys if "id" in key.lower() and key.lower() != "playerid"} - {
        "competitorId",
        "statusId",
        "stageId",
    }
    for name in (FINISHED, LIVE):
        assert all(r.source_event_id is None for r in _parse_real(name).records)


# ---------------------------------------------------------------- REAL: order and minutes


@pytest.mark.parametrize("name", [FINISHED, LIVE])
def test_events_come_out_in_source_order(name: str) -> None:
    raw = [e for e in _raw_events(name) if e["eventType"]["id"] in {1, 2, 1000}]
    raw = [e for e in raw if not e.get("notInPlay")]
    raw_keys = [(e["gameTime"], e["playerId"]) for e in raw]
    keys: list[tuple[float, int]] = []
    for record in _parse_real(name).records:
        if isinstance(record, SubstitutionRecord):
            assert record.player_on_source_id is not None
            keys.append((float(record.minute), int(record.player_on_source_id)))
        else:
            assert record.source_player_id is not None
            keys.append((float(record.minute), int(record.source_player_id)))
    assert keys == raw_keys


def test_the_raw_order_numbers_are_one_to_n_in_file_order() -> None:
    # This is what "source order" means for the finished sample: `order` is 1..22 in the file.
    assert [e["order"] for e in _raw_events(FINISHED)] == list(range(1, 23))
    assert [e["order"] for e in _raw_events(LIVE)] == [1, 2, 3, 4]


@pytest.mark.parametrize("name", [FINISHED, LIVE])
def test_minutes_do_not_decrease_in_source_order(name: str) -> None:
    # Result of the check: no exception in either sample.
    clock = [(r.minute, r.added_time or 0) for r in _parse_real(name).records]
    assert clock == sorted(clock)
    raw = [(e["gameTime"], e["addedTime"]) for e in _raw_events(name)]
    assert raw == sorted(raw)


def test_added_time_events_are_two_in_the_finished_match() -> None:
    added = [(r.minute, r.added_time) for r in _parse_real(FINISHED).records if r.added_time]
    assert added == [(90, 5), (90, 9)]  # raw: events[20] and events[21]


# ---------------------------------------------------------------- MADE UP input

MEMBERS: list[dict[str, Any]] = [  # MADE UP
    {"id": 11, "name": "Alice Scorer"},
    {"id": 12, "name": "Bob Assister"},
    {"id": 13, "name": "Cara Keeper"},
    {"id": 14, "name": "Dan Sub"},
    {"id": 15, "name": "   "},
]
HOME_ID, AWAY_ID = 501, 502


def _event(
    kind: tuple[int, int] = (1, 1),
    competitor: int | None = HOME_ID,
    player: int | None = 11,
    extra: list[int] | None = None,
    game_time: Any = 10.0,
    added: Any = 0,
    display: Any = "10'",
    **more: Any,
) -> dict[str, Any]:
    """MADE UP event entry in the shape of the real ones (the type name holds the SECRET)."""
    event: dict[str, Any] = {
        "competitorId": competitor,
        "gameTime": game_time,
        "addedTime": added,
        "gameTimeDisplay": display,
        "playerId": player,
        "extraPlayers": extra,
        "eventType": {"id": kind[0], "name": SECRET, "subTypeId": kind[1], "subTypeName": SECRET},
    }
    event.update(more)
    return {key: value for key, value in event.items() if value is not None}


def _detail(
    events: list[Any],
    home_name: str | None = "Home FC",
    away_name: str | None = "Away FC",
    members: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    home: dict[str, Any] = {"id": HOME_ID, "score": 0.0}
    away: dict[str, Any] = {"id": AWAY_ID, "score": 0.0}
    if home_name is not None:
        home["name"] = home_name
    if away_name is not None:
        away["name"] = away_name
    return {
        "lastUpdateId": 1,
        "requestedUpdateId": -1,
        "ttl": 5,
        "game": {
            "id": 9000001,
            "homeCompetitor": home,
            "awayCompetitor": away,
            "events": events,
            "members": MEMBERS if members is None else members,
        },
    }


def _parse(
    detail: dict[str, Any], home: str | None = None, away: str | None = None
) -> ParseResult[EventRecord]:
    body = json.dumps(detail).encode("utf-8")
    return parse_scores365_match_events(_response(body), home_team_name=home, away_team_name=away)


def test_a_made_up_game_gives_the_three_record_kinds() -> None:
    result = _parse(
        _detail(
            [
                _event((1, 1), HOME_ID, 11, [12]),
                _event((2, -1), AWAY_ID, 13, game_time=20.0, display="20'"),
                _event((1000, -1), HOME_ID, 14, [11], game_time=30.0, display="30'"),
            ]
        )
    )
    assert [type(r) for r in result.records] == [GoalRecord, CardRecord, SubstitutionRecord]
    goal, card, sub = result.records
    assert isinstance(goal, GoalRecord)
    assert (goal.team_name, goal.player_name, goal.assist_player_name) == (
        "Home FC",
        "Alice Scorer",
        "Bob Assister",
    )
    assert isinstance(card, CardRecord)
    assert (card.team_name, card.colour) == ("Away FC", CardColour.YELLOW)
    assert isinstance(sub, SubstitutionRecord)
    assert (sub.player_on_name, sub.player_off_name) == ("Dan Sub", "Alice Scorer")
    assert {r.match_id for r in result.records} == {"9000001"}
    assert (result.skipped, result.warnings) == (0, ())


def test_an_unrecognised_kind_is_skipped_and_counted_never_guessed() -> None:
    result = _parse(
        _detail(
            [
                _event((1, 1)),
                _event((999, -1), game_time=11.0, display="11'"),  # unknown type
                _event((1, 999), game_time=12.0, display="12'"),  # known type, unknown sub type
                _event((11, 25), None, None, game_time=13.0, display="13'"),  # the VAR kind
                _event((2, -1), AWAY_ID, 13, game_time=14.0, display="14'"),
            ]
        )
    )
    assert [r.type for r in result.records] == [EventType.GOAL, EventType.CARD]
    assert result.skipped == 3
    assert result.warnings == (
        "skipped entry at position 1: unrecognised event kind (type id 999, sub type id -1)",
        "skipped entry at position 2: unrecognised event kind (type id 1, sub type id 999)",
        "skipped entry at position 3: a kind seen in a sample and not mapped"
        " (type id 11, sub type id 25)",
    )
    assert SECRET not in " ".join(result.warnings)


def test_a_missing_sub_type_is_an_unrecognised_kind_not_a_crash() -> None:
    entry = _event()
    del entry["eventType"]["subTypeId"]  # MADE UP
    result = _parse(_detail([entry]))
    assert (result.records, result.skipped) == ((), 1)
    assert "sub type id None" in result.warnings[0]


def test_a_non_event_item_is_counted_and_does_not_move_the_positions() -> None:
    result = _parse(_detail([None, _event()]))  # MADE UP: the first item is not an object
    assert (len(result.records), result.skipped) == (1, 1)
    assert result.warnings == ("skipped 1 items that are not event entries",)


def test_a_coach_card_is_skipped_and_a_goal_marked_not_in_play_raises() -> None:
    skipped = _parse(_detail([_event((2, -1), HOME_ID, 13, notInPlay=True)]))  # MADE UP
    assert (skipped.records, skipped.skipped) == ((), 1)
    with pytest.raises(Scores365EventError, match=r"entry 0, step flags") as caught:
        _parse(_detail([_event((1, 1), notInPlay=True)]))
    assert caught.value.step == "flags"
    with pytest.raises(Scores365EventError, match=r"entry 0, step flags"):
        _parse(_detail([_event((1000, -1), HOME_ID, 14, [11], notInPlay=True)]))


def test_no_assist_stays_absent_never_filled_in() -> None:
    extras: tuple[list[int] | None, ...] = (None, [])
    for extra in extras:
        (goal,) = _parse(_detail([_event((1, 1), extra=extra)])).records
        assert isinstance(goal, GoalRecord)
        assert (goal.assist_player_name, goal.assist_source_player_id) == (None, None)


def test_more_than_one_extra_player_warns_and_reads_the_first_only() -> None:
    result = _parse(_detail([_event((1, 1), extra=[12, 13])]))  # MADE UP
    (goal,) = result.records
    assert isinstance(goal, GoalRecord)
    assert (goal.assist_player_name, goal.assist_source_player_id) == ("Bob Assister", "12")
    assert result.warnings == ("entry 0: 2 extra players, only the first is read as the assist",)


def test_an_assist_id_without_a_member_keeps_the_id_and_warns() -> None:
    result = _parse(_detail([_event((1, 1), extra=[999])]))  # MADE UP: no member 999
    (goal,) = result.records
    assert isinstance(goal, GoalRecord)
    assert (goal.assist_player_name, goal.assist_source_player_id) == (None, "999")
    assert result.warnings == ("entry 0: the extra player has no name in the member list",)


@pytest.mark.parametrize(
    ("entry", "error", "text"),
    [
        # An unreadable minute (all MADE UP; the display text carries the SECRET once).
        (_event(game_time=6.5), Scores365MinuteError, "not a whole number"),
        (_event(game_time=None), Scores365MinuteError, "missing"),
        (_event(display=f"{SECRET}'"), Scores365MinuteError, "display text"),
        (_event(added=None), Scores365MinuteError, "added time"),
        # A side that is neither home nor away, or no side at all.
        (_event(competitor=999), Scores365SideError, "neither the home nor the away"),
        (_event(competitor=None), Scores365SideError, "neither the home nor the away"),
        # A required field missing.
        (_event((1, 1), player=None), Scores365EventError, "player"),
        (_event((2, -1), player=999), Scores365EventError, "player"),  # no such member
        (_event((2, -1), player=15), Scores365EventError, "player"),  # a blank member name
        (_event((1000, -1), HOME_ID, 14), Scores365EventError, "player going off"),
        (_event((1000, -1), HOME_ID, 14, [999]), Scores365EventError, "player going off"),
        # A record the model refuses.
        (_event((1, 1), extra=[11]), Scores365EventError, "record was refused"),
        (_event((1000, -1), HOME_ID, 14, [14]), Scores365EventError, "record was refused"),
    ],
)
def test_a_broken_known_kind_raises_with_the_position_and_never_the_body(
    entry: dict[str, Any], error: type[SourceFormatError], text: str
) -> None:
    detail = _detail([_event(), entry])  # the broken entry is at position 1, after a good one
    with pytest.raises(error, match=r"entry 1\b") as caught:
        _parse(detail)
    assert text in str(caught.value)
    assert getattr(caught.value, "position", None) == 1
    for shown in (str(caught.value), repr(caught.value)):
        assert SECRET not in shown
        assert "Alice Scorer" not in shown
        assert "Home FC" not in shown
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_the_structure_errors_of_the_reader_pass_through() -> None:
    body = json.dumps({"game": {"id": 1}}).encode()  # MADE UP: no events list
    with pytest.raises(SourceFormatError):
        parse_scores365_match_events(_response(body))
    with pytest.raises(SourceFormatError):
        parse_scores365_match_events(_response(b"not json " + SECRET.encode()))


def test_the_errors_can_be_pickled_and_copied() -> None:
    with pytest.raises(Scores365EventError) as error:
        _parse(_detail([_event((1, 1), player=None)]))
    for clone in (pickle.loads(pickle.dumps(error.value)), copy.copy(error.value)):
        assert isinstance(clone, Scores365EventError)
        assert (clone.position, clone.step) == (0, "fields")
        assert str(clone) == str(error.value)


# ---------------------------------------------------------------- team names


def test_swapped_team_names_give_swapped_names_on_the_events() -> None:
    # MADE UP payload without team names, so the caller's names are the only names.
    events = [_event((1, 1), HOME_ID), _event((1, 1), AWAY_ID, 12, game_time=20.0, display="20'")]
    detail = _detail(events, home_name=None, away_name=None)
    straight = _parse(detail, "Alpha", "Beta")
    swapped = _parse(detail, "Beta", "Alpha")
    assert [r.team_name for r in straight.records] == ["Alpha", "Beta"]
    assert [r.team_name for r in swapped.records] == ["Beta", "Alpha"]


def test_a_payload_without_names_and_no_names_given_raises() -> None:
    detail = _detail([_event()], home_name=None, away_name=None)
    with pytest.raises(Scores365SideError, match=r"entry 0"):
        _parse(detail)


def test_the_payload_names_win_and_must_equal_the_given_names() -> None:
    # REAL payload names: Atletico Madrid (home) and Real Betis (away).
    plain = _parse_real(FINISHED)
    assert _parse_real(FINISHED, ATLETICO, BETIS) == plain
    with pytest.raises(Scores365SideError, match=r"entry 0\b") as caught:
        _parse_real(FINISHED, BETIS, ATLETICO)  # swapped: disagrees with the payload
    assert caught.value.position == 0
    assert ATLETICO not in str(caught.value)
    assert BETIS not in str(caught.value)
    with pytest.raises(Scores365SideError, match=r"entry 0\b"):
        _parse(_detail([_event()]), "Other FC", "Away FC")  # MADE UP


# ---------------------------------------------------------------- contract and purity


@pytest.mark.parametrize("name", [FINISHED, LIVE])
def test_result_follows_the_a06b_contract(name: str) -> None:
    body = _sample(name).read_bytes()
    result = _parse_real(name)
    assert result.source is Source.SCORES365
    assert result.fetched_at == FETCHED_AT  # MADE UP year 2031, not now
    assert result.fetched_at.utcoffset() == FETCHED_AT.utcoffset()
    assert result.body_sha256 == hashlib.sha256(body).hexdigest()
    assert len(result.body_sha256) == 64
    assert isinstance(result.records, tuple)
    for record in result.records:
        assert record.source is Source.SCORES365
        assert record.fetched_at == FETCHED_AT
        assert record.fetched_at.tzinfo is not None
        # Every record validates against its own model again, and gives the same record.
        assert type(record).model_validate(record.model_dump()) == record


@pytest.mark.parametrize("name", [FINISHED, LIVE])
def test_the_contract_wrapper_accepts_the_result(name: str) -> None:
    raw = _response(_sample(name).read_bytes())
    assert parse_response(raw, parse_scores365_match_events) == parse_scores365_match_events(raw)


def test_the_same_input_gives_an_equal_result() -> None:
    body = _sample(FINISHED).read_bytes()
    first = parse_scores365_match_events(_response(body))
    assert first == parse_scores365_match_events(_response(body))
    assert first == parse_scores365_match_events(
        _response(body), home_team_name=ATLETICO, away_team_name=BETIS
    )


def test_the_parser_never_touches_the_network() -> None:
    body = _sample(FINISHED).read_bytes()
    with (
        patch.object(socket, "socket", side_effect=AssertionError("network used")),
        patch.object(socket, "getaddrinfo", side_effect=AssertionError("network used")),
        patch.object(socket, "create_connection", side_effect=AssertionError("network used")),
    ):
        assert parse_scores365_match_events(_response(body)).records
        assert _parse(_detail([_event()])).records


def test_the_real_samples_are_unchanged_by_the_parse() -> None:
    names = sorted(path.name for path in SCORES365_SAMPLES.iterdir() if path.is_file())
    _sample(FINISHED)
    before = {n: hashlib.sha256((SCORES365_SAMPLES / n).read_bytes()).hexdigest() for n in names}
    for name in (FINISHED, LIVE):
        _parse_real(name)
    after = {n: hashlib.sha256((SCORES365_SAMPLES / n).read_bytes()).hexdigest() for n in names}
    assert before == after


def test_the_step_one_pieces_still_agree_with_the_events() -> None:
    # The parser's minute is the step 1 minute: events[20] of the finished sample.
    minute = read_event_minute(90.0, 5, "90'", 20)
    record = _parse_real(FINISHED).records[20]
    assert (record.minute, record.added_time) == (minute.minute, minute.added_time)


def test_size_time_and_memory_of_the_largest_game_detail_sample() -> None:
    # The largest game data sample is the finished game (about 135 kB). Generous bounds: the
    # real numbers are in docs/BUILD_LOG.md. No wall-clock bound is asserted (it would be flaky).
    body = _sample(FINISHED).read_bytes()
    raw = _response(body)
    tracemalloc.start()
    try:
        started = time.perf_counter()
        result = parse_scores365_match_events(raw)
        seconds = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(result.records) == 22
    assert seconds < 5.0
    assert peak < 32 * 1024 * 1024
