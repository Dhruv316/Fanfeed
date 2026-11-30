"""Per-source rate limit and retry settings (A06a-1). Values are made up, no network."""

from pathlib import Path
from typing import Any

import pytest

from fanfeed.config.settings import (
    SOURCE_NAMES,
    SOURCE_POLICY_FIELDS,
    SettingsError,
    load_settings,
    variable_name,
)
from fanfeed.domain import Source
from fanfeed.sources.fetch import (
    RateLimitPolicy,
    RetryPolicy,
    SourcePolicy,
    source_policies_from_settings,
    source_policy_from_settings,
)

# The proposed defaults, written out here on purpose: a change to a default must be a decision.
PROPOSED = SourcePolicy(
    rate_limit=RateLimitPolicy(min_interval_seconds=2.0, max_concurrent=2),
    retry=RetryPolicy(
        max_attempts=3, backoff_base_seconds=1.0, backoff_cap_seconds=8.0, deadline_seconds=20.0
    ),
)


def test_every_source_has_the_six_settings() -> None:
    assert tuple(source.value for source in Source) == SOURCE_NAMES
    assert len(SOURCE_POLICY_FIELDS) == 18
    assert len(set(SOURCE_POLICY_FIELDS)) == 18


def test_the_proposed_defaults_are_the_same_for_the_three_sources() -> None:
    settings = load_settings({})
    policies = source_policies_from_settings(settings)
    assert set(policies) == set(Source)
    for source in Source:
        assert policies[source] == PROPOSED


def test_the_defaults_are_conservative_and_agree_with_each_other() -> None:
    policy = source_policy_from_settings(load_settings({}), Source.FLASHSCORE)
    assert policy.rate_limit.min_interval_seconds >= 1.0
    assert policy.rate_limit.max_concurrent <= 2
    assert policy.retry.max_attempts <= 3
    assert policy.retry.backoff_cap_seconds >= policy.retry.backoff_base_seconds
    # One fetch must fit the slowest proposed live polling interval in docs/04 (15 to 20 s).
    assert policy.retry.deadline_seconds <= 20.0


def test_a_source_is_set_with_its_own_variables_and_the_others_keep_their_defaults() -> None:
    settings = load_settings(
        {
            "FANFEED_RUBISCORE_MIN_INTERVAL_SECONDS": "5.5",
            "FANFEED_RUBISCORE_MAX_CONCURRENT": "1",
            "FANFEED_RUBISCORE_MAX_ATTEMPTS": "5",
            "FANFEED_RUBISCORE_BACKOFF_BASE_SECONDS": "0.5",
            "FANFEED_RUBISCORE_BACKOFF_CAP_SECONDS": "30",
            "FANFEED_RUBISCORE_DEADLINE_SECONDS": "45",
        }
    )
    policies = source_policies_from_settings(settings)
    assert policies[Source.RUBISCORE] == SourcePolicy(
        rate_limit=RateLimitPolicy(min_interval_seconds=5.5, max_concurrent=1),
        retry=RetryPolicy(
            max_attempts=5,
            backoff_base_seconds=0.5,
            backoff_cap_seconds=30.0,
            deadline_seconds=45.0,
        ),
    )
    assert policies[Source.FLASHSCORE] == PROPOSED
    assert policies[Source.SCORES365] == PROPOSED


@pytest.mark.parametrize("source", list(Source))
def test_each_source_reads_its_own_variables(source: Source) -> None:
    prefix = f"FANFEED_{source.value.upper()}_"
    settings = load_settings({prefix + "MAX_ATTEMPTS": "7", prefix + "MIN_INTERVAL_SECONDS": "9"})
    policies = source_policies_from_settings(settings)
    assert policies[source].retry.max_attempts == 7
    assert policies[source].rate_limit.min_interval_seconds == 9.0
    for other in Source:
        if other is not source:
            assert policies[other] == PROPOSED


def test_the_variable_names_are_prefixed_with_the_source() -> None:
    assert variable_name("flashscore_min_interval_seconds") == (
        "FANFEED_FLASHSCORE_MIN_INTERVAL_SECONDS"
    )
    assert variable_name("scores365_deadline_seconds") == "FANFEED_SCORES365_DEADLINE_SECONDS"


def test_values_are_trimmed() -> None:
    settings = load_settings(
        {
            "FANFEED_SCORES365_MIN_INTERVAL_SECONDS": " 3 ",
            "FANFEED_SCORES365_MAX_CONCURRENT": " 4 ",
        }
    )
    assert settings.scores365_min_interval_seconds == 3.0
    assert settings.scores365_max_concurrent == 4


