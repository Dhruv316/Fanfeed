"""Match link settings (A18a step 1): defaults, environment reading and clear errors."""

import pytest

from fanfeed.config.match_link import (
    PROPOSAL_FIELDS,
    MatchLinkSettings,
    load_match_link_settings,
)
from fanfeed.config.settings import SettingsError


def test_defaults_are_the_documented_proposals() -> None:
    settings = load_match_link_settings({})
    assert settings.link_kickoff_window_minutes == 90
    assert settings.link_lookback_days == 3
    assert settings.link_lookahead_days == 60
    assert set(MatchLinkSettings.model_fields) == PROPOSAL_FIELDS


def test_values_come_from_the_environment() -> None:
    settings = load_match_link_settings(
        {
            "FANFEED_LINK_KICKOFF_WINDOW_MINUTES": " 30 ",
            "FANFEED_LINK_LOOKBACK_DAYS": "0",
            "FANFEED_LINK_LOOKAHEAD_DAYS": "14",
        }
    )
    assert settings.link_kickoff_window_minutes == 30
    assert settings.link_lookback_days == 0
    assert settings.link_lookahead_days == 14


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("FANFEED_LINK_KICKOFF_WINDOW_MINUTES", "0"),
        ("FANFEED_LINK_KICKOFF_WINDOW_MINUTES", "-90"),
        ("FANFEED_LINK_KICKOFF_WINDOW_MINUTES", "1441"),
        ("FANFEED_LINK_KICKOFF_WINDOW_MINUTES", "ninety"),
        ("FANFEED_LINK_KICKOFF_WINDOW_MINUTES", "true"),
        ("FANFEED_LINK_KICKOFF_WINDOW_MINUTES", ""),
        ("FANFEED_LINK_LOOKBACK_DAYS", "-1"),
        ("FANFEED_LINK_LOOKAHEAD_DAYS", "0"),
        ("FANFEED_LINK_LOOKAHEAD_DAYS", "366"),
    ],
)
def test_bad_values_give_a_clear_error_that_names_the_variable(name: str, value: str) -> None:
    with pytest.raises(SettingsError, match=name):
        load_match_link_settings({name: value})


def test_a_look_ahead_shorter_than_the_look_back_is_refused() -> None:
    env = {"FANFEED_LINK_LOOKBACK_DAYS": "10", "FANFEED_LINK_LOOKAHEAD_DAYS": "9"}
    with pytest.raises(SettingsError, match="link_lookahead_days"):
        load_match_link_settings(env)


def test_an_equal_look_ahead_and_look_back_is_accepted() -> None:
    settings = MatchLinkSettings(link_lookback_days=10, link_lookahead_days=10)
    assert settings.link_lookahead_days == 10


def test_python_bools_are_refused() -> None:
    with pytest.raises(ValueError, match="number"):
        MatchLinkSettings(link_kickoff_window_minutes=True)
