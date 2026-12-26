"""Source fallback settings (A19 step 1). All environment values here are MADE UP."""

from typing import Any

import pytest

from fanfeed.config.fallback import (
    PROPOSAL_FIELDS,
    FallbackSettings,
    load_fallback_settings,
)
from fanfeed.config.settings import SettingsError

PROPOSED = {
    "fallback_failed_runs_to_switch": 3,
    "fallback_min_seconds_since_success": 45.0,
    "fallback_no_success_seconds": 120.0,
    "fallback_format_error_runs": 2,
    "fallback_back_probe_successes": 3,
    "fallback_min_fallback_seconds": 120.0,
    "fallback_probe_interval_seconds": 60.0,
    "fallback_min_primary_seconds": 60.0,
    "fallback_flap_max_switches": 4,
    "fallback_flap_window_seconds": 1800.0,
    "fallback_flap_freeze_seconds": 900.0,
    "fallback_failing_runs": 3,
    "fallback_low_coverage_percent": 50.0,
}
COVERAGE = "fallback_low_coverage_percent"
NOT_COVERAGE = sorted(PROPOSED.keys() - {COVERAGE})


def test_the_defaults_are_the_proposed_values() -> None:
    assert FallbackSettings().model_dump() == PROPOSED
    assert load_fallback_settings({}).model_dump() == PROPOSED
    assert PROPOSAL_FIELDS == PROPOSED.keys() == set(FallbackSettings.model_fields)


@pytest.mark.parametrize("name", NOT_COVERAGE)
@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "abc"])
def test_a_time_or_count_must_be_a_number_above_zero(name: str, value: str) -> None:
    variable = f"FANFEED_{name.upper()}"
    with pytest.raises(SettingsError, match=variable):
        load_fallback_settings({variable: value})


@pytest.mark.parametrize("name", sorted(PROPOSED))
def test_true_is_not_a_number(name: str) -> None:
    values: dict[str, Any] = {name: True}
    with pytest.raises(ValueError, match="not true or false"):
        FallbackSettings(**values)


def test_the_probe_interval_may_equal_the_least_fallback_time_but_not_pass_it() -> None:
    env = {"FANFEED_FALLBACK_PROBE_INTERVAL_SECONDS": "120"}
    assert load_fallback_settings(env).fallback_probe_interval_seconds == 120.0
    env = {"FANFEED_FALLBACK_PROBE_INTERVAL_SECONDS": "121"}
    with pytest.raises(SettingsError, match="FANFEED_FALLBACK_PROBE_INTERVAL_SECONDS must not"):
        load_fallback_settings(env)


def test_the_freeze_is_at_least_one_minute() -> None:
    name = "FANFEED_FALLBACK_FLAP_FREEZE_SECONDS"
    assert load_fallback_settings({name: "60"}).fallback_flap_freeze_seconds == 60.0
    with pytest.raises(SettingsError, match=name):
        load_fallback_settings({name: "59.9"})


def test_the_coverage_is_between_0_and_100() -> None:
    name = "FANFEED_FALLBACK_LOW_COVERAGE_PERCENT"
    for good in ("0", "100", " 75 "):
        assert load_fallback_settings({name: good}).fallback_low_coverage_percent == float(good)
    for bad in ("-0.1", "100.1", "nan"):
        with pytest.raises(SettingsError, match=name):
            load_fallback_settings({name: bad})


def test_only_one_or_two_format_errors_can_be_asked_for() -> None:
    name = "FANFEED_FALLBACK_FORMAT_ERROR_RUNS"
    assert load_fallback_settings({name: "1"}).fallback_format_error_runs == 1
    with pytest.raises(SettingsError, match=name):
        load_fallback_settings({name: "3"})
