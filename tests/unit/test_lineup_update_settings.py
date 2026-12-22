"""The lineup update settings (A14a step 1). Pure: no clock, no database, no network."""

import pytest

from fanfeed.config.lineup_update import (
    PROPOSAL_FIELDS,
    LineupUpdateSettings,
    load_lineup_update_settings,
)
from fanfeed.config.settings import SettingsError

CONFIRM = "FANFEED_LINEUP_REMOVAL_CONFIRM_POLLS"
EXPIRY = "FANFEED_LINEUP_HOLD_EXPIRY_SECONDS"


def test_the_defaults_are_the_proposed_values() -> None:
    settings = load_lineup_update_settings({})
    assert settings.lineup_removal_confirm_polls == 2
    assert settings.lineup_hold_expiry_seconds == 600.0
    assert set(LineupUpdateSettings.model_fields) == PROPOSAL_FIELDS


def test_values_are_read_from_the_environment_and_trimmed() -> None:
    settings = load_lineup_update_settings({CONFIRM: " 3 ", EXPIRY: "900"})
    assert settings.lineup_removal_confirm_polls == 3
    assert settings.lineup_hold_expiry_seconds == 900.0


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        (CONFIRM, "1"),
        (CONFIRM, "11"),
        (CONFIRM, "2.5"),
        (CONFIRM, "two"),
        (CONFIRM, ""),
        (EXPIRY, "29"),
        (EXPIRY, "3601"),
        (EXPIRY, "nan"),
        (EXPIRY, "inf"),
        (EXPIRY, "soon"),
    ],
)
def test_an_invalid_value_fails_and_names_the_variable(variable: str, value: str) -> None:
    with pytest.raises(SettingsError) as caught:
        load_lineup_update_settings({variable: value})
    assert variable in str(caught.value)


def test_true_is_not_a_number() -> None:
    with pytest.raises(ValueError, match="not true or false"):
        LineupUpdateSettings.model_validate({"lineup_removal_confirm_polls": True})
