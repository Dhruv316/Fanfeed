"""Runner settings (A09a): defaults are the proposals, wrong values are clear errors."""

import pytest

from fanfeed.config.runner import (
    PROPOSAL_FIELDS,
    RunnerSettings,
    load_runner_settings,
)
from fanfeed.config.settings import SettingsError


def test_the_defaults_are_the_proposed_values() -> None:
    settings = load_runner_settings({})
    assert settings.tick_interval_seconds == 2.0
    assert settings.match_list_refresh_seconds == 60.0
    assert settings.job_timeout_seconds == 60.0
    assert settings.shutdown_grace_seconds == 10.0
    assert settings.db_retry_base_seconds == 5.0
    assert settings.db_retry_cap_seconds == 60.0
    assert settings.summary_log_interval_seconds == 300.0


def test_every_field_is_marked_as_a_proposal() -> None:
    assert frozenset(RunnerSettings.model_fields) == PROPOSAL_FIELDS


def test_values_come_from_the_environment() -> None:
    settings = load_runner_settings({"FANFEED_TICK_INTERVAL_SECONDS": "5"})
    assert settings.tick_interval_seconds == 5.0


def test_wrong_values_are_clear_errors_that_name_the_variable() -> None:
    bad = {
        "FANFEED_TICK_INTERVAL_SECONDS": "0",
        "FANFEED_MATCH_LIST_REFRESH_SECONDS": "5",
        "FANFEED_JOB_TIMEOUT_SECONDS": "0",
        "FANFEED_SHUTDOWN_GRACE_SECONDS": "-1",
        "FANFEED_DB_RETRY_BASE_SECONDS": "abc",
        "FANFEED_DB_RETRY_CAP_SECONDS": "nan",
        "FANFEED_SUMMARY_LOG_INTERVAL_SECONDS": "1",
    }
    for name, value in bad.items():
        with pytest.raises(SettingsError, match=name):
            load_runner_settings({name: value})


def test_the_cap_cannot_be_below_the_base() -> None:
    env = {"FANFEED_DB_RETRY_BASE_SECONDS": "30", "FANFEED_DB_RETRY_CAP_SECONDS": "10"}
    with pytest.raises(SettingsError, match="FANFEED_DB_RETRY_CAP_SECONDS"):
        load_runner_settings(env)
