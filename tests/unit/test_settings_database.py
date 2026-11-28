"""Database settings (A04). The URL below is MADE UP for a settings test; it points nowhere."""

import json

import pytest

from fanfeed.config.settings import (
    Settings,
    SettingsError,
    is_valid_database_url,
    load_settings,
    variable_name,
)

PASSWORD = "hunter2-made-up-password"
FAKE_URL = f"postgresql://postgres.abcdefgh:{PASSWORD}@db.example.invalid:5432/postgres"


def test_database_url_is_optional() -> None:
    settings = load_settings({})
    assert settings.database_url is None
    assert settings.db_pool_size == 3
    assert settings.db_connect_timeout_seconds == 5


def test_database_url_is_read_from_plain_database_url() -> None:
    assert variable_name("database_url") == "DATABASE_URL"
    settings = load_settings({"DATABASE_URL": FAKE_URL})
    assert settings.database_url is not None
    assert settings.database_url.get_secret_value() == FAKE_URL


def test_prefixed_name_is_not_read() -> None:
    assert load_settings({"FANFEED_DATABASE_URL": FAKE_URL}).database_url is None


@pytest.mark.parametrize("value", ["", "   "])
def test_blank_database_url_counts_as_not_set(value: str) -> None:
    assert load_settings({"DATABASE_URL": value}).database_url is None


def test_secret_is_hidden_in_repr_str_and_dumps() -> None:
    settings = load_settings({"DATABASE_URL": FAKE_URL})
    for text in (repr(settings), str(settings), repr(settings.database_url)):
        assert PASSWORD not in text
        assert FAKE_URL not in text
    assert "database_url" not in settings.model_dump()
    assert PASSWORD not in json.dumps(settings.model_dump())
    assert PASSWORD not in settings.model_dump_json()


@pytest.mark.parametrize(
    "bad",
    [
        "not a url",
        "mysql://user:pw-made-up@host/db",
        "postgresql://:5432/db",
        "postgresql:///nohost",
        "postgresql://user:pw-made-up@host:notaport/db",
        "postgresql://user:pw-made-up@host:99999/db",
        "postgresql://user:pw made-up@host/db",
        "host=localhost password=pw-made-up",
    ],
)
def test_invalid_database_url_fails_and_never_echoes_the_value(bad: str) -> None:
    with pytest.raises(SettingsError) as info:
        load_settings({"DATABASE_URL": bad})
    message = str(info.value)
    assert "DATABASE_URL" in message
    assert "value hidden" in message
    assert "pw-made-up" not in message
    assert bad not in message
    # The chained Pydantic error must not repeat the value either.
    assert info.value.__cause__ is None or "pw-made-up" not in str(info.value.__cause__)


@pytest.mark.parametrize("scheme", ["postgresql", "postgres"])
def test_both_postgres_schemes_are_accepted(scheme: str) -> None:
    assert is_valid_database_url(f"{scheme}://user:pw@localhost:5432/db")


def test_url_without_port_or_path_is_accepted() -> None:
    assert is_valid_database_url("postgresql://user:pw@localhost")


@pytest.mark.parametrize(("value", "expected"), [("1", 1), ("10", 10), (" 4 ", 4)])
def test_pool_size_valid(value: str, expected: int) -> None:
    assert load_settings({"FANFEED_DB_POOL_SIZE": value}).db_pool_size == expected


@pytest.mark.parametrize("value", ["", "0", "11", "-1", "many", "2.5"])
def test_pool_size_invalid(value: str) -> None:
    with pytest.raises(SettingsError, match="FANFEED_DB_POOL_SIZE"):
        load_settings({"FANFEED_DB_POOL_SIZE": value})


@pytest.mark.parametrize(("value", "expected"), [("1", 1), ("30", 30), (" 7 ", 7)])
def test_connect_timeout_valid(value: str, expected: int) -> None:
    settings = load_settings({"FANFEED_DB_CONNECT_TIMEOUT_SECONDS": value})
    assert settings.db_connect_timeout_seconds == expected


@pytest.mark.parametrize("value", ["", "0", "31", "-5", "soon"])
def test_connect_timeout_invalid(value: str) -> None:
    with pytest.raises(SettingsError, match="FANFEED_DB_CONNECT_TIMEOUT_SECONDS"):
        load_settings({"FANFEED_DB_CONNECT_TIMEOUT_SECONDS": value})


def test_other_invalid_value_alongside_a_secret_still_hides_the_secret() -> None:
    with pytest.raises(SettingsError) as info:
        load_settings({"DATABASE_URL": "mysql://u:pw-made-up@h/d", "FANFEED_LOG_LEVEL": "LOUD"})
    message = str(info.value)
    assert "LOUD" in message  # non-secret values are still shown
    assert "pw-made-up" not in message


def test_defaults_equal_a_plain_settings_object() -> None:
    assert load_settings({}) == Settings()
