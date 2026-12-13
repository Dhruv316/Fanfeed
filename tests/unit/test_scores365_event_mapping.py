"""A17b step 1: event kind table, event minute and team side."""

import hashlib
import re
from datetime import UTC, datetime

import pytest

from fanfeed.domain.enums import CardColour, EventType, LineupRole, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.records import (
    CardRecord,
    GoalRecord,
    LineupEntryRecord,
    SubstitutionRecord,
)
from fanfeed.sources.scores365.event_kinds import (
    SEEN_BUT_UNMAPPED_EVENT_KINDS,
    GoalVariant,
    lookup_event_kind,
)
from fanfeed.sources.scores365.event_minute import read_event_minute
from fanfeed.sources.scores365.event_side import resolve_team_name
from tests.unit.conftest import SCORES365_SAMPLES

FINISHED = "match_detail_finished_20261211-103835.json"
LIVE = "match_detail_live_20261129-164915.json"
KIND = re.compile(r'"eventType":\{"id":(\d+),"name":"[^"]*","subTypeId":(-?\d+)')


def _text(name: str) -> str:
    path = SCORES365_SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is not present")
    return path.read_text(encoding="utf-8")


# Copied from the finished sample, game.events[0] and [17].
@pytest.mark.parametrize(("sub", "variant"), [(1, GoalVariant.REGULAR), (3, GoalVariant.PENALTY)])
def test_goal_rows(sub: int, variant: GoalVariant) -> None:
    row = lookup_event_kind(1, sub).row
    assert row is not None
    assert (row.event_type, row.goal_variant, row.card_colour) == (EventType.GOAL, variant, None)


def test_yellow_card_row() -> None:
    row = lookup_event_kind(2, -1).row  # finished sample, game.events[16]
    assert row is not None
    assert (row.event_type, row.card_colour) == (EventType.CARD, CardColour.YELLOW)


def test_substitution_row() -> None:
    row = lookup_event_kind(1000, -1).row  # finished sample, game.events[6]
    assert row is not None
    assert (row.event_type, row.card_colour) == (EventType.SUBSTITUTION, None)


@pytest.mark.parametrize(
    ("type_id", "sub"),
    [(11, 25), (999, -1), (1, 999), (1, None)],  # first is real (live), the rest are made up
)
def test_unrecognised_keeps_raw_values(type_id: int, sub: int | None) -> None:
    result = lookup_event_kind(type_id, sub, "made up name")
    assert not result.is_recognised
    assert (result.type_id, result.sub_type_id, result.type_name) == (type_id, sub, "made up name")


def test_every_kind_in_the_samples_is_mapped_or_listed() -> None:
    counts: dict[tuple[int, int], int] = {}
    for name in (FINISHED, LIVE):
        for type_id, sub in KIND.findall(_text(name)):
            key = (int(type_id), int(sub))
            counts[key] = counts.get(key, 0) + 1
    assert counts == {(1, 1): 10, (1, 3): 1, (2, -1): 5, (1000, -1): 9, (11, 25): 1}
    for key in counts:
        assert lookup_event_kind(*key).is_recognised or key in SEEN_BUT_UNMAPPED_EVENT_KINDS


@pytest.mark.parametrize(
    ("game_time", "added", "display", "expected"),
    [
        (6.0, 0, "6'", (6, None)),  # finished sample, events[0]
        (90.0, 5, "90'", (90, 5)),  # finished sample, events[20]
        (90.0, 9, "90'", (90, 9)),  # finished sample, events[21]
        (10.0, 0, "10'", (10, None)),  # live sample, events[0]
        (45.0, 2, "", (45, 2)),  # made up
        (0.0, 0, None, (0, None)),  # made up
    ],
)
def test_minute(
    game_time: float, added: int, display: str | None, expected: tuple[int, int | None]
) -> None:
    result = read_event_minute(game_time, added, display, 0)
    assert (result.minute, result.added_time) == expected


@pytest.mark.parametrize(
    ("game_time", "added", "display"),
    [  # all made up
        (45.0, 0, "45+2'"),
        (45.0, 0, "secret"),
        (None, 0, "6'"),
        (-1.0, 0, ""),
        (6.5, 0, ""),
        (6.0, None, "6'"),
        (6.0, -1, "6'"),
    ],
)
def test_bad_minute_names_position_only(
    game_time: float | None, added: int | None, display: str
) -> None:
    with pytest.raises(SourceFormatError, match="entry 7") as caught:
        read_event_minute(game_time, added, display, 7)
    assert "secret" not in str(caught.value)
    assert "45+2" not in str(caught.value)


def _side(competitor_id: int | None, home: str = "Home FC", away: str = "Away FC") -> str:
    return resolve_team_name(
        competitor_id,
        4,
        home_team_id=134,
        away_team_id=146,
        home_team_name=home,
        away_team_name=away,
    )


def test_both_sides_and_swapped_names() -> None:
    assert (_side(134), _side(146)) == ("Home FC", "Away FC")
    assert _side(134, "Away FC", "Home FC") == "Away FC"


def test_payload_names_are_used_alone() -> None:
    name = resolve_team_name(
        146,
        0,
        home_team_id=134,
        away_team_id=146,
        payload_home_name="Atletico Madrid",  # finished sample, homeCompetitor
        payload_away_name="Real Betis",
    )
    assert name == "Real Betis"


@pytest.mark.parametrize("competitor_id", [999, None])  # made up
def test_unknown_side(competitor_id: int | None) -> None:
    with pytest.raises(SourceFormatError, match="entry 4"):
        _side(competitor_id)


def test_payload_disagreement() -> None:
    with pytest.raises(SourceFormatError, match="entry 4") as caught:
        resolve_team_name(
            134,
            4,
            home_team_id=134,
            away_team_id=146,
            home_team_name="Home FC",
            away_team_name="Away FC",
            payload_home_name="Other FC",  # made up
            payload_away_name="Away FC",
        )
    assert "Other FC" not in str(caught.value)


def test_old_record_forms_still_work_and_new_fields_default() -> None:
    base = {
        "source": Source.SCORES365,
        "fetched_at": datetime(2026, 12, 11, tzinfo=UTC),
        "match_id": "1",
        "team_name": "Home FC",
    }
    goal = GoalRecord.model_validate({**base, "minute": 1, "player_name": "A"})
    card = CardRecord.model_validate(
        {**base, "minute": 1, "player_name": "A", "colour": CardColour.YELLOW}
    )
    sub = SubstitutionRecord.model_validate(
        {**base, "minute": 1, "player_on_name": "A", "player_off_name": "B"}
    )
    entry = LineupEntryRecord.model_validate(
        {**base, "player_name": "A", "role": LineupRole.STARTER}
    )
    assert (goal.source_player_id, goal.assist_source_player_id) == (None, None)
    assert card.source_player_id is None
    assert (sub.player_on_source_id, sub.player_off_source_id) == (None, None)
    assert (entry.source_player_id, entry.shirt_number, entry.position) == (None, None, None)


def test_samples_are_not_changed_by_reading() -> None:
    path = SCORES365_SAMPLES / FINISHED
    _text(FINISHED)
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    _text(FINISHED)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