@pytest.mark.parametrize("source", SOURCE_NAMES)
@pytest.mark.parametrize(
    ("suffix", "bad_value"),
    [
        ("MIN_INTERVAL_SECONDS", "0"),
        ("MIN_INTERVAL_SECONDS", "-1"),
        ("MIN_INTERVAL_SECONDS", "601"),
        ("MIN_INTERVAL_SECONDS", "nan"),
        ("MIN_INTERVAL_SECONDS", "inf"),
        ("MIN_INTERVAL_SECONDS", "often"),
        ("MAX_CONCURRENT", "0"),
        ("MAX_CONCURRENT", "11"),
        ("MAX_CONCURRENT", "1.5"),
        ("MAX_ATTEMPTS", "0"),
        ("MAX_ATTEMPTS", "11"),
        ("BACKOFF_BASE_SECONDS", "0"),
        ("BACKOFF_BASE_SECONDS", "601"),
        ("BACKOFF_CAP_SECONDS", "0"),
        ("BACKOFF_CAP_SECONDS", "-2"),
        ("DEADLINE_SECONDS", "0"),
        ("DEADLINE_SECONDS", "601"),
        ("DEADLINE_SECONDS", "inf"),
    ],
)
def test_an_invalid_value_is_refused_and_the_message_names_the_variable(
    source: str, suffix: str, bad_value: str
) -> None:
    variable = f"FANFEED_{source.upper()}_{suffix}"
    with pytest.raises(SettingsError) as caught:
        load_settings({variable: bad_value})
    assert variable in str(caught.value)


@pytest.mark.parametrize("source", SOURCE_NAMES)
def test_a_cap_below_the_base_is_refused_and_both_variables_are_named(source: str) -> None:
    prefix = f"FANFEED_{source.upper()}_"
    with pytest.raises(SettingsError) as caught:
        load_settings({prefix + "BACKOFF_BASE_SECONDS": "10", prefix + "BACKOFF_CAP_SECONDS": "5"})
    message = str(caught.value)
    assert prefix + "BACKOFF_CAP_SECONDS" in message
    assert prefix + "BACKOFF_BASE_SECONDS" in message


def test_a_cap_below_the_default_base_is_refused_too() -> None:
    with pytest.raises(SettingsError):
        load_settings({"FANFEED_FLASHSCORE_BACKOFF_CAP_SECONDS": "0.5"})  # default base is 1


def test_a_cap_equal_to_the_base_is_allowed() -> None:
    settings = load_settings(
        {
            "FANFEED_FLASHSCORE_BACKOFF_BASE_SECONDS": "3",
            "FANFEED_FLASHSCORE_BACKOFF_CAP_SECONDS": "3",
        }
    )
    assert settings.flashscore_backoff_cap_seconds == 3.0


def test_the_largest_allowed_values_work() -> None:
    settings = load_settings(
        {
            "FANFEED_FLASHSCORE_MIN_INTERVAL_SECONDS": "600",
            "FANFEED_FLASHSCORE_MAX_CONCURRENT": "10",
            "FANFEED_FLASHSCORE_MAX_ATTEMPTS": "10",
            "FANFEED_FLASHSCORE_BACKOFF_BASE_SECONDS": "600",
            "FANFEED_FLASHSCORE_BACKOFF_CAP_SECONDS": "600",
            "FANFEED_FLASHSCORE_DEADLINE_SECONDS": "600",
        }
    )
    assert source_policy_from_settings(settings, Source.FLASHSCORE).retry.max_attempts == 10


def test_the_settings_object_stays_frozen() -> None:
    settings = load_settings({})
    with pytest.raises(Exception):  # noqa: B017  (pydantic's ValidationError)
        settings.flashscore_max_attempts = 9  # type: ignore[misc]


# ---- the two policy values -------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [{"min_interval_seconds": -1.0}, {"max_concurrent": 0}],
)
def test_the_rate_limit_policy_refuses_bad_numbers(bad: dict[str, Any]) -> None:
    good: dict[str, Any] = {"min_interval_seconds": 1.0, "max_concurrent": 1}
    with pytest.raises(ValueError):
        RateLimitPolicy(**{**good, **bad})


# ---- .env.example ----------------------------------------------------------------------------


def test_env_example_lists_every_per_source_variable_with_its_proposed_default() -> None:
    text = (Path(__file__).resolve().parents[2] / ".env.example").read_text(encoding="utf-8")
    lines = {
        line.split("=", 1)[0]: line.split("=", 1)[1].strip()
        for line in text.splitlines()
        if "=" in line and not line.startswith("#")
    }
    defaults = {
        "MIN_INTERVAL_SECONDS": "2",
        "MAX_CONCURRENT": "2",
        "MAX_ATTEMPTS": "3",
        "BACKOFF_BASE_SECONDS": "1",
        "BACKOFF_CAP_SECONDS": "8",
        "DEADLINE_SECONDS": "20",
    }
    for name in SOURCE_NAMES:
        for suffix, value in defaults.items():
            assert lines[f"FANFEED_{name.upper()}_{suffix}"] == value
    # And the example file itself loads without error and without changing the defaults.
    settings = load_settings(
        {key: value for key, value in lines.items() if key.startswith("FANFEED_") and value}
    )
    assert source_policies_from_settings(settings) == source_policies_from_settings(
        load_settings({})
    )
