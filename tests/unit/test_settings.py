import pytest

from fanfeed.config.settings import Settings, SettingsError, load_settings


def test_defaults_when_nothing_is_set() -> None:
    settings = load_settings({})
    assert settings.environment == "local"
    assert settings.log_level == "INFO"


def test_valid_override_is_normalised() -> None:
    settings = load_settings({"FANFEED_ENVIRONMENT": " Production ", "FANFEED_LOG_LEVEL": "debug"})
    assert settings.environment == "production"
    assert settings.log_level == "DEBUG"


def test_unrelated_variables_are_ignored() -> None:
    assert load_settings({"PATH": "/usr/bin", "OTHER": "x"}) == Settings()


def test_invalid_log_level_fails_with_clear_error() -> None:
    with pytest.raises(SettingsError) as info:
        load_settings({"FANFEED_LOG_LEVEL": "LOUD"})
    message = str(info.value)
    assert "FANFEED_LOG_LEVEL" in message
    assert "LOUD" in message


@pytest.mark.parametrize("value", ["", "9prod", "has space"])
def test_invalid_environment_fails(value: str) -> None:
    with pytest.raises(SettingsError, match="FANFEED_ENVIRONMENT"):
        load_settings({"FANFEED_ENVIRONMENT": value})


def test_reads_process_environment_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FANFEED_LOG_LEVEL", "WARNING")
    assert load_settings().log_level == "WARNING"


def test_port_defaults_to_8000() -> None:
    assert load_settings({}).port == 8000


@pytest.mark.parametrize(
    ("value", "expected"),
    [("10000", 10000), ("1", 1), ("65535", 65535), (" 8080 ", 8080)],
)
def test_port_valid_override(value: str, expected: int) -> None:
    assert load_settings({"PORT": value}).port == expected


def test_port_is_read_from_plain_port_not_the_prefixed_name() -> None:
    assert load_settings({"FANFEED_PORT": "9999"}).port == 8000


@pytest.mark.parametrize("value", ["", "abc", "0", "-1", "65536", "99999"])
def test_invalid_port_fails_with_clear_error(value: str) -> None:
    with pytest.raises(SettingsError) as info:
        load_settings({"PORT": value})
    message = str(info.value)
    assert "PORT" in message
    assert "FANFEED_PORT" not in message
    assert repr(value) in message
