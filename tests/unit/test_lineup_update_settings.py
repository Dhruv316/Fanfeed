"""Lineup update settings (A14a): defaults, environment reading and clear errors."""

import pytest

from fanfeed.config.lineup_update import (
    PROPOSAL_FIELDS,
    LineupUpdateSettings,
    load_lineup_update_settings,
)
from fanfeed.config.settings import SettingsError


def test_defaults_are_the_documented_proposals() -> None:
    settings = load_lineup_update_settings({})
    assert settings.lineup_removal_confirm_polls == 2
    assert settings.lineup_mass_removal_confirm_polls == 3
    assert settings.lineup_hold_expiry_seconds == 600.0
    assert set(LineupUpdateSettings.model_fields) == PROPOSAL_FIELDS


def test_values_come_from_the_environment() -> None:
    settings = load_lineup_update_settings(
        {
            "FANFEED_LINEUP_REMOVAL_CONFIRM_POLLS": "3",
            "FANFEED_LINEUP_MASS_REMOVAL_CONFIRM_POLLS": "5",
            "FANFEED_LINEUP_HOLD_EXPIRY_SECONDS": " 900 ",
        }
    )
    assert (settings.lineup_removal_confirm_polls, settings.lineup_mass_removal_confirm_polls) == (
        3,
        5,
    )
    assert settings.lineup_hold_expiry_seconds == 900.0


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("FANFEED_LINEUP_REMOVAL_CONFIRM_POLLS", "1"),
        ("FANFEED_LINEUP_REMOVAL_CONFIRM_POLLS", "11"),
        ("FANFEED_LINEUP_REMOVAL_CONFIRM_POLLS", "two"),
        ("FANFEED_LINEUP_REMOVAL_CONFIRM_POLLS", "true"),
        ("FANFEED_LINEUP_MASS_REMOVAL_CONFIRM_POLLS", "1"),
        ("FANFEED_LINEUP_HOLD_EXPIRY_SECONDS", "10"),
        ("FANFEED_LINEUP_HOLD_EXPIRY_SECONDS", "nan"),
        ("FANFEED_LINEUP_HOLD_EXPIRY_SECONDS", "99999"),
    ],
)
def test_bad_values_give_a_clear_error_that_names_the_variable(name: str, value: str) -> None:
    with pytest.raises(SettingsError, match=name):
        load_lineup_update_settings({name: value})


def test_the_mass_removal_needs_at_least_the_normal_number_of_polls() -> None:
    with pytest.raises(SettingsError, match="mass_removal_confirm_polls"):
        load_lineup_update_settings(
            {
                "FANFEED_LINEUP_REMOVAL_CONFIRM_POLLS": "4",
                "FANFEED_LINEUP_MASS_REMOVAL_CONFIRM_POLLS": "3",
            }
        )


def test_python_bools_are_refused() -> None:
    with pytest.raises(ValueError, match="number"):
        LineupUpdateSettings(lineup_removal_confirm_polls=True)
