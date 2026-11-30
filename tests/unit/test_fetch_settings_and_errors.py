"""Fetch settings (A06) and the domain error changes (A06). Values are made up."""

import pickle

import pytest

from fanfeed.config.settings import Settings, SettingsError, load_settings
from fanfeed.domain import (
    FanFeedError,
    Source,
    SourceBlockedError,
    SourceError,
    SourceHttpStatusError,
    SourceUnavailableError,
)
from fanfeed.sources.fetch import FetchConfig

# ---- settings --------------------------------------------------------------------------------


def test_fetch_settings_defaults() -> None:
    settings = load_settings({})
    assert settings.fetch_timeout_seconds == 20.0
    assert settings.fetch_connect_timeout_seconds == 5.0
    assert settings.fetch_max_response_bytes == 8 * 1024 * 1024
    assert settings.fetch_max_redirects == 3
    assert settings.fetch_impersonate is None
    config = FetchConfig.from_settings(settings)
    assert config == FetchConfig()


def test_fetch_settings_read_from_the_environment_and_trim_spaces() -> None:
    settings = load_settings(
        {
            "FANFEED_FETCH_TIMEOUT_SECONDS": " 30.5 ",
            "FANFEED_FETCH_CONNECT_TIMEOUT_SECONDS": "2",
            "FANFEED_FETCH_MAX_RESPONSE_BYTES": "1048576",
            "FANFEED_FETCH_MAX_REDIRECTS": "0",
            "FANFEED_FETCH_IMPERSONATE": " chrome99 ",
        }
    )
    assert settings.fetch_timeout_seconds == 30.5
    assert settings.fetch_connect_timeout_seconds == 2.0
    assert settings.fetch_max_response_bytes == 1048576
    assert settings.fetch_max_redirects == 0
    assert settings.fetch_impersonate == "chrome99"
    config = FetchConfig.from_settings(settings)
    assert config.timeout_seconds == 30.5
    assert (config.max_redirects, config.impersonate) == (0, "chrome99")


def test_a_blank_impersonation_name_means_not_set() -> None:
    assert load_settings({"FANFEED_FETCH_IMPERSONATE": "  "}).fetch_impersonate is None
    assert load_settings({"FANFEED_FETCH_IMPERSONATE": ""}).fetch_impersonate is None


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("FANFEED_FETCH_TIMEOUT_SECONDS", "0"),
        ("FANFEED_FETCH_TIMEOUT_SECONDS", "-1"),
        ("FANFEED_FETCH_TIMEOUT_SECONDS", "abc"),
        ("FANFEED_FETCH_TIMEOUT_SECONDS", "nan"),
        ("FANFEED_FETCH_TIMEOUT_SECONDS", "inf"),
        ("FANFEED_FETCH_TIMEOUT_SECONDS", "121"),
        ("FANFEED_FETCH_CONNECT_TIMEOUT_SECONDS", "0"),
        ("FANFEED_FETCH_CONNECT_TIMEOUT_SECONDS", "soon"),
        ("FANFEED_FETCH_MAX_RESPONSE_BYTES", "100"),
        ("FANFEED_FETCH_MAX_RESPONSE_BYTES", "99999999999"),
        ("FANFEED_FETCH_MAX_RESPONSE_BYTES", "8MB"),
        ("FANFEED_FETCH_MAX_REDIRECTS", "-1"),
        ("FANFEED_FETCH_MAX_REDIRECTS", "11"),
        ("FANFEED_FETCH_MAX_REDIRECTS", "1.5"),
        ("FANFEED_FETCH_IMPERSONATE", "chrome 146"),
        ("FANFEED_FETCH_IMPERSONATE", "chrome/146"),
        ("FANFEED_FETCH_IMPERSONATE", "c" * 41),
    ],
)
def test_invalid_fetch_settings_fail_and_name_the_variable(variable: str, value: str) -> None:
    with pytest.raises(SettingsError, match=variable):
        load_settings({variable: value})


def test_a_connect_timeout_above_the_total_timeout_is_rejected_with_both_names() -> None:
    with pytest.raises(SettingsError) as info:
        load_settings(
            {"FANFEED_FETCH_TIMEOUT_SECONDS": "3", "FANFEED_FETCH_CONNECT_TIMEOUT_SECONDS": "4"}
        )
    assert "FANFEED_FETCH_CONNECT_TIMEOUT_SECONDS" in str(info.value)
    assert "FANFEED_FETCH_TIMEOUT_SECONDS" in str(info.value)


def test_settings_stay_frozen_and_have_no_secret_fields_for_fetching() -> None:
    settings = Settings()
    with pytest.raises(ValueError):
        settings.fetch_max_redirects = 5  # type: ignore[misc]
    fetch_fields = [name for name in Settings.model_fields if name.startswith("fetch_")]
    assert len(fetch_fields) == 5
    assert not any("cookie" in name or "token" in name or "secret" in name for name in fetch_fields)


# ---- domain errors ---------------------------------------------------------------------------


def test_the_blocked_error_still_works_with_two_arguments() -> None:
    error = SourceBlockedError(Source.FLASHSCORE, "blocked")
    assert error.status is None and error.retry_after_seconds is None
    assert str(error) == "flashscore: blocked"


def test_the_blocked_error_carries_status_and_retry_after_and_survives_pickling() -> None:
    error = SourceBlockedError(Source.RUBISCORE, "slow down", status=429, retry_after_seconds=30.0)
    copy = pickle.loads(pickle.dumps(error))
    assert type(copy) is SourceBlockedError
    assert (copy.source, copy.message) == (Source.RUBISCORE, "slow down")
    assert (copy.status, copy.retry_after_seconds) == (429, 30.0)


def test_the_blocked_error_refuses_a_negative_wait_and_a_blank_message() -> None:
    with pytest.raises(ValueError):
        SourceBlockedError(Source.RUBISCORE, "x", retry_after_seconds=-1.0)
    with pytest.raises(ValueError):
        SourceBlockedError(Source.RUBISCORE, " ")


def test_the_unavailable_error_is_retryable_by_default_and_survives_pickling() -> None:
    error = SourceUnavailableError(Source.SCORES365, "down")
    assert error.retryable is True and error.status is None
    other = SourceUnavailableError(Source.SCORES365, "gone", retryable=False, status=503)
    copy = pickle.loads(pickle.dumps(other))
    assert type(copy) is SourceUnavailableError
    assert (copy.retryable, copy.status, copy.message) == (False, 503, "gone")
    assert str(copy) == "scores365: gone"


def test_the_http_status_error_carries_the_status_and_survives_pickling() -> None:
    error = SourceHttpStatusError(Source.FLASHSCORE, "unexpected HTTP status 404", 404)
    copy = pickle.loads(pickle.dumps(error))
    assert type(copy) is SourceHttpStatusError
    assert (copy.status, copy.source) == (404, Source.FLASHSCORE)


@pytest.mark.parametrize("error_class", [SourceUnavailableError, SourceHttpStatusError])
def test_the_new_errors_are_source_errors_and_need_a_message(
    error_class: type[SourceError],
) -> None:
    assert issubclass(error_class, SourceError) and issubclass(error_class, FanFeedError)
    with pytest.raises(ValueError):
        if error_class is SourceHttpStatusError:
            SourceHttpStatusError(Source.RUBISCORE, "", 404)
        else:
            SourceUnavailableError(Source.RUBISCORE, "")
