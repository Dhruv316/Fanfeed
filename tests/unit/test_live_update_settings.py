"""A11 step 1: the live update settings. Offline. Defaults are PROPOSALS."""

import pytest
from pydantic import ValidationError

from fanfeed.config.live_update import (
    PROPOSAL_FIELDS,
    LiveUpdateSettings,
    load_live_update_settings,
)
from fanfeed.config.settings import SettingsError
from fanfeed.sources.flashscore.events_checks import MAX_PLAUSIBLE_MINUTE
from fanfeed.sources.flashscore.live_state_checks import MAX_GOALS_PER_SIDE


def test_defaults_are_the_proposed_values() -> None:
    settings = LiveUpdateSettings()
    assert settings.hold_confirm_polls == 2
    assert settings.hold_expiry_seconds == 300.0
    assert settings.max_score_jump == 2
    assert settings.minute_regress_tolerance == 2
    assert settings.absent_polls_before_report == 3
    assert settings.live_kickoff_max_age_hours == 4


def test_every_field_is_marked_as_a_proposal() -> None:
    assert set(LiveUpdateSettings.model_fields) == PROPOSAL_FIELDS


def test_the_load_function_reads_the_environment_names() -> None:
    env = {
        "FANFEED_HOLD_CONFIRM_POLLS": " 3 ",
        "FANFEED_HOLD_EXPIRY_SECONDS": "120",
        "FANFEED_MAX_SCORE_JUMP": "1",
        "FANFEED_MINUTE_REGRESS_TOLERANCE": "0",
        "FANFEED_ABSENT_POLLS_BEFORE_REPORT": "5",
        "FANFEED_LIVE_KICKOFF_MAX_AGE_HOURS": "6",
        "FANFEED_SOMETHING_ELSE": "ignored",
    }
    settings = load_live_update_settings(env)
    assert settings == LiveUpdateSettings(
        hold_confirm_polls=3,
        hold_expiry_seconds=120.0,
        max_score_jump=1,
        minute_regress_tolerance=0,
        absent_polls_before_report=5,
        live_kickoff_max_age_hours=6,
    )
    assert load_live_update_settings({}) == LiveUpdateSettings()


def test_bounds_come_from_the_parser_rules() -> None:
    assert LiveUpdateSettings(max_score_jump=MAX_GOALS_PER_SIDE).max_score_jump == 25
    with pytest.raises(ValidationError):
        LiveUpdateSettings(max_score_jump=MAX_GOALS_PER_SIDE + 1)
    ok = LiveUpdateSettings(minute_regress_tolerance=MAX_PLAUSIBLE_MINUTE)
    assert ok.minute_regress_tolerance == 130
    with pytest.raises(ValidationError):
        LiveUpdateSettings(minute_regress_tolerance=MAX_PLAUSIBLE_MINUTE + 1)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("FANFEED_HOLD_CONFIRM_POLLS", "1"),
        ("FANFEED_HOLD_CONFIRM_POLLS", "11"),
        ("FANFEED_HOLD_CONFIRM_POLLS", "two"),
        ("FANFEED_HOLD_CONFIRM_POLLS", "2.5"),
        ("FANFEED_HOLD_EXPIRY_SECONDS", "29"),
        ("FANFEED_HOLD_EXPIRY_SECONDS", "3601"),
        ("FANFEED_HOLD_EXPIRY_SECONDS", "nan"),
        ("FANFEED_HOLD_EXPIRY_SECONDS", "inf"),
        ("FANFEED_MAX_SCORE_JUMP", "0"),
        ("FANFEED_MAX_SCORE_JUMP", "-1"),
        ("FANFEED_MINUTE_REGRESS_TOLERANCE", "-1"),
        ("FANFEED_ABSENT_POLLS_BEFORE_REPORT", "0"),
        ("FANFEED_ABSENT_POLLS_BEFORE_REPORT", "21"),
        ("FANFEED_LIVE_KICKOFF_MAX_AGE_HOURS", "0"),
        ("FANFEED_LIVE_KICKOFF_MAX_AGE_HOURS", "25"),
        ("FANFEED_LIVE_KICKOFF_MAX_AGE_HOURS", ""),
    ],
)
def test_invalid_values_fail_clearly(name: str, value: str) -> None:
    with pytest.raises(SettingsError) as caught:
        load_live_update_settings({name: value})
    message = str(caught.value)
    assert name in message
    assert "Invalid configuration" in message


def test_booleans_are_refused() -> None:
    with pytest.raises(ValidationError):
        LiveUpdateSettings(hold_confirm_polls=True)


def test_unknown_fields_and_changes_are_refused() -> None:
    with pytest.raises(ValidationError):
        LiveUpdateSettings(nonsense=1)  # type: ignore[call-arg]
    settings = LiveUpdateSettings()
    with pytest.raises(ValidationError):
        settings.max_score_jump = 5  # type: ignore[misc]
