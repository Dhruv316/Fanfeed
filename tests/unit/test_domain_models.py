"""Schema tests for League, Team, Match, PlayerRating and LineupEntry.

Every value in this file is MADE UP FOR A SCHEMA TEST. None of it comes from a real source.
"""

from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest
from pydantic import ValidationError

from fanfeed.domain import (
    RATING_RANGE,
    League,
    LineupEntry,
    LineupRole,
    Match,
    MatchStatus,
    PlayerRating,
    Source,
    Team,
)

_KICKOFF = datetime(2026, 8, 15, 14, 0, tzinfo=UTC)


def _match_data(**overrides: Any) -> dict[str, Any]:
    # MADE UP FOR A SCHEMA TEST
    data: dict[str, Any] = {
        "id": "test-match-1",
        "league_id": "test-league-1",
        "kickoff": _KICKOFF,
        "home_team_id": "test-team-a",
        "away_team_id": "test-team-b",
        "status": MatchStatus.LIVE,
        "minute": 45,
        "added_time": 2,
        "home_score": 1,
        "away_score": 0,
        "source": Source.FLASHSCORE,
        "updated_at": _KICKOFF + timedelta(minutes=50),
    }
    data.update(overrides)
    return data


def _rating_data(**overrides: Any) -> dict[str, Any]:
    # MADE UP FOR A SCHEMA TEST
    data: dict[str, Any] = {
        "match_id": "test-match-1",
        "team_id": "test-team-a",
        "player_name": "Test Player One",
        "rating": 7.4,
        "source": Source.RUBISCORE,
        "updated_at": _KICKOFF,
    }
    data.update(overrides)
    return data


def _lineup_data(**overrides: Any) -> dict[str, Any]:
    # MADE UP FOR A SCHEMA TEST
    data: dict[str, Any] = {
        "match_id": "test-match-1",
        "team_id": "test-team-a",
        "player_name": "Test Player One",
        "role": LineupRole.STARTER,
        "source": Source.FLASHSCORE,
        "updated_at": _KICKOFF,
    }
    data.update(overrides)
    return data


# League and Team


def test_league_and_team_build() -> None:
    league = League.model_validate({"id": "test-league-1", "name": "Test League"})
    team = Team.model_validate({"id": " test-team-a ", "name": "Test Team A"})
    assert league.name == "Test League"
    assert team.id == "test-team-a"


@pytest.mark.parametrize("model", [League, Team])
def test_league_and_team_need_id_and_name(model: type[League] | type[Team]) -> None:
    with pytest.raises(ValidationError) as info:
        model.model_validate({})
    missing = {error["loc"][0] for error in info.value.errors()}
    assert missing == {"id", "name"}


def test_blank_id_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Team.model_validate({"id": "   ", "name": "Test Team A"})


# Match


def test_match_builds_with_all_fields() -> None:
    match = Match.model_validate(_match_data())
    assert match.status is MatchStatus.LIVE
    assert (match.minute, match.added_time) == (45, 2)
    assert (match.home_score, match.away_score) == (1, 0)
    assert match.source is Source.FLASHSCORE


def test_not_started_match_needs_no_minute_or_score() -> None:
    match = Match.model_validate(
        _match_data(
            status="not_started",
            minute=None,
            added_time=None,
            home_score=None,
            away_score=None,
        )
    )
    assert match.status is MatchStatus.NOT_STARTED
    assert match.minute is None
    assert match.home_score is None


def test_match_required_fields_are_really_required() -> None:
    with pytest.raises(ValidationError) as info:
        Match.model_validate({})
    missing = {error["loc"][0] for error in info.value.errors()}
    assert missing == {
        "id",
        "league_id",
        "kickoff",
        "home_team_id",
        "away_team_id",
        "status",
        "source",
        "updated_at",
    }


@pytest.mark.parametrize("field", ["kickoff", "updated_at"])
def test_match_naive_datetime_is_rejected(field: str) -> None:
    naive = datetime(2026, 8, 15, 14, 0)
    with pytest.raises(ValidationError):
        Match.model_validate(_match_data(**{field: naive}))


def test_match_naive_datetime_string_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Match.model_validate(_match_data(kickoff="2026-08-15T14:00:00"))


def test_match_number_is_not_read_as_a_timestamp() -> None:
    with pytest.raises(ValidationError):
        Match.model_validate(_match_data(kickoff=1786802400))


def test_match_aware_datetime_is_converted_to_utc() -> None:
    plus_five_thirty = timezone(timedelta(hours=5, minutes=30))
    local = datetime(2026, 8, 15, 19, 30, tzinfo=plus_five_thirty)
    match = Match.model_validate(_match_data(kickoff=local))
    assert match.kickoff == _KICKOFF
    assert match.kickoff.utcoffset() == timedelta(0)


