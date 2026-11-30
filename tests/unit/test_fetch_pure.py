"""Pure parts of the shared fetch client. Every value is MADE UP (hosts end in .invalid)."""

from datetime import UTC, datetime, timedelta

import pytest

from fanfeed.domain import (
    Source,
    SourceBlockedError,
    SourceHttpStatusError,
    SourceUnavailableError,
)
from fanfeed.sources.fetch import (
    ALLOWED_RESPONSE_HEADERS,
    FetchConfig,
    FetchRequest,
    ForbiddenHeaderError,
    ImpersonationError,
    RawResponse,
    clean_request_headers,
    pick_impersonation_target,
)
from fanfeed.sources.fetch.status_mapping import error_for_status, parse_retry_after
from fanfeed.sources.fetch.urls import redirect_target, safe_url_parts, same_host

NOW = datetime(2026, 11, 30, 12, 0, 0, tzinfo=UTC)


# ---- header cleaning -------------------------------------------------------------------------


def test_header_cleaning_drops_browser_managed_headers_and_keeps_the_rest() -> None:
    cleaned = clean_request_headers(
        {
            ":authority": "api.example.invalid",
            ":path": "/v1/demo",
            "Host": "api.example.invalid",
            "Content-Length": "0",
            "Connection": "keep-alive",
            "Accept-Encoding": "gzip, br",
            "User-Agent": "made-up-agent",
            "Sec-Ch-Ua": "made-up",
            "sec-fetch-mode": "cors",
            "SEC-FETCH-SITE": "same-origin",
            "Accept": "application/json",
            "Accept-Language": "en-US",
            "Origin": "https://example.invalid",
            "Referer": "https://example.invalid/page",
            "X-Demo": "keep me",
        }
    )
    assert cleaned == {
        "accept": "application/json",
        "accept-language": "en-US",
        "origin": "https://example.invalid",
        "referer": "https://example.invalid/page",
        "x-demo": "keep me",
    }


@pytest.mark.parametrize("name", ["cookie", "Cookie", "COOKIE", "Set-Cookie", "authorization"])
def test_header_cleaning_refuses_cookies_and_credentials_without_echoing_the_value(
    name: str,
) -> None:
    with pytest.raises(ForbiddenHeaderError) as info:
        clean_request_headers({"Accept": "*/*", name: "SECRETVALUE123"})
    assert name.lower() in str(info.value)
    assert "SECRETVALUE123" not in str(info.value)
    assert isinstance(info.value, ValueError)


def test_header_cleaning_of_nothing_is_nothing_and_does_not_change_the_input() -> None:
    given = {"Accept": "a", "User-Agent": "b"}
    assert clean_request_headers({}) == {}
    clean_request_headers(given)
    assert given == {"Accept": "a", "User-Agent": "b"}


# ---- impersonation target --------------------------------------------------------------------

NAMES = [
    "chrome99",
    "chrome142",
    "chrome146",
    "chrome145",
    "chrome133a",
    "chrome_android",
    "chrome",
    "safari260",
    "firefox147",
    "edge101",
]


def test_the_newest_chrome_wins_by_number_not_by_text() -> None:
    assert pick_impersonation_target(NAMES) == "chrome146"
    assert pick_impersonation_target(frozenset(NAMES)) == "chrome146"
    assert pick_impersonation_target(["chrome99", "chrome100"]) == "chrome100"


def test_an_explicit_name_wins_when_it_is_in_the_list() -> None:
    assert pick_impersonation_target(NAMES, "safari260") == "safari260"
    assert pick_impersonation_target(NAMES, "chrome99") == "chrome99"


def test_an_explicit_name_that_is_not_in_the_list_is_an_error_with_a_hint() -> None:
    with pytest.raises(ImpersonationError, match="chrome999") as info:
        pick_impersonation_target(NAMES, "chrome999")
    assert "FANFEED_FETCH_IMPERSONATE" in str(info.value)
    assert "chrome146" in str(info.value)


@pytest.mark.parametrize(
    "names",
    [[], ["safari260", "firefox147", "edge101"], ["chrome133a", "chrome_android", "chrome"]],
)
def test_no_numbered_chrome_in_the_list_is_an_error(names: list[str]) -> None:
    with pytest.raises(ImpersonationError, match="FANFEED_FETCH_IMPERSONATE"):
        pick_impersonation_target(names)


# ---- URL helpers -----------------------------------------------------------------------------


def test_safe_url_parts_keep_only_host_path_and_query_keys() -> None:
    safe = safe_url_parts("https://User:pw@Api.Example.invalid:8443/v1/x?token=SECRET&a=1&a=2&b=")
    assert safe.host == "api.example.invalid"
    assert safe.path == "/v1/x"
    assert safe.query_keys == ("token", "a", "b")
    assert "SECRET" not in repr(safe) and "pw" not in repr(safe)


def test_safe_url_parts_of_a_url_with_no_path_or_query() -> None:
    safe = safe_url_parts("http://api.example.invalid")
    assert (safe.host, safe.path, safe.query_keys) == ("api.example.invalid", "/", ())


@pytest.mark.parametrize(
    ("location", "expected"),
    [
        ("/ok", "https://api.example.invalid/ok"),
        ("next?x=1", "https://api.example.invalid/v1/next?x=1"),
        ("https://api.example.invalid/abs", "https://api.example.invalid/abs"),
        ("//other.example.invalid/x", "https://other.example.invalid/x"),
        ("", None),
        ("   ", None),
        (None, None),
        ("javascript:alert(1)", None),
        ("ftp://api.example.invalid/x", None),
    ],
)
def test_redirect_target(location: str | None, expected: str | None) -> None:
    assert redirect_target("https://api.example.invalid/v1/start", location) == expected


