"""Source-level records (A06b-1). All values are MADE UP; no real sample is used."""

from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest
from pydantic import ValidationError

from fanfeed.domain.enums import CardColour, EventType, LineupRole, MatchStatus, Source
from fanfeed.sources.records import (
    CardRecord,
    FixtureRecord,
    GoalRecord,
    LineupEntryRecord,
    LiveStateRecord,
    MatchRecord,
    PlayerRatingRecord,
    SourceMatchRef,
    SubstitutionRecord,
)

FETCHED = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
BASE: dict[str, Any] = {"source": Source.FLASHSCORE, "fetched_at": FETCHED, "match_id": "m-1"}


def fixture(**changes: Any) -> FixtureRecord:
    data: dict[str, Any] = {
        **BASE,
        "league_name": "Made-up League",
        "kickoff": datetime(2026, 12, 1, 15, 0, tzinfo=UTC),
        "home_team_name": "Alpha FC",
        "away_team_name": "Beta United",
        "status": MatchStatus.NOT_STARTED,
    }
    data.update(changes)
    return FixtureRecord(**data)


def live(**changes: Any) -> LiveStateRecord:
    return LiveStateRecord(**{**BASE, "status": MatchStatus.LIVE, **changes})


def goal(**changes: Any) -> GoalRecord:
    data = {**BASE, "minute": 10, "team_name": "Alpha FC", "player_name": "A. Player", **changes}
    return GoalRecord(**data)


def test_a_minimal_fixture_is_valid_and_optional_fields_stay_empty() -> None:
    record = fixture()
    assert record.source_league_id is None
    assert record.home_source_team_id is None
    assert record.raw_status is None
    assert record.home_score is None
    assert record.away_score is None


def test_a_full_fixture_keeps_the_source_ids_as_text_and_the_raw_status() -> None:
    record = fixture(
        source_league_id="L9",
        home_source_team_id="t1",
        away_source_team_id="t2",
        raw_status="  NS ",
        home_score=0,
        away_score=0,
    )
    assert (record.source_league_id, record.home_source_team_id) == ("L9", "t1")
    assert record.raw_status == "NS"
    assert record.home_score == 0


@pytest.mark.parametrize(
    "missing",
    ["source", "fetched_at", "match_id", "league_name", "kickoff", "home_team_name", "status"],
)
def test_a_fixture_needs_every_required_field(missing: str) -> None:
    data: dict[str, Any] = {
        **BASE,
        "league_name": "L",
        "kickoff": datetime(2026, 12, 1, tzinfo=UTC),
        "home_team_name": "A",
        "away_team_name": "B",
        "status": MatchStatus.LIVE,
    }
    del data[missing]
    with pytest.raises(ValidationError):
        FixtureRecord(**data)


def test_away_team_is_required_too() -> None:
    with pytest.raises(ValidationError):
        FixtureRecord(
            **BASE,
            league_name="L",
            kickoff=FETCHED,
            home_team_name="A",
            status=MatchStatus.LIVE,
        )


@pytest.mark.parametrize(
    "bad",
    [
        {"match_id": 12},
        {"match_id": "  "},
        {"league_name": ""},
        {"home_team_name": "alpha fc", "away_team_name": "ALPHA FC"},
        {"home_source_team_id": "t1", "away_source_team_id": "t1"},
        {"home_score": 1},
        {"away_score": 1},
        {"home_score": -1, "away_score": 0},
        {"home_score": "1", "away_score": 0},
        {"home_score": True, "away_score": 0},
        {"status": "playing"},
        {"unknown_field": 1},
    ],
)
def test_bad_fixture_values_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        fixture(**bad)


@pytest.mark.parametrize("field", ["fetched_at", "kickoff"])
def test_a_naive_datetime_is_rejected(field: str) -> None:
    with pytest.raises(ValidationError):
        fixture(**{field: datetime(2026, 12, 1, 15, 0)})


@pytest.mark.parametrize("field", ["fetched_at", "kickoff"])
def test_a_bare_number_is_not_read_as_a_timestamp(field: str) -> None:
    with pytest.raises(ValidationError):
        fixture(**{field: 1_800_000_000})


def test_an_aware_datetime_is_converted_to_utc() -> None:
    plus_two = timezone(timedelta(hours=2))
    record = fixture(kickoff=datetime(2026, 12, 1, 17, 0, tzinfo=plus_two))
    assert record.kickoff == datetime(2026, 12, 1, 15, 0, tzinfo=UTC)
    assert record.kickoff.utcoffset() == timedelta(0)


def test_records_are_immutable() -> None:
    record = fixture()
    with pytest.raises(ValidationError):
        record.league_name = "Other"  # type: ignore[misc]


def test_live_state_allows_empty_minute_and_scores() -> None:
    record = live(status=MatchStatus.HALF_TIME)
    assert record.minute is None
    assert record.home_score is None


def test_live_state_with_added_time_and_score() -> None:
    record = live(minute=45, added_time=2, home_score=1, away_score=0, raw_status="45+2")
    assert (record.minute, record.added_time, record.raw_status) == (45, 2, "45+2")


