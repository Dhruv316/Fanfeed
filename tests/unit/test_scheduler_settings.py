"""Scheduler settings (A09 part 1). Offline. Values in tests are MADE UP unless said otherwise.

The defaults checked here are the ones the owner approved (live 15 s plus up to 5 s, ratings
300 s with up to 10 % jitter, window 10 minutes before kickoff and 15 minutes after the final
whistle) and the three PROPOSALS of the A09 prompt (8 hours, 3 hours, 2 jobs).
"""

import pytest
from pydantic import ValidationError

from fanfeed.config.scheduler import (
    OWNER_FIELDS,
    PROPOSAL_FIELDS,
    SchedulerSettings,
    load_scheduler_settings,
)
from fanfeed.config.settings import Settings, SettingsError


def test_the_defaults_are_exactly_the_approved_values() -> None:
    settings = load_scheduler_settings({})
    assert settings == SchedulerSettings()
    # OWNER decisions
    assert settings.live_poll_base_seconds == 15
    assert settings.live_poll_jitter_seconds == 5
    assert settings.ratings_poll_interval_seconds == 300
    assert settings.ratings_poll_jitter_fraction == 0.10
    assert settings.window_lead_seconds == 10 * 60
    assert settings.window_grace_seconds == 15 * 60
    # PROPOSALS
    assert settings.fixtures_refresh_interval_seconds == 8 * 3600
    assert settings.match_max_duration_seconds == 3 * 3600
    assert settings.max_concurrent_jobs == 2
    # From the prompt, neither owner decision nor proposal
    assert settings.planning_lookahead_seconds == 48 * 3600


def test_every_field_is_marked_owner_or_proposal_except_the_lookahead() -> None:
    fields = set(SchedulerSettings.model_fields)
    assert {
        "live_poll_base_seconds",
        "live_poll_jitter_seconds",
        "ratings_poll_interval_seconds",
        "ratings_poll_jitter_fraction",
        "window_lead_seconds",
        "window_grace_seconds",
    } == OWNER_FIELDS
    assert {
        "fixtures_refresh_interval_seconds",
        "match_max_duration_seconds",
        "max_concurrent_jobs",
    } == PROPOSAL_FIELDS
    assert not OWNER_FIELDS & PROPOSAL_FIELDS
    assert fields - OWNER_FIELDS - PROPOSAL_FIELDS == {"planning_lookahead_seconds"}
    assert fields >= (OWNER_FIELDS | PROPOSAL_FIELDS)


def test_there_is_no_stale_alert_setting() -> None:
    # The stale-data alert (2 minutes) is built in A20 and must not be configurable here.
    for name in SchedulerSettings.model_fields:
        assert "stale" not in name
        assert "alert" not in name
    # A made-up variable of that kind is not read either.
    assert load_scheduler_settings({"FANFEED_STALE_ALERT_SECONDS": "120"}) == SchedulerSettings()


def test_the_scheduler_fields_are_not_part_of_the_main_settings() -> None:
    assert not set(SchedulerSettings.model_fields) & set(Settings.model_fields)


def test_valid_overrides_are_read_and_whitespace_is_ignored() -> None:
    settings = load_scheduler_settings(
        {
            "FANFEED_LIVE_POLL_BASE_SECONDS": " 12.5 ",
            "FANFEED_LIVE_POLL_JITTER_SECONDS": "0",
            "FANFEED_RATINGS_POLL_INTERVAL_SECONDS": "600",
            "FANFEED_RATINGS_POLL_JITTER_FRACTION": "0.2",
            "FANFEED_FIXTURES_REFRESH_INTERVAL_SECONDS": "21600",
            "FANFEED_WINDOW_LEAD_SECONDS": "0",
            "FANFEED_WINDOW_GRACE_SECONDS": "1200",
            "FANFEED_MATCH_MAX_DURATION_SECONDS": "10800",
            "FANFEED_PLANNING_LOOKAHEAD_SECONDS": "86400",
            "FANFEED_MAX_CONCURRENT_JOBS": "3",
        }
    )
    assert settings.live_poll_base_seconds == 12.5
    assert settings.live_poll_jitter_seconds == 0
    assert settings.ratings_poll_interval_seconds == 600
    assert settings.ratings_poll_jitter_fraction == 0.2
    assert settings.fixtures_refresh_interval_seconds == 21600
    assert settings.window_lead_seconds == 0
    assert settings.window_grace_seconds == 1200
    assert settings.planning_lookahead_seconds == 86400
    assert settings.max_concurrent_jobs == 3


