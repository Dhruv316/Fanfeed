"""Schema tests for the match event models.

Every value in this file is MADE UP FOR A SCHEMA TEST. None of it comes from a real source.
"""

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from fanfeed.domain import (
    CardColour,
    CardEvent,
    EventStatus,
    EventType,
    GoalEvent,
    Source,
    SubstitutionEvent,
    parse_match_event,
)

_WHEN = datetime(2026, 8, 15, 14, 30, tzinfo=UTC)


def _common(**overrides: Any) -> dict[str, Any]:
    # MADE UP FOR A SCHEMA TEST
    data: dict[str, Any] = {
        "match_id": "test-match-1",
        "minute": 23,
        "team_id": "test-team-a",
        "source": Source.FLASHSCORE,
        "dedupe_key": "test-key-1",
        "updated_at": _WHEN,
    }
    data.update(overrides)
    return data


def _goal(**overrides: Any) -> dict[str, Any]:
    # MADE UP FOR A SCHEMA TEST
    return _common(**{"type": "goal", "player_name": "Test Player One", **overrides})


def _card(**overrides: Any) -> dict[str, Any]:
    # MADE UP FOR A SCHEMA TEST
    return _common(
        **{"type": "card", "player_name": "Test Player Two", "colour": "yellow", **overrides}
    )


def _substitution(**overrides: Any) -> dict[str, Any]:
    # MADE UP FOR A SCHEMA TEST
    return _common(
        **{
            "type": "substitution",
            "player_on_name": "Test Player Three",
            "player_off_name": "Test Player Four",
            **overrides,
        }
    )


# Valid events


def test_goal_with_and_without_assist() -> None:
    plain = GoalEvent.model_validate(_goal())
    assisted = GoalEvent.model_validate(_goal(assist_player_name="Test Player Five"))
    assert plain.type is EventType.GOAL
    assert plain.assist_player_name is None
    assert assisted.assist_player_name == "Test Player Five"
    assert plain.status is EventStatus.VALID


@pytest.mark.parametrize("colour", [CardColour.YELLOW, CardColour.RED])
def test_card_with_each_colour(colour: CardColour) -> None:
    card = CardEvent.model_validate(_card(colour=colour))
    assert card.type is EventType.CARD
    assert card.colour is colour


def test_substitution_has_player_on_and_off() -> None:
    sub = SubstitutionEvent.model_validate(_substitution())
    assert sub.type is EventType.SUBSTITUTION
    assert sub.player_on_name == "Test Player Three"
    assert sub.player_off_name == "Test Player Four"


def test_event_can_be_voided() -> None:
    goal = GoalEvent.model_validate(_goal(status="voided"))
    assert goal.status is EventStatus.VOIDED


def test_event_with_added_time() -> None:
    goal = GoalEvent.model_validate(_goal(minute=45, added_time=2))
    assert (goal.minute, goal.added_time) == (45, 2)


def test_models_can_be_built_directly_without_type() -> None:
    data = _goal()
    del data["type"]
    assert GoalEvent.model_validate(data).type is EventType.GOAL


# Invalid combinations


def test_goal_cannot_have_a_card_colour() -> None:
    with pytest.raises(ValidationError):
        GoalEvent.model_validate(_goal(colour="red"))


def test_goal_cannot_have_substitution_players() -> None:
    with pytest.raises(ValidationError):
        GoalEvent.model_validate(_goal(player_on_name="Test Player Three"))


def test_card_cannot_have_an_assist() -> None:
    with pytest.raises(ValidationError):
        CardEvent.model_validate(_card(assist_player_name="Test Player Five"))


def test_card_needs_a_colour() -> None:
    data = _card()
    del data["colour"]
    with pytest.raises(ValidationError) as info:
        CardEvent.model_validate(data)
    assert {error["loc"][0] for error in info.value.errors()} == {"colour"}


def test_card_colour_must_be_yellow_or_red() -> None:
    with pytest.raises(ValidationError):
        CardEvent.model_validate(_card(colour="green"))