def test_same_host_ignores_case_port_and_scheme_but_not_the_host() -> None:
    assert same_host("https://API.example.invalid/a", "http://api.example.invalid:8080/b")
    assert not same_host("https://api.example.invalid/a", "https://other.example.invalid/a")
    assert not same_host("https://api.example.invalid/a", "https://api.example.invalid.evil/a")
    assert not same_host("not a url", "also not a url")


# ---- status mapping and Retry-After ----------------------------------------------------------


@pytest.mark.parametrize("status", [200, 201, 204, 299])
def test_success_statuses_have_no_error(status: int) -> None:
    assert error_for_status(Source.RUBISCORE, status, None, NOW) is None


def test_403_and_429_are_blocks_and_429_carries_retry_after() -> None:
    forbidden = error_for_status(Source.FLASHSCORE, 403, None, NOW)
    assert isinstance(forbidden, SourceBlockedError)
    assert forbidden.status == 403 and forbidden.retry_after_seconds is None
    limited = error_for_status(Source.FLASHSCORE, 429, "120", NOW)
    assert isinstance(limited, SourceBlockedError)
    assert limited.status == 429 and limited.retry_after_seconds == 120.0
    assert limited.source is Source.FLASHSCORE


@pytest.mark.parametrize("status", [500, 502, 503, 504, 599])
def test_5xx_is_unavailable_and_retryable(status: int) -> None:
    error = error_for_status(Source.SCORES365, status, None, NOW)
    assert isinstance(error, SourceUnavailableError)
    assert error.retryable is True and error.status == status


@pytest.mark.parametrize("status", [100, 300, 304, 305, 400, 401, 404, 410, 418])
def test_other_statuses_are_http_status_errors_that_carry_the_status(status: int) -> None:
    error = error_for_status(Source.RUBISCORE, status, None, NOW)
    assert isinstance(error, SourceHttpStatusError)
    assert error.status == status and str(status) in error.message


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0", 0.0),
        ("30", 30.0),
        (" 45 ", 45.0),
        ("86400", 86400.0),
        ("86401", None),
        ("", None),
        ("   ", None),
        (None, None),
        ("-5", None),
        ("1.5", None),
        ("soon", None),
        ("٣٠", None),
        ("Mon, 30 Nov 2026 12:02:00 GMT", 120.0),
        ("Mon, 30 Nov 2026 11:00:00 GMT", 0.0),
        ("Tue, 01 Dec 2026 13:00:00 GMT", None),
    ],
)
def test_parse_retry_after(value: str | None, expected: float | None) -> None:
    assert parse_retry_after(value, NOW) == expected


# ---- request, response and config values -----------------------------------------------------


@pytest.mark.parametrize(
    "url",
    ["", "not a url", "ftp://api.example.invalid/x", "https:///path", "http://h.invalid:99999/x"],
)
def test_a_request_needs_an_http_url_with_a_host(url: str) -> None:
    with pytest.raises(ValueError):
        FetchRequest(Source.RUBISCORE, url)


def test_a_request_has_empty_headers_by_default_and_is_frozen() -> None:
    request = FetchRequest(Source.RUBISCORE, "https://api.example.invalid/x")
    assert dict(request.headers) == {}
    with pytest.raises(AttributeError):
        request.url = "https://other.invalid/"  # type: ignore[misc]


def test_a_raw_response_needs_a_timezone_aware_time_and_a_sane_elapsed_time() -> None:
    kwargs = {
        "source": Source.RUBISCORE,
        "url": "https://api.example.invalid/x",
        "status": 200,
        "headers": {},
        "body": b"",
    }
    ok = RawResponse(**kwargs, fetched_at=NOW, elapsed_ms=5)  # type: ignore[arg-type]
    assert ok.redirects == 0 and ok.fetched_at.utcoffset() == timedelta(0)
    with pytest.raises(ValueError, match="timezone"):
        naive = datetime(2026, 11, 30)
        RawResponse(**kwargs, fetched_at=naive, elapsed_ms=5)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="elapsed"):
        RawResponse(**kwargs, fetched_at=NOW, elapsed_ms=-1)  # type: ignore[arg-type]


def test_printing_a_request_or_response_shows_no_url_header_or_body() -> None:
    secret_url = "https://api.example.invalid/x?token=SECRETVALUE123"
    request = FetchRequest(Source.RUBISCORE, secret_url, {"X-Sign": "SECRETHEADER456"})
    response = RawResponse(
        source=Source.RUBISCORE,
        url=secret_url,
        status=200,
        headers={"content-type": "text/plain"},
        body=b"SECRETBODY789",
        fetched_at=NOW,
        elapsed_ms=1,
    )
    shown = repr(request) + repr(response)
    assert not any(s in shown for s in ("SECRETVALUE123", "SECRETHEADER456", "SECRETBODY789"))


def test_the_response_header_allowlist_is_small_and_has_no_cookie() -> None:
    assert "content-type" in ALLOWED_RESPONSE_HEADERS
    assert "retry-after" in ALLOWED_RESPONSE_HEADERS
    assert len(ALLOWED_RESPONSE_HEADERS) <= 6
    assert not {"set-cookie", "cookie", "authorization"} & set(ALLOWED_RESPONSE_HEADERS)


def test_fetch_config_defaults_and_validation() -> None:
    config = FetchConfig()
    assert config.max_response_bytes == 8 * 1024 * 1024
    assert config.max_redirects == 3
    assert config.impersonate is None
    for bad in (
        {"timeout_seconds": 1.0, "connect_timeout_seconds": 2.0},
        {"connect_timeout_seconds": 0.0},
        {"max_response_bytes": 0},
        {"max_redirects": -1},
    ):
        with pytest.raises(ValueError):
            FetchConfig(**bad)
