"""A14b step 1: the lineups poll settings. Offline. Defaults are PROPOSALS."""

import pytest
from pydantic import ValidationError

from fanfeed.config.lineups_poll import (
    PROPOSAL_FIELDS,
    LineupsPollSettings,
    load_lineups_poll_settings,
)
from fanfeed.config.settings import SettingsError


def test_defaults_are_the_proposed_values() -> None:
    settings = load_lineups_poll_settings({})
    assert settings.lineups_enabled is True
    assert settings.lineups_window_lead_seconds == 5400.0
    assert settings.lineups_search_interval_seconds == 120.0
    assert settings.lineups_search_jitter_fraction == 0.10
    assert settings.lineups_watch_interval_seconds == 600.0
    assert settings.lineups_grace_seconds == 900.0
    assert settings.lineups_max_matches_per_run == 12
    assert settings.lineups_run_budget_seconds == 50.0
    assert set(LineupsPollSettings.model_fields) == PROPOSAL_FIELDS


def test_values_are_read_from_the_environment() -> None:
    env = {
        "FANFEED_LINEUPS_ENABLED": " off ",
        "FANFEED_LINEUPS_MAX_MATCHES_PER_RUN": "6",
    }
    settings = load_lineups_poll_settings(env)
    assert settings.lineups_enabled is False
    assert settings.lineups_max_matches_per_run == 6


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("FANFEED_LINEUPS_ENABLED", "maybe"),
        ("FANFEED_LINEUPS_WINDOW_LEAD_SECONDS", "0"),
        ("FANFEED_LINEUPS_SEARCH_INTERVAL_SECONDS", "0"),
        ("FANFEED_LINEUPS_SEARCH_INTERVAL_SECONDS", "-120"),
        ("FANFEED_LINEUPS_SEARCH_JITTER_FRACTION", "-0.1"),
        ("FANFEED_LINEUPS_WATCH_INTERVAL_SECONDS", "0"),
        ("FANFEED_LINEUPS_GRACE_SECONDS", "-1"),
        ("FANFEED_LINEUPS_MAX_MATCHES_PER_RUN", "0"),
        ("FANFEED_LINEUPS_RUN_BUDGET_SECONDS", "0"),
        ("FANFEED_LINEUPS_RUN_BUDGET_SECONDS", "60"),
        ("FANFEED_LINEUPS_RUN_BUDGET_SECONDS", "nan"),
    ],
)
def test_an_invalid_value_fails_and_names_the_variable(variable: str, value: str) -> None:
    with pytest.raises(SettingsError, match=variable):
        load_lineups_poll_settings({variable: value})


def test_a_window_shorter_than_the_grace_fails() -> None:
    env = {"FANFEED_LINEUPS_WINDOW_LEAD_SECONDS": "600"}
    with pytest.raises(SettingsError, match="shorter than the grace"):
        load_lineups_poll_settings(env)


def test_a_watch_interval_below_the_search_interval_fails() -> None:
    env = {"FANFEED_LINEUPS_WATCH_INTERVAL_SECONDS": "90"}
    with pytest.raises(SettingsError, match="search interval"):
        load_lineups_poll_settings(env)


def test_a_bool_is_not_a_number() -> None:
    with pytest.raises(ValidationError):
        LineupsPollSettings.model_validate({"lineups_max_matches_per_run": True})
