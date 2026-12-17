"""Service wiring settings (A12a step 1): defaults, validation, the production refusal."""

import json
from collections.abc import Iterator

import pytest
import structlog

from fanfeed.__main__ import main
from fanfeed.config.service import (
    DEFAULT_SCHEDULER_START_DELAY_SECONDS,
    MAX_SCHEDULER_START_DELAY_SECONDS,
    ServiceSettings,
    load_service_settings,
    load_wiring_config,
)
from fanfeed.config.settings import SettingsError


def test_the_defaults_are_scheduler_off_delay_ten_samples_off() -> None:
    settings = load_service_settings("local", {})
    assert settings.scheduler_enabled is False
    assert settings.scheduler_start_delay_seconds == 10.0
    assert DEFAULT_SCHEDULER_START_DELAY_SECONDS == 10.0
    assert settings.sources_from_samples is False


def test_the_defaults_are_the_same_in_production() -> None:
    settings = load_service_settings("production", {})
    assert settings.scheduler_enabled is False
    assert settings.sources_from_samples is False


@pytest.mark.parametrize("text", ["true", "TRUE", " True ", "1", "yes", "on"])
def test_true_words_switch_the_scheduler_on(text: str) -> None:
    env = {"FANFEED_SCHEDULER_ENABLED": text}
    assert load_service_settings("local", env).scheduler_enabled is True


@pytest.mark.parametrize("text", ["false", "FALSE", "0", "no", "off"])
def test_false_words_switch_it_off(text: str) -> None:
    env = {"FANFEED_SCHEDULER_ENABLED": text}
    assert load_service_settings("local", env).scheduler_enabled is False


def test_the_delay_is_read_from_the_environment() -> None:
    env = {"FANFEED_SCHEDULER_START_DELAY_SECONDS": "2.5"}
    assert load_service_settings("local", env).scheduler_start_delay_seconds == 2.5
    zero = {"FANFEED_SCHEDULER_START_DELAY_SECONDS": "0"}
    assert load_service_settings("local", zero).scheduler_start_delay_seconds == 0.0


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("FANFEED_SCHEDULER_ENABLED", "maybe"),
        ("FANFEED_SCHEDULER_ENABLED", ""),
        ("FANFEED_SCHEDULER_ENABLED", "2"),
        ("FANFEED_SOURCES_FROM_SAMPLES", "sure"),
        ("FANFEED_SCHEDULER_START_DELAY_SECONDS", "-1"),
        ("FANFEED_SCHEDULER_START_DELAY_SECONDS", "abc"),
        ("FANFEED_SCHEDULER_START_DELAY_SECONDS", "nan"),
        ("FANFEED_SCHEDULER_START_DELAY_SECONDS", "inf"),
        ("FANFEED_SCHEDULER_START_DELAY_SECONDS", str(MAX_SCHEDULER_START_DELAY_SECONDS + 1)),
    ],
)
def test_wrong_values_are_clear_errors_that_name_the_variable(name: str, value: str) -> None:
    with pytest.raises(SettingsError, match=name):
        load_service_settings("local", {name: value})


def test_the_error_does_not_leave_the_default_unnamed() -> None:
    with pytest.raises(SettingsError) as caught:
        load_service_settings("local", {"FANFEED_SCHEDULER_ENABLED": "perhaps"})
    assert "must be true or false" in str(caught.value)


def test_the_samples_switch_works_outside_production() -> None:
    env = {"FANFEED_SOURCES_FROM_SAMPLES": "true"}
    assert load_service_settings("local", env).sources_from_samples is True
    assert load_service_settings("staging", env).sources_from_samples is True


def test_the_samples_switch_refuses_to_start_in_production() -> None:
    env = {"FANFEED_SOURCES_FROM_SAMPLES": "true"}
    with pytest.raises(SettingsError, match="FANFEED_SOURCES_FROM_SAMPLES") as caught:
        load_service_settings("production", env)
    assert "production" in str(caught.value)


def test_the_samples_switch_off_is_fine_in_production() -> None:
    env = {"FANFEED_SOURCES_FROM_SAMPLES": "false"}
    assert load_service_settings("production", env).sources_from_samples is False


def test_the_model_is_frozen_and_rejects_unknown_fields() -> None:
    settings = ServiceSettings()
    with pytest.raises(ValueError, match="frozen"):
        settings.scheduler_enabled = True  # type: ignore[misc]
    with pytest.raises(ValueError, match="scheduler_enabled_typo"):
        ServiceSettings.model_validate({"scheduler_enabled_typo": True})


def test_with_the_scheduler_off_the_other_settings_are_not_read() -> None:
    # A wrong scheduler variable must not change how the service starts while it is off.
    config = load_wiring_config("local", {"FANFEED_LIVE_POLL_BASE_SECONDS": "not-a-number"})
    assert config.service.scheduler_enabled is False
    assert config.scheduler is None
    assert config.runner is None
    assert config.live_update is None


def test_with_the_scheduler_on_a_wrong_scheduler_value_is_a_clear_error() -> None:
    env = {"FANFEED_SCHEDULER_ENABLED": "true", "FANFEED_TICK_INTERVAL_SECONDS": "0"}
    with pytest.raises(SettingsError, match="FANFEED_TICK_INTERVAL_SECONDS"):
        load_wiring_config("local", env)


def test_with_the_scheduler_on_all_settings_are_loaded() -> None:
    config = load_wiring_config("local", {"FANFEED_SCHEDULER_ENABLED": "true"})
    assert config.scheduler is not None
    assert config.runner is not None
    assert config.live_update is not None
    assert config.runner.shutdown_grace_seconds == 10.0


# ---- the command `python -m fanfeed` ---------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset_structlog() -> Iterator[None]:
    # `main()` points the logs at the captured stdout of ONE test. Reset after it too, so no
    # later test inherits a logger that writes to a closed capture.
    structlog.reset_defaults()
    yield
    structlog.reset_defaults()


def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "FANFEED_ENVIRONMENT",
        "FANFEED_LOG_LEVEL",
        "PORT",
        "DATABASE_URL",
        "FANFEED_SCHEDULER_ENABLED",
        "FANFEED_SCHEDULER_START_DELAY_SECONDS",
        "FANFEED_SOURCES_FROM_SAMPLES",
    ):
        monkeypatch.delenv(name, raising=False)


def test_main_refuses_to_start_with_samples_in_production(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _clean_environment(monkeypatch)
    served: list[object] = []
    monkeypatch.setattr("fanfeed.__main__.serve", served.append)
    monkeypatch.setenv("FANFEED_ENVIRONMENT", "production")
    monkeypatch.setenv("FANFEED_SOURCES_FROM_SAMPLES", "true")
    assert main() == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "FANFEED_SOURCES_FROM_SAMPLES" in captured.err
    assert served == []


def test_main_returns_two_on_a_wrong_switch_and_does_not_serve(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _clean_environment(monkeypatch)
    served: list[object] = []
    monkeypatch.setattr("fanfeed.__main__.serve", served.append)
    monkeypatch.setenv("FANFEED_SCHEDULER_ENABLED", "perhaps")
    assert main() == 2
    assert "FANFEED_SCHEDULER_ENABLED" in capsys.readouterr().err
    assert served == []


def test_main_startup_line_says_the_scheduler_is_off_by_default(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _clean_environment(monkeypatch)
    monkeypatch.setattr("fanfeed.__main__.serve", lambda settings: None)
    assert main() == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["scheduler_enabled"] is False
