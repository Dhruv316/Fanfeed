"""A14 step 1: the event update settings. Offline. Defaults are PROPOSALS."""

import pytest
from pydantic import ValidationError

from fanfeed.config.event_update import (
    PROPOSAL_FIELDS,
    EventUpdateSettings,
    load_event_update_settings,
)
from fanfeed.config.settings import SettingsError


def test_defaults_are_the_proposed_values() -> None:
    settings = EventUpdateSettings()
    assert settings.event_vanish_confirm_polls == 2
    assert settings.event_reinstate_confirm_polls == 2
    assert settings.event_hold_expiry_seconds == 300.0
    assert settings.event_max_voided_per_round == 2
    assert settings.event_max_per_match == 80
    assert settings.event_empty_polls_tolerated == 0


def test_every_field_is_marked_as_a_proposal() -> None:
    assert set(EventUpdateSettings.model_fields) == PROPOSAL_FIELDS


def test_the_load_function_reads_the_environment_names() -> None:
    env = {
        "FANFEED_EVENT_VANISH_CONFIRM_POLLS": " 3 ",
        "FANFEED_EVENT_REINSTATE_CONFIRM_POLLS": "4",
        "FANFEED_EVENT_HOLD_EXPIRY_SECONDS": "120",
        "FANFEED_EVENT_MAX_VOIDED_PER_ROUND": "1",
        "FANFEED_EVENT_MAX_PER_MATCH": "100",
        "FANFEED_EVENT_EMPTY_POLLS_TOLERATED": "1",
        "FANFEED_SOMETHING_ELSE": "ignored",
    }
    assert load_event_update_settings(env) == EventUpdateSettings(
        event_vanish_confirm_polls=3,
        event_reinstate_confirm_polls=4,
        event_hold_expiry_seconds=120.0,
        event_max_voided_per_round=1,
        event_max_per_match=100,
        event_empty_polls_tolerated=1,
    )
    assert load_event_update_settings({}) == EventUpdateSettings()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("FANFEED_EVENT_VANISH_CONFIRM_POLLS", "1"),
        ("FANFEED_EVENT_VANISH_CONFIRM_POLLS", "11"),
        ("FANFEED_EVENT_VANISH_CONFIRM_POLLS", "two"),
        ("FANFEED_EVENT_REINSTATE_CONFIRM_POLLS", "1"),
        ("FANFEED_EVENT_REINSTATE_CONFIRM_POLLS", "2.5"),
        ("FANFEED_EVENT_HOLD_EXPIRY_SECONDS", "29"),
        ("FANFEED_EVENT_HOLD_EXPIRY_SECONDS", "3601"),
        ("FANFEED_EVENT_HOLD_EXPIRY_SECONDS", "nan"),
        ("FANFEED_EVENT_HOLD_EXPIRY_SECONDS", "inf"),
        ("FANFEED_EVENT_MAX_VOIDED_PER_ROUND", "0"),
        ("FANFEED_EVENT_MAX_VOIDED_PER_ROUND", "21"),
        ("FANFEED_EVENT_MAX_PER_MATCH", "21"),
        ("FANFEED_EVENT_MAX_PER_MATCH", "501"),
        ("FANFEED_EVENT_EMPTY_POLLS_TOLERATED", "-1"),
        ("FANFEED_EVENT_EMPTY_POLLS_TOLERATED", "11"),
        ("FANFEED_EVENT_EMPTY_POLLS_TOLERATED", ""),
    ],
)
def test_invalid_values_fail_clearly(name: str, value: str) -> None:
    with pytest.raises(SettingsError) as caught:
        load_event_update_settings({name: value})
    message = str(caught.value)
    assert name in message
    assert "Invalid configuration" in message


def test_the_largest_match_limit_is_above_the_real_finished_match() -> None:
    # The real finished match holds 22 events (11 goals, 2 cards, 9 substitutions).
    assert EventUpdateSettings().event_max_per_match > 22


def test_booleans_are_refused() -> None:
    with pytest.raises(ValidationError):
        EventUpdateSettings(event_max_per_match=True)


def test_unknown_fields_and_changes_are_refused() -> None:
    with pytest.raises(ValidationError):
        EventUpdateSettings(nonsense=1)  # type: ignore[call-arg]
    settings = EventUpdateSettings()
    with pytest.raises(ValidationError):
        settings.event_max_per_match = 5  # type: ignore[misc]
