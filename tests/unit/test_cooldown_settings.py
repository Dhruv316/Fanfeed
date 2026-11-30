"""Per-source cool-down settings and policy (A06a-2 part 1). Values are made up, no network."""

from pathlib import Path

import pytest

from fanfeed.config import settings as settings_module
from fanfeed.config.settings import (
    SOURCE_COOLDOWN_FIELDS,
    SOURCE_NAMES,
    SOURCE_POLICY_FIELDS,
    SettingsError,
    load_settings,
)
from fanfeed.domain import Source
from fanfeed.sources.fetch import (
    CoolDownPolicy,
    SourcePolicy,
    source_policies_from_settings,
    source_policy_from_settings,
)
from fanfeed.sources.fetch import circuit_breaker as breaker_module

PROPOSED = CoolDownPolicy(
    blocks_to_open=3, first_cooldown_seconds=300.0, max_cooldown_seconds=3600.0
)
SUFFIXES = ("COOLDOWN_AFTER_BLOCKS", "COOLDOWN_FIRST_SECONDS", "COOLDOWN_MAX_SECONDS")


def test_there_are_three_new_settings_per_source_and_the_old_tuple_is_unchanged() -> None:
    assert len(SOURCE_COOLDOWN_FIELDS) == 9
    assert len(set(SOURCE_COOLDOWN_FIELDS)) == 9
    assert len(SOURCE_POLICY_FIELDS) == 18
    assert not set(SOURCE_COOLDOWN_FIELDS) & set(SOURCE_POLICY_FIELDS)


def test_the_proposed_defaults_are_the_same_for_the_three_sources() -> None:
    policies = source_policies_from_settings(load_settings({}))
    for source in Source:
        assert policies[source].cool_down == PROPOSED


def test_the_defaults_in_settings_and_in_the_breaker_module_agree() -> None:
    assert (
        settings_module.DEFAULT_SOURCE_COOLDOWN_AFTER_BLOCKS
        == breaker_module.DEFAULT_BLOCKS_TO_OPEN
    )
    assert (
        settings_module.DEFAULT_SOURCE_COOLDOWN_FIRST_SECONDS
        == breaker_module.DEFAULT_FIRST_COOLDOWN_SECONDS
    )
    assert (
        settings_module.DEFAULT_SOURCE_COOLDOWN_MAX_SECONDS
        == breaker_module.DEFAULT_MAX_COOLDOWN_SECONDS
    )
    assert CoolDownPolicy() == PROPOSED


def test_the_defaults_are_conservative() -> None:
    policy = source_policy_from_settings(load_settings({}), Source.FLASHSCORE).cool_down
    assert policy.blocks_to_open <= 3
    assert policy.first_cooldown_seconds >= 60.0
    assert policy.max_cooldown_seconds >= policy.first_cooldown_seconds


def test_a_policy_built_the_old_way_still_gets_the_proposed_cool_down() -> None:
    old = source_policy_from_settings(load_settings({}), Source.RUBISCORE)
    rebuilt = SourcePolicy(rate_limit=old.rate_limit, retry=old.retry)
    assert rebuilt == old


@pytest.mark.parametrize("source", list(Source))
def test_each_source_reads_its_own_cooldown_variables(source: Source) -> None:
    prefix = f"FANFEED_{source.value.upper()}_"
    settings = load_settings(
        {
            prefix + "COOLDOWN_AFTER_BLOCKS": "5",
            prefix + "COOLDOWN_FIRST_SECONDS": "30.5",
            prefix + "COOLDOWN_MAX_SECONDS": "90",
        }
    )
    policies = source_policies_from_settings(settings)
    assert policies[source].cool_down == CoolDownPolicy(5, 30.5, 90.0)
    for other in Source:
        if other is not source:
            assert policies[other].cool_down == PROPOSED


def test_values_are_trimmed() -> None:
    settings = load_settings(
        {
            "FANFEED_SCORES365_COOLDOWN_AFTER_BLOCKS": " 4 ",
            "FANFEED_SCORES365_COOLDOWN_FIRST_SECONDS": " 10 ",
            "FANFEED_SCORES365_COOLDOWN_MAX_SECONDS": " 20 ",
        }
    )
    assert settings.scores365_cooldown_after_blocks == 4
    assert settings.scores365_cooldown_first_seconds == 10.0
    assert settings.scores365_cooldown_max_seconds == 20.0


