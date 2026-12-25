"""Link job settings (A18b step 1)."""

import pytest

from fanfeed.config.links import LinksSettings, load_links_settings
from fanfeed.config.settings import SettingsError


def test_defaults_are_the_proposed_values() -> None:
    assert load_links_settings({}) == LinksSettings(
        links_enabled=True,
        links_start_delay_seconds=60,
        links_interval_seconds=21600,
        links_jitter_fraction=0.1,
        links_retry_interval_seconds=1800,
        links_coverage_horizon_days=7,
    )


def test_the_switch_can_be_turned_off() -> None:
    assert load_links_settings({"FANFEED_LINKS_ENABLED": " false "}).links_enabled is False


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ENABLED", "maybe"),
        ("START_DELAY_SECONDS", "0"),
        ("START_DELAY_SECONDS", "-1"),
        ("INTERVAL_SECONDS", "0"),
        ("INTERVAL_SECONDS", "-5"),
        ("JITTER_FRACTION", "-0.1"),
        ("JITTER_FRACTION", "0.6"),
        ("RETRY_INTERVAL_SECONDS", "0"),
        ("RETRY_INTERVAL_SECONDS", "599"),
        ("COVERAGE_HORIZON_DAYS", "0"),
    ],
)
def test_a_wrong_value_names_the_variable(name: str, value: str) -> None:
    with pytest.raises(SettingsError, match=f"FANFEED_LINKS_{name}"):
        load_links_settings({f"FANFEED_LINKS_{name}": value})


@pytest.mark.parametrize(
    ("env", "text"),
    [
        ({"FANFEED_LINKS_RETRY_INTERVAL_SECONDS": "30000"}, "retry_interval"),
        (
            {
                "FANFEED_LINKS_INTERVAL_SECONDS": "3600",
                "FANFEED_LINKS_START_DELAY_SECONDS": "3601",
            },
            "start_delay",
        ),
    ],
)
def test_retry_and_start_delay_must_fit_in_the_interval(env: dict[str, str], text: str) -> None:
    with pytest.raises(SettingsError, match=text):
        load_links_settings(env)