@pytest.mark.parametrize(
    "bad",
    [
        {"added_time": 2},
        {"minute": 45, "added_time": 0},
        {"minute": -1},
        {"minute": 45.5},
        {"minute": "45"},
        {"home_score": 1},
        {"home_score": 1.5, "away_score": 0},
    ],
)
def test_bad_live_state_values_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        live(**bad)


def test_live_state_needs_a_status() -> None:
    with pytest.raises(ValidationError):
        LiveStateRecord(**BASE)


def test_a_goal_with_and_without_an_assist() -> None:
    assert goal().assist_player_name is None
    assert goal().type is EventType.GOAL
    record = goal(assist_player_name="B. Helper", source_event_id="e-1", added_time=3, minute=90)
    assert record.assist_player_name == "B. Helper"
    assert record.source_event_id == "e-1"


@pytest.mark.parametrize(
    "bad",
    [
        {"assist_player_name": "a. player"},
        {"minute": -1},
        {"minute": None},
        {"added_time": 0},
        {"team_name": ""},
        {"player_name": " "},
        {"colour": "red"},
    ],
)
def test_bad_goal_values_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        goal(**bad)


def test_a_card_needs_a_colour_and_a_known_one() -> None:
    data = {**BASE, "minute": 30, "team_name": "Beta United", "player_name": "C. Player"}
    assert CardRecord(**data, colour=CardColour.YELLOW).type is EventType.CARD
    with pytest.raises(ValidationError):
        CardRecord(**data)
    with pytest.raises(ValidationError):
        CardRecord(**data, colour="blue")
    with pytest.raises(ValidationError):
        CardRecord(**data, colour=CardColour.RED, assist_player_name="X")  # type: ignore[call-arg]


def test_a_substitution_needs_a_player_on_and_off_who_differ() -> None:
    data = {**BASE, "minute": 60, "team_name": "Alpha FC"}
    record = SubstitutionRecord(**data, player_on_name="D. On", player_off_name="E. Off")
    assert record.type is EventType.SUBSTITUTION
    with pytest.raises(ValidationError):
        SubstitutionRecord(**data, player_on_name="D. On")
    with pytest.raises(ValidationError):
        SubstitutionRecord(**data, player_on_name="D. On", player_off_name="d. on")


def test_lineup_entry() -> None:
    data = {**BASE, "team_name": "Alpha FC", "player_name": "F. Keeper", "role": LineupRole.STARTER}
    entry = LineupEntryRecord(**data)
    assert (entry.shirt_number, entry.position) == (None, None)
    full = LineupEntryRecord(**data, shirt_number=1, position="GK")
    assert (full.shirt_number, full.position) == (1, "GK")


@pytest.mark.parametrize(
    "bad", [{"shirt_number": 0}, {"shirt_number": "1"}, {"role": "captain"}, {"position": ""}]
)
def test_bad_lineup_values_are_rejected(bad: dict[str, Any]) -> None:
    data = {**BASE, "team_name": "A", "player_name": "P", "role": LineupRole.BENCH, **bad}
    with pytest.raises(ValidationError):
        LineupEntryRecord(**data)


def rating(value: object) -> PlayerRatingRecord:
    return PlayerRatingRecord(**BASE, team_name="A", player_name="P", rating=value)


def test_a_rating_inside_the_range_is_valid() -> None:
    assert rating(7.4).rating == 7.4
    assert rating(10).rating == 10.0
    assert rating(0.0).rating == 0.0


@pytest.mark.parametrize("bad", [-0.1, 10.1, float("nan"), float("inf"), "7.5", True, None])
def test_a_bad_rating_is_rejected(bad: object) -> None:
    with pytest.raises(ValidationError):
        rating(bad)


def test_match_ref_and_the_ref_of_a_record() -> None:
    ref = SourceMatchRef(source=Source.SCORES365, match_id="123")
    assert {ref: 1}[SourceMatchRef(source=Source.SCORES365, match_id="123")] == 1
    ref.ensure_source(Source.SCORES365)
    with pytest.raises(ValueError, match="scores365"):
        ref.ensure_source(Source.FLASHSCORE)
    assert fixture().match_ref == SourceMatchRef(source=Source.FLASHSCORE, match_id="m-1")
    with pytest.raises(ValidationError):
        SourceMatchRef(source=Source.FLASHSCORE, match_id=123)
    with pytest.raises(ValidationError):
        SourceMatchRef(source=Source.FLASHSCORE, match_id="")


def test_every_record_type_has_the_source_and_fetched_at() -> None:
    for model in (
        FixtureRecord,
        LiveStateRecord,
        GoalRecord,
        CardRecord,
        SubstitutionRecord,
        LineupEntryRecord,
        PlayerRatingRecord,
    ):
        assert issubclass(model, MatchRecord)
        assert {"source", "fetched_at", "match_id"} <= set(model.model_fields)
