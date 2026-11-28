"""Schema tests for the domain enums. Every value here is made up for a schema test."""

import pytest

from fanfeed.domain import CardColour, EventStatus, EventType, LineupRole, MatchStatus, Source


def test_match_status_is_the_provisional_set() -> None:
    assert {status.value for status in MatchStatus} == {
        "not_started",
        "live",
        "half_time",
        "finished",
        "postponed",
        "cancelled",
        "abandoned",
    }


def test_source_values() -> None:
    assert {source.value for source in Source} == {"flashscore", "rubiscore", "scores365"}


def test_other_enum_values() -> None:
    assert {value.value for value in EventType} == {"goal", "card", "substitution"}
    assert {value.value for value in EventStatus} == {"valid", "voided"}
    assert {value.value for value in CardColour} == {"yellow", "red"}
    assert {value.value for value in LineupRole} == {"starter", "bench"}


def test_enums_are_strings_and_build_from_their_value() -> None:
    assert MatchStatus("half_time") is MatchStatus.HALF_TIME
    assert isinstance(MatchStatus.LIVE, str)
    assert str(MatchStatus.LIVE) == "live"
    assert Source("scores365") is Source.SCORES365


def test_unknown_enum_value_is_rejected() -> None:
    with pytest.raises(ValueError):
        MatchStatus("suspended")
    with pytest.raises(ValueError):
        Source("somewhere_else")
