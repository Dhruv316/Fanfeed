"""A missing `FANFEED_SCHEDULER_ENABLED` can never switch the scheduler on (A12a step 3)."""

import pytest

from fanfeed.config.service import ServiceSettings, load_service_settings, load_wiring_config

SWITCH = "FANFEED_SCHEDULER_ENABLED"


def test_the_field_default_is_false() -> None:
    assert ServiceSettings().scheduler_enabled is False
    assert ServiceSettings.model_fields["scheduler_enabled"].default is False


@pytest.mark.parametrize("environment", ["local", "production", "staging"])
def test_an_empty_environment_gives_scheduler_off(environment: str) -> None:
    assert load_service_settings(environment, {}).scheduler_enabled is False
    config = load_wiring_config(environment, {})
    assert config.service.scheduler_enabled is False
    assert config.scheduler is None
    assert config.runner is None
    assert config.live_update is None


def test_other_variables_alone_never_switch_it_on() -> None:
    env = {
        "FANFEED_ENVIRONMENT": "production",
        "FANFEED_LOG_LEVEL": "INFO",
        "DATABASE_URL": "postgresql://made-up-host/made-up-db",
        "FANFEED_SCHEDULER_START_DELAY_SECONDS": "0",
        "FANFEED_SCHEDULER_TICK_INTERVAL_SECONDS": "2",
    }
    assert load_wiring_config("production", env).service.scheduler_enabled is False


def test_the_process_environment_without_the_variable_gives_scheduler_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(SWITCH, raising=False)
    assert load_service_settings("production").scheduler_enabled is False
    assert load_wiring_config("production").runner is None


def test_only_an_explicit_true_word_switches_it_on() -> None:
    assert load_service_settings("production", {SWITCH: "true"}).scheduler_enabled is True
    assert load_service_settings("production", {SWITCH: "false"}).scheduler_enabled is False
