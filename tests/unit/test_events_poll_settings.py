"""A14d step 1: the events poll settings. Offline. Defaults are PROPOSALS."""

import pytest
from pydantic import ValidationError

from fanfeed.config.events_poll import (
    PROPOSAL_FIELDS,
    EventsPollSettings,
    events_live_base_seconds,
    events_live_jitter_seconds,
    events_run_budget_seconds,
    load_events_poll_settings,
)
from fanfeed.config.scheduler import SchedulerSettings
from fanfeed.config.settings import SettingsError


def test_defaults_are_the_proposed_values() -> None:
    settings = EventsPollSettings()
    assert settings.events_enabled is True
    assert settings.events_finished_interval_seconds == 60.0
    assert settings.events_run_budget_fraction == 0.8
    assert settings.events_max_matches_per_run == 12
    assert settings.events_mismatch_polls == 3


def test_every_field_is_marked_as_a_proposal_and_there_is_no_live_interval_field() -> None:
    assert set(EventsPollSettings.model_fields) == PROPOSAL_FIELDS
    assert not any("live" in name for name in EventsPollSettings.model_fields)


def test_the_live_interval_and_the_budget_follow_the_a09_settings() -> None:
    events = EventsPollSettings()
    default = SchedulerSettings()
    assert events_live_base_seconds(default) == 15.0
    assert events_live_jitter_seconds(default) == 5.0
    assert events_run_budget_seconds(default, events) == pytest.approx(12.0)
    changed = SchedulerSettings(live_poll_base_seconds=30.0, live_poll_jitter_seconds=8.0)
    assert events_live_base_seconds(changed) == 30.0
    assert events_live_jitter_seconds(changed) == 8.0
    assert events_run_budget_seconds(changed, events) == pytest.approx(24.0)
    half = EventsPollSettings(events_run_budget_fraction=0.5)
    assert events_run_budget_seconds(changed, half) == pytest.approx(15.0)


def test_the_load_function_reads_the_environment_names() -> None:
    env = {
        "FANFEED_EVENTS_ENABLED": " FALSE ",
        "FANFEED_EVENTS_FINISHED_INTERVAL_SECONDS": " 90 ",
        "FANFEED_EVENTS_RUN_BUDGET_FRACTION": "0.5",
        "FANFEED_EVENTS_MAX_MATCHES_PER_RUN": "8",
        "FANFEED_EVENTS_MISMATCH_POLLS": "5",
        "FANFEED_SOMETHING_ELSE": "ignored",
    }
    assert load_events_poll_settings(env) == EventsPollSettings(
        events_enabled=False,
        events_finished_interval_seconds=90.0,
        events_run_budget_fraction=0.5,
        events_max_matches_per_run=8,
        events_mismatch_polls=5,
    )
    assert load_events_poll_settings({}) == EventsPollSettings()


@pytest.mark.parametrize("word", ["true", "1", "yes", "on", "TRUE"])
def test_the_switch_accepts_the_plain_true_words(word: str) -> None:
    assert load_events_poll_settings({"FANFEED_EVENTS_ENABLED": word}).events_enabled is True


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("FANFEED_EVENTS_ENABLED", "maybe"),
        ("FANFEED_EVENTS_ENABLED", ""),
        ("FANFEED_EVENTS_ENABLED", '"true"'),
        ("FANFEED_EVENTS_FINISHED_INTERVAL_SECONDS", "9"),
        ("FANFEED_EVENTS_FINISHED_INTERVAL_SECONDS", "3601"),
        ("FANFEED_EVENTS_FINISHED_INTERVAL_SECONDS", "nan"),
        ("FANFEED_EVENTS_FINISHED_INTERVAL_SECONDS", "inf"),
        ("FANFEED_EVENTS_FINISHED_INTERVAL_SECONDS", "sixty"),
        ("FANFEED_EVENTS_RUN_BUDGET_FRACTION", "0"),
        ("FANFEED_EVENTS_RUN_BUDGET_FRACTION", "1.5"),
        ("FANFEED_EVENTS_RUN_BUDGET_FRACTION", "nan"),
        ("FANFEED_EVENTS_MAX_MATCHES_PER_RUN", "0"),
        ("FANFEED_EVENTS_MAX_MATCHES_PER_RUN", "51"),
        ("FANFEED_EVENTS_MAX_MATCHES_PER_RUN", "2.5"),
        ("FANFEED_EVENTS_MISMATCH_POLLS", "0"),
        ("FANFEED_EVENTS_MISMATCH_POLLS", "101"),
        ("FANFEED_EVENTS_MISMATCH_POLLS", "three"),
    ],
)
def test_an_invalid_value_fails_clearly_and_names_the_variable(name: str, value: str) -> None:
    with pytest.raises(SettingsError) as caught:
        load_events_poll_settings({name: value})
    message = str(caught.value)
    assert message.startswith("Invalid configuration.")
    assert name in message


def test_a_boolean_is_refused_for_a_number_and_a_number_for_the_switch() -> None:
    with pytest.raises(ValidationError, match="a number is needed"):
        EventsPollSettings.model_validate({"events_max_matches_per_run": True})
    with pytest.raises(ValidationError, match="true or false"):
        EventsPollSettings.model_validate({"events_enabled": 2})


def test_the_settings_are_frozen_and_refuse_unknown_fields() -> None:
    settings = EventsPollSettings()
    with pytest.raises(ValueError, match="frozen"):
        settings.events_enabled = False  # type: ignore[misc]
    with pytest.raises(ValueError, match="Extra inputs"):
        EventsPollSettings.model_validate({"events_live_interval_seconds": 15})