def test_match_iso_string_with_offset_is_stored_in_utc() -> None:
    match = Match.model_validate(_match_data(kickoff="2026-08-15T16:00:00+02:00"))
    assert match.kickoff == _KICKOFF
    assert match.kickoff.utcoffset() == timedelta(0)


@pytest.mark.parametrize("field", ["home_score", "away_score"])
def test_match_negative_score_is_rejected(field: str) -> None:
    with pytest.raises(ValidationError):
        Match.model_validate(_match_data(**{field: -1}))


def test_match_negative_minute_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Match.model_validate(_match_data(minute=-1))


def test_match_added_time_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        Match.model_validate(_match_data(added_time=0))


def test_match_added_time_needs_a_minute() -> None:
    with pytest.raises(ValidationError):
        Match.model_validate(_match_data(minute=None, added_time=2))


def test_match_score_must_be_a_pair() -> None:
    with pytest.raises(ValidationError):
        Match.model_validate(_match_data(away_score=None))


def test_match_teams_must_differ() -> None:
    with pytest.raises(ValidationError):
        Match.model_validate(_match_data(away_team_id="test-team-a"))


def test_match_unknown_status_and_source_are_rejected() -> None:
    with pytest.raises(ValidationError):
        Match.model_validate(_match_data(status="suspended"))
    with pytest.raises(ValidationError):
        Match.model_validate(_match_data(source="somewhere_else"))


def test_match_unknown_field_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Match.model_validate(_match_data(attendance=1000))


def test_match_is_immutable() -> None:
    match = Match.model_validate(_match_data())
    with pytest.raises(ValidationError):
        match.__setattr__("home_score", 5)


# PlayerRating


def test_rating_builds() -> None:
    rating = PlayerRating.model_validate(_rating_data())
    assert rating.rating == 7.4
    assert rating.source is Source.RUBISCORE


@pytest.mark.parametrize("value", [RATING_RANGE[0], RATING_RANGE[1]])
def test_rating_range_limits_are_accepted(value: float) -> None:
    assert PlayerRating.model_validate(_rating_data(rating=value)).rating == value


@pytest.mark.parametrize(
    "value",
    [RATING_RANGE[0] - 0.1, RATING_RANGE[1] + 0.1, float("nan"), float("inf"), float("-inf")],
)
def test_rating_outside_range_is_rejected(value: float) -> None:
    with pytest.raises(ValidationError):
        PlayerRating.model_validate(_rating_data(rating=value))


def test_rating_naive_datetime_is_rejected() -> None:
    with pytest.raises(ValidationError):
        PlayerRating.model_validate(_rating_data(updated_at=datetime(2026, 8, 15, 14, 0)))


def test_rating_requires_source_and_updated_at() -> None:
    data = _rating_data()
    del data["source"]
    del data["updated_at"]
    with pytest.raises(ValidationError) as info:
        PlayerRating.model_validate(data)
    assert {error["loc"][0] for error in info.value.errors()} == {"source", "updated_at"}


# LineupEntry


@pytest.mark.parametrize("role", [LineupRole.STARTER, LineupRole.BENCH])
def test_lineup_entry_builds_for_each_role(role: LineupRole) -> None:
    entry = LineupEntry.model_validate(_lineup_data(role=role))
    assert entry.role is role


def test_lineup_entry_role_builds_from_text() -> None:
    assert LineupEntry.model_validate(_lineup_data(role="bench")).role is LineupRole.BENCH


def test_lineup_entry_shirt_number_and_position_are_optional() -> None:
    entry = LineupEntry.model_validate(_lineup_data())
    assert entry.shirt_number is None
    assert entry.position is None


def test_lineup_entry_keeps_shirt_number_and_position_when_given() -> None:
    entry = LineupEntry.model_validate(_lineup_data(shirt_number=9, position="Test Position"))
    assert entry.shirt_number == 9
    assert entry.position == "Test Position"


@pytest.mark.parametrize("number", [0, -3])
def test_lineup_entry_bad_shirt_number_is_rejected(number: int) -> None:
    with pytest.raises(ValidationError):
        LineupEntry.model_validate(_lineup_data(shirt_number=number))


def test_lineup_entry_blank_position_is_rejected() -> None:
    with pytest.raises(ValidationError):
        LineupEntry.model_validate(_lineup_data(position="  "))


def test_lineup_entry_unknown_role_is_rejected() -> None:
    with pytest.raises(ValidationError):
        LineupEntry.model_validate(_lineup_data(role="coach"))


def test_lineup_entry_required_fields_are_really_required() -> None:
    with pytest.raises(ValidationError) as info:
        LineupEntry.model_validate({})
    missing = {error["loc"][0] for error in info.value.errors()}
    assert missing == {"match_id", "team_id", "player_name", "role", "source", "updated_at"}


def test_lineup_entry_naive_datetime_is_rejected() -> None:
    with pytest.raises(ValidationError):
        LineupEntry.model_validate(_lineup_data(updated_at=datetime(2026, 8, 15, 14, 0)))
