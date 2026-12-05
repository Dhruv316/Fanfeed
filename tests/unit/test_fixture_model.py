"""The pipeline model `FixtureToSave` and `HeldFixture` (A08a part 1). MADE UP data only."""

from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.pipeline.fixture_model import FixtureToSave, HeldFixture, MatchResolution
from fanfeed.validate.fixture_flags import FixtureFlag, FlagCode
from tests.fakes.made_up_fixtures import FETCHED_AT, KICKOFF, made_up_record

OLD_KICKOFF = KICKOFF - timedelta(days=1)


def _new() -> FixtureToSave:
    return FixtureToSave(
        source=Source.FLASHSCORE,
        source_match_id="made-up-1",
        league_id="made-up-league-id",
        home_team_id="made-up-team-a",
        away_team_id="made-up-team-b",
        kickoff=KICKOFF,
        status=MatchStatus.NOT_STARTED,
        fetched_at=FETCHED_AT,
        resolution=MatchResolution.NEW,
    )


def test_a_new_fixture_has_no_id_no_score_and_no_change() -> None:
    fixture = _new()
    assert fixture.match_id is None
    assert fixture.home_score is None
    assert fixture.away_score is None
    assert fixture.kickoff_changed is False
    assert fixture.needs_mapping is True


def test_the_model_has_no_minute_because_a_fixtures_list_has_none() -> None:
    assert not hasattr(_new(), "minute")
    assert not hasattr(_new(), "added_time")


def test_a_mapped_fixture_needs_no_mapping() -> None:
    mapped = replace(
        _new(),
        resolution=MatchResolution.MAPPED,
        match_id="made-up-match",
        stored_kickoff=KICKOFF,
    )
    assert mapped.needs_mapping is False


def test_a_fixture_found_by_natural_key_needs_a_mapping() -> None:
    found = replace(_new(), resolution=MatchResolution.NATURAL_KEY, match_id="made-up-match")
    assert found.needs_mapping is True


def test_the_model_is_frozen() -> None:
    fixture = _new()
    with pytest.raises(FrozenInstanceError):
        fixture.match_id = "other"  # type: ignore[misc]


def test_a_naive_kickoff_is_refused() -> None:
    with pytest.raises(ValueError, match="kickoff"):
        replace(_new(), kickoff=datetime(2026, 12, 12, 15, 0))


def test_a_kickoff_that_is_not_utc_is_refused() -> None:
    plus_two = datetime(2026, 12, 12, 17, 0, tzinfo=timezone(timedelta(hours=2)))
    with pytest.raises(ValueError, match="UTC"):
        replace(_new(), kickoff=plus_two)


def test_the_same_team_twice_is_refused() -> None:
    with pytest.raises(ValueError, match="different"):
        replace(_new(), away_team_id="made-up-team-a")


def test_a_half_score_is_refused() -> None:
    with pytest.raises(ValueError, match="both"):
        replace(_new(), home_score=1)


def test_a_new_fixture_cannot_carry_a_match_id() -> None:
    with pytest.raises(ValueError, match="new fixture"):
        replace(_new(), match_id="made-up-match")


def test_a_linked_fixture_needs_a_match_id() -> None:
    with pytest.raises(ValueError, match="match id"):
        replace(_new(), resolution=MatchResolution.NATURAL_KEY)


def test_a_mapped_fixture_needs_the_stored_kickoff() -> None:
    with pytest.raises(ValueError, match="stored kickoff"):
        replace(_new(), resolution=MatchResolution.MAPPED, match_id="made-up-match")


def test_kickoff_changed_must_agree_with_the_two_kickoffs() -> None:
    mapped = replace(
        _new(),
        resolution=MatchResolution.MAPPED,
        match_id="made-up-match",
        stored_kickoff=OLD_KICKOFF,
        kickoff_changed=True,
    )
    assert mapped.kickoff_changed is True
    with pytest.raises(ValueError, match="kickoff_changed"):
        replace(mapped, kickoff_changed=False)
    with pytest.raises(ValueError, match="kickoff_changed"):
        replace(mapped, stored_kickoff=KICKOFF)


def test_a_fixture_found_by_natural_key_has_no_stored_kickoff() -> None:
    with pytest.raises(ValueError, match="natural key"):
        replace(
            _new(),
            resolution=MatchResolution.NATURAL_KEY,
            match_id="made-up-match",
            stored_kickoff=KICKOFF,
        )


def test_a_held_fixture_shows_the_source_id_and_the_raw_names() -> None:
    record = made_up_record("made-up-7", "MADE UP Home", "MADE UP Away")
    held = HeldFixture(record, (FixtureFlag(FlagCode.UNKNOWN_TEAM, "made-up-7"),))
    assert held.source_match_id == "made-up-7"
    assert held.raw_team_names == (record.home_team_name, record.away_team_name)


def test_a_held_fixture_needs_a_flag_that_holds_it() -> None:
    record = made_up_record("made-up-8", "MADE UP Home", "MADE UP Away")
    with pytest.raises(ValueError, match="holds"):
        HeldFixture(record, ())
    with pytest.raises(ValueError, match="holds"):
        HeldFixture(record, (FixtureFlag(FlagCode.SUSPECT_PAIR, "made-up-8"),))