def test_substitution_needs_both_players() -> None:
    for missing in ("player_on_name", "player_off_name"):
        data = _substitution()
        del data[missing]
        with pytest.raises(ValidationError) as info:
            SubstitutionEvent.model_validate(data)
        assert {error["loc"][0] for error in info.value.errors()} == {missing}


def test_substitution_has_no_single_player_name() -> None:
    with pytest.raises(ValidationError):
        SubstitutionEvent.model_validate(_substitution(player_name="Test Player One"))


def test_substitution_players_must_differ() -> None:
    with pytest.raises(ValidationError):
        SubstitutionEvent.model_validate(_substitution(player_off_name=" test player three "))


def test_goal_scorer_cannot_assist_their_own_goal() -> None:
    with pytest.raises(ValidationError):
        GoalEvent.model_validate(_goal(assist_player_name="TEST PLAYER ONE"))


def test_model_rejects_the_type_of_another_event() -> None:
    with pytest.raises(ValidationError):
        GoalEvent.model_validate(_goal(type="card"))


# Shared rules


@pytest.mark.parametrize("build", [_goal, _card, _substitution])
def test_negative_minute_is_rejected(build: Any) -> None:
    with pytest.raises(ValidationError):
        parse_match_event(build(minute=-1))


@pytest.mark.parametrize("build", [_goal, _card, _substitution])
def test_added_time_must_be_positive(build: Any) -> None:
    with pytest.raises(ValidationError):
        parse_match_event(build(added_time=0))


@pytest.mark.parametrize("build", [_goal, _card, _substitution])
def test_naive_datetime_is_rejected(build: Any) -> None:
    with pytest.raises(ValidationError):
        parse_match_event(build(updated_at=datetime(2026, 8, 15, 14, 30)))


@pytest.mark.parametrize("build", [_goal, _card, _substitution])
def test_blank_dedupe_key_is_rejected(build: Any) -> None:
    with pytest.raises(ValidationError):
        parse_match_event(build(dedupe_key="  "))


@pytest.mark.parametrize("build", [_goal, _card, _substitution])
def test_required_common_fields_are_really_required(build: Any) -> None:
    required = {"match_id", "minute", "team_id", "source", "dedupe_key", "updated_at"}
    for field in required:
        data = build()
        del data[field]
        with pytest.raises(ValidationError) as info:
            parse_match_event(data)
        assert {error["loc"][-1] for error in info.value.errors()} == {field}


@pytest.mark.parametrize("build", [_goal, _card, _substitution])
def test_unknown_status_is_rejected(build: Any) -> None:
    with pytest.raises(ValidationError):
        parse_match_event(build(status="deleted"))


def test_event_is_immutable() -> None:
    goal = GoalEvent.model_validate(_goal())
    with pytest.raises(ValidationError):
        goal.__setattr__("status", EventStatus.VOIDED)


# parse_match_event


def test_parse_picks_the_model_from_the_type() -> None:
    assert isinstance(parse_match_event(_goal()), GoalEvent)
    assert isinstance(parse_match_event(_card()), CardEvent)
    assert isinstance(parse_match_event(_substitution()), SubstitutionEvent)


def test_parse_accepts_an_existing_event() -> None:
    goal = GoalEvent.model_validate(_goal())
    assert parse_match_event(goal) == goal


def test_parse_rejects_missing_or_unknown_type() -> None:
    no_type = _goal()
    del no_type["type"]
    with pytest.raises(ValidationError):
        parse_match_event(no_type)
    with pytest.raises(ValidationError):
        parse_match_event(_goal(type="penalty"))


def test_parse_rejects_fields_of_the_wrong_type() -> None:
    with pytest.raises(ValidationError):
        parse_match_event(_common(type="card", player_name="Test Player Two", colour="red", x=1))
    with pytest.raises(ValidationError):
        parse_match_event(_common(type="goal", colour="red", player_name="Test Player One"))


def test_json_round_trip_keeps_the_event() -> None:
    original = parse_match_event(
        _goal(assist_player_name="Test Player Five", minute=90, added_time=3)
    )
    as_json = original.model_dump(mode="json")
    assert as_json["type"] == "goal"
    assert as_json["updated_at"].startswith("2026-08-15T14:30:00")
    assert parse_match_event(as_json) == original