def test_the_live_interval_may_be_exactly_ten_seconds_but_not_less() -> None:
    settings = load_scheduler_settings({"FANFEED_LIVE_POLL_BASE_SECONDS": "10"})
    assert settings.live_poll_base_seconds == 10
    with pytest.raises(SettingsError):
        load_scheduler_settings({"FANFEED_LIVE_POLL_BASE_SECONDS": "9.99"})


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("FANFEED_LIVE_POLL_BASE_SECONDS", "9"),
        ("FANFEED_LIVE_POLL_BASE_SECONDS", "0"),
        ("FANFEED_LIVE_POLL_BASE_SECONDS", "121"),
        ("FANFEED_LIVE_POLL_BASE_SECONDS", "fast"),
        ("FANFEED_LIVE_POLL_BASE_SECONDS", "nan"),
        ("FANFEED_LIVE_POLL_BASE_SECONDS", "inf"),
        ("FANFEED_LIVE_POLL_BASE_SECONDS", ""),
        ("FANFEED_LIVE_POLL_JITTER_SECONDS", "-1"),
        ("FANFEED_LIVE_POLL_JITTER_SECONDS", "61"),
        ("FANFEED_RATINGS_POLL_INTERVAL_SECONDS", "59"),
        ("FANFEED_RATINGS_POLL_INTERVAL_SECONDS", "3601"),
        ("FANFEED_RATINGS_POLL_JITTER_FRACTION", "-0.1"),
        ("FANFEED_RATINGS_POLL_JITTER_FRACTION", "0.6"),
        ("FANFEED_FIXTURES_REFRESH_INTERVAL_SECONDS", "60"),
        ("FANFEED_FIXTURES_REFRESH_INTERVAL_SECONDS", "90000"),
        ("FANFEED_WINDOW_LEAD_SECONDS", "-1"),
        ("FANFEED_WINDOW_LEAD_SECONDS", "3601"),
        ("FANFEED_WINDOW_GRACE_SECONDS", "-1"),
        ("FANFEED_WINDOW_GRACE_SECONDS", "7201"),
        ("FANFEED_MATCH_MAX_DURATION_SECONDS", "3600"),
        ("FANFEED_MATCH_MAX_DURATION_SECONDS", "21601"),
        ("FANFEED_PLANNING_LOOKAHEAD_SECONDS", "60"),
        ("FANFEED_PLANNING_LOOKAHEAD_SECONDS", "99999999"),
        ("FANFEED_MAX_CONCURRENT_JOBS", "0"),
        ("FANFEED_MAX_CONCURRENT_JOBS", "11"),
        ("FANFEED_MAX_CONCURRENT_JOBS", "2.5"),
        ("FANFEED_MAX_CONCURRENT_JOBS", "two"),
    ],
)
def test_an_invalid_value_fails_clearly_naming_the_variable_and_the_value(
    variable: str, value: str
) -> None:
    with pytest.raises(SettingsError) as info:
        load_scheduler_settings({variable: value})
    message = str(info.value)
    assert message.startswith("Invalid configuration.")
    assert variable in message
    assert repr(value.strip()) in message


def test_several_problems_are_all_reported() -> None:
    with pytest.raises(SettingsError) as info:
        load_scheduler_settings(
            {"FANFEED_LIVE_POLL_BASE_SECONDS": "1", "FANFEED_MAX_CONCURRENT_JOBS": "0"}
        )
    message = str(info.value)
    assert "FANFEED_LIVE_POLL_BASE_SECONDS" in message
    assert "FANFEED_MAX_CONCURRENT_JOBS" in message


def test_the_settings_are_frozen_and_unknown_fields_are_refused() -> None:
    settings = SchedulerSettings()
    with pytest.raises(ValidationError):
        settings.max_concurrent_jobs = 5  # type: ignore[misc]
    with pytest.raises(ValidationError):
        SchedulerSettings.model_validate({"stale_alert_seconds": 120})


def test_loading_does_not_change_the_given_mapping() -> None:
    env = {"FANFEED_MAX_CONCURRENT_JOBS": "3", "OTHER": "x"}
    before = dict(env)
    load_scheduler_settings(env)
    assert env == before