@pytest.mark.parametrize("source", SOURCE_NAMES)
@pytest.mark.parametrize(
    ("suffix", "bad_value"),
    [
        ("COOLDOWN_AFTER_BLOCKS", "0"),
        ("COOLDOWN_AFTER_BLOCKS", "-1"),
        ("COOLDOWN_AFTER_BLOCKS", "21"),
        ("COOLDOWN_AFTER_BLOCKS", "2.5"),
        ("COOLDOWN_AFTER_BLOCKS", "many"),
        ("COOLDOWN_FIRST_SECONDS", "0"),
        ("COOLDOWN_FIRST_SECONDS", "-5"),
        ("COOLDOWN_FIRST_SECONDS", "86401"),
        ("COOLDOWN_FIRST_SECONDS", "nan"),
        ("COOLDOWN_FIRST_SECONDS", "inf"),
        ("COOLDOWN_FIRST_SECONDS", "soon"),
        ("COOLDOWN_MAX_SECONDS", "0"),
        ("COOLDOWN_MAX_SECONDS", "-5"),
        ("COOLDOWN_MAX_SECONDS", "86401"),
        ("COOLDOWN_MAX_SECONDS", "inf"),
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
def test_a_max_below_the_first_is_refused_and_both_variables_are_named(source: str) -> None:
    prefix = f"FANFEED_{source.upper()}_"
    with pytest.raises(SettingsError) as caught:
        load_settings(
            {prefix + "COOLDOWN_FIRST_SECONDS": "100", prefix + "COOLDOWN_MAX_SECONDS": "50"}
        )
    assert prefix + "COOLDOWN_MAX_SECONDS" in str(caught.value)
    assert prefix + "COOLDOWN_FIRST_SECONDS" in str(caught.value)


def test_a_max_below_the_default_first_is_refused_too() -> None:
    with pytest.raises(SettingsError):
        load_settings({"FANFEED_FLASHSCORE_COOLDOWN_MAX_SECONDS": "10"})  # default first is 300


def test_a_max_equal_to_the_first_and_the_largest_values_are_allowed() -> None:
    settings = load_settings(
        {
            "FANFEED_FLASHSCORE_COOLDOWN_AFTER_BLOCKS": "20",
            "FANFEED_FLASHSCORE_COOLDOWN_FIRST_SECONDS": "86400",
            "FANFEED_FLASHSCORE_COOLDOWN_MAX_SECONDS": "86400",
        }
    )
    assert source_policy_from_settings(settings, Source.FLASHSCORE).cool_down == CoolDownPolicy(
        20, 86400.0, 86400.0
    )


def test_the_smallest_allowed_values_work() -> None:
    settings = load_settings(
        {
            "FANFEED_RUBISCORE_COOLDOWN_AFTER_BLOCKS": "1",
            "FANFEED_RUBISCORE_COOLDOWN_FIRST_SECONDS": "0.5",
            "FANFEED_RUBISCORE_COOLDOWN_MAX_SECONDS": "0.5",
        }
    )
    assert settings.rubiscore_cooldown_after_blocks == 1


def test_env_example_lists_every_cooldown_variable_with_its_proposed_default() -> None:
    text = (Path(__file__).resolve().parents[2] / ".env.example").read_text(encoding="utf-8")
    lines = {
        line.split("=", 1)[0]: line.split("=", 1)[1].strip()
        for line in text.splitlines()
        if "=" in line and not line.startswith("#")
    }
    defaults = dict(zip(SUFFIXES, ("3", "300", "3600"), strict=True))
    for name in SOURCE_NAMES:
        for suffix, value in defaults.items():
            assert lines[f"FANFEED_{name.upper()}_{suffix}"] == value
    settings = load_settings(
        {key: value for key, value in lines.items() if key.startswith("FANFEED_") and value}
    )
    assert source_policies_from_settings(settings) == source_policies_from_settings(
        load_settings({})
    )
