"""Block detection (A06a-2 part 1): a pure check of a response. All data is MADE UP."""

from datetime import UTC, datetime
from typing import Any

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceBlockedError, SourceFormatError
from fanfeed.sources.fetch import block_detection
from fanfeed.sources.fetch.block_detection import check_response
from fanfeed.sources.fetch.models import EXPECT_VALUES, Expect, FetchRequest, RawResponse

SOURCE = Source.SCORES365
SECRET_BODY = b"<html>SECRET-BODY-TEXT https://secret.example.invalid/?token=abc</html>"


def response(
    body: bytes = b"{}",
    content_type: str | None = "application/json",
    status: int = 200,
    headers: dict[str, str] | None = None,
) -> RawResponse:
    all_headers = dict(headers or {})
    if content_type is not None:
        all_headers["content-type"] = content_type
    return RawResponse(
        source=SOURCE,
        url="https://example.invalid/made-up",
        status=status,
        headers=all_headers,
        body=body,
        fetched_at=datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
        elapsed_ms=1,
    )


def blocked(resp: RawResponse, expect: Any) -> bool:
    error = check_response(resp, expect)
    if error is None:
        return False
    assert type(error) is SourceBlockedError
    return True


def changed(resp: RawResponse, expect: Any) -> bool:
    error = check_response(resp, expect)
    if error is None:
        return False
    assert type(error) is SourceFormatError
    return True


# ---- the request value ------------------------------------------------------------------------


def test_expect_defaults_to_any_and_accepts_the_four_values() -> None:
    assert FetchRequest(source=SOURCE, url="https://example.invalid/x").expect == "any"
    values: tuple[Expect, ...] = ("json", "html", "text", "any")
    assert set(values) == set(EXPECT_VALUES)
    for value in values:
        request = FetchRequest(source=SOURCE, url="https://example.invalid/x", expect=value)
        assert request.expect == value


def test_a_wrong_expect_is_refused() -> None:
    with pytest.raises(ValueError, match="expect"):
        FetchRequest(source=SOURCE, url="https://example.invalid/x", expect="xml")  # type: ignore[arg-type]


# ---- suspected block: a page where data was expected ------------------------------------------


@pytest.mark.parametrize("expect", ["json", "text"])
@pytest.mark.parametrize(
    "body",
    [
        b"<!DOCTYPE html><html></html>",
        b"<html><body>x</body></html>",
        b"  \n\t<HTML>",
        b"\xef\xbb\xbf<!doctype html>",
    ],
)
def test_an_html_page_where_json_or_text_was_expected_is_a_suspected_block(
    expect: Expect, body: bytes
) -> None:
    assert blocked(response(body, "text/html; charset=utf-8"), expect)


@pytest.mark.parametrize("expect", ["json", "text"])
def test_html_content_type_alone_is_enough(expect: Expect) -> None:
    assert blocked(response(b"anything", "text/html"), expect)
    assert blocked(response(b"anything", "application/xhtml+xml"), expect)
    assert blocked(response(b"anything", "TEXT/HTML ; charset=UTF-8"), expect)


@pytest.mark.parametrize("expect", ["json", "text"])
def test_an_html_body_with_a_json_or_missing_content_type_is_still_suspected(
    expect: Expect,
) -> None:
    assert blocked(response(b"<!doctype html><title>x</title>", "application/json"), expect)
    assert blocked(response(b"<!doctype html><title>x</title>", None), expect)


def test_the_message_names_the_source_and_status_but_never_the_body_or_url() -> None:
    error = check_response(response(SECRET_BODY, "text/html"), "json")
    assert isinstance(error, SourceBlockedError)
    text = str(error)
    assert text.startswith("scores365:")
    assert "HTTP 200" in text
    for secret in ("SECRET", "token", "example.invalid", "abc"):
        assert secret not in text
    assert error.status is None
    assert error.retry_after_seconds is None


def test_the_documented_challenge_header_is_a_suspected_block_for_every_expectation() -> None:
    marker = {"cf-mitigated": "challenge"}
    for expect in ("json", "html", "text"):
        assert blocked(response(b"{}", "application/json", headers=marker), expect)
        assert blocked(response(b"<html>", "text/html", headers=marker), expect)
    assert not blocked(response(b"{}", headers={"cf-mitigated": "other"}), "json")
    assert not blocked(response(b"{}", headers={"cf-mitigated": " Challenge "}), "any")


# ---- format change ----------------------------------------------------------------------------


def test_a_non_json_answer_where_json_was_expected_is_a_format_change() -> None:
    assert changed(response(b"id|name|score", "text/plain"), "json")
    assert changed(response(b"<?xml version='1.0'?><a/>", "application/xml"), "json")
    assert changed(response(b"\x89PNG", "image/png"), "json")


def test_an_empty_body_where_json_or_html_was_expected_is_a_format_change() -> None:
    assert changed(response(b"", "application/json"), "json")
    assert changed(response(b"", None), "json")
    assert changed(response(b"", "text/html"), "html")


def test_json_where_html_was_expected_is_a_format_change() -> None:
    assert changed(response(b'{"a": 1}', "application/json"), "html")
    assert changed(response(b'{"a": 1}', "application/vnd.api+json"), "html")
    assert changed(response(b"[1, 2]", None), "html")


def test_another_content_type_where_html_was_expected_is_a_format_change() -> None:
    assert changed(response(b"plain words", "text/plain"), "html")
    assert changed(response(b"\x00\x01", "application/octet-stream"), "html")


def test_a_binary_content_type_where_text_was_expected_is_a_format_change() -> None:
    assert changed(response(b"\x89PNG", "image/png"), "text")
    assert changed(response(b"....", "audio/mpeg"), "text")


# ---- what must NOT be flagged -----------------------------------------------------------------


@pytest.mark.parametrize(
    "ct",
    [
        "application/json",
        "application/json; charset=utf-8",
        "application/ld+json",
        "Application/JSON",
    ],
)
def test_json_answers_pass_when_json_was_expected(ct: str) -> None:
    assert check_response(response(b'{"a": 1}', ct), "json") is None
    assert check_response(response(b"[]", ct), "json") is None


def test_json_with_a_plain_text_content_type_passes_when_the_body_looks_like_json() -> None:
    assert check_response(response(b' \n{"a": 1}', "text/plain"), "json") is None
    assert check_response(response(b"\xef\xbb\xbf[1]", "application/javascript"), "json") is None


def test_a_missing_or_empty_content_type_passes_unless_something_clearly_contradicts() -> None:
    assert check_response(response(b'{"a":1}', None), "json") is None
    assert check_response(response(b'{"a":1}', ""), "json") is None
    assert check_response(response(b"words", None), "json") is None  # doubt means pass
    assert check_response(response(b"words", None), "text") is None
    assert check_response(response(b"<!doctype html><p>", None), "html") is None
    assert check_response(response(b"words", None), "html") is None


def test_html_passes_when_html_was_expected() -> None:
    assert (
        check_response(response(b"<!doctype html><p>x", "text/html; charset=utf-8"), "html") is None
    )
    assert check_response(response(b"<p>fragment", "text/html"), "html") is None
    assert check_response(response(b"<html>", "application/xhtml+xml"), "html") is None


def test_text_passes_for_any_non_html_non_binary_answer() -> None:
    assert check_response(response(b"a|b|c", "text/plain"), "text") is None
    assert check_response(response(b"", "text/plain"), "text") is None
    assert check_response(response(b'{"a":1}', "application/json"), "text") is None
    assert check_response(response(b"x", "application/octet-stream"), "text") is None


@pytest.mark.parametrize("expect", ["json", "html", "text", "any"])
def test_a_204_is_always_a_valid_answer(expect: Expect) -> None:
    assert check_response(response(b"", None, status=204), expect) is None
    assert check_response(response(b"", "text/html", status=204), expect) is None
    assert (
        check_response(
            response(b"", None, status=204, headers={"cf-mitigated": "challenge"}), expect
        )
        is None
    )


@pytest.mark.parametrize("status", [301, 304, 403, 404, 429, 500, 503])
def test_other_statuses_are_not_judged_here(status: int) -> None:
    assert check_response(response(b"<html>", "text/html", status=status), "json") is None


@pytest.mark.parametrize("body", [b"<html>", b"", b"words", SECRET_BODY])
def test_expect_any_never_flags(body: bytes) -> None:
    for ct in ("text/html", "application/json", None):
        assert check_response(response(body, ct), "any") is None


def test_only_the_beginning_of_a_huge_body_is_looked_at() -> None:
    huge = b'{"a": "' + b"x" * 10_000_000 + b'"}'
    assert check_response(response(huge, "application/json"), "json") is None
    # An html marker far beyond the sniffed beginning is not seen (by design: cheap and generic).
    late = b"x" * (block_detection.SNIFF_BYTES + 10) + b"<!doctype html>"
    assert check_response(response(late, None), "json") is None


def test_the_markers_live_in_one_place() -> None:
    assert block_detection.CHALLENGE_HEADER == "cf-mitigated"
    assert block_detection.CHALLENGE_HEADER_VALUE == "challenge"
    assert b"<!doctype html" in block_detection.HTML_START_MARKERS
    # The module has no word-based block-page marker.
    source = (
        __import__("pathlib").Path(block_detection.__file__).read_text(encoding="utf-8").lower()
    )
    for guess in ("just a moment", 'captcha"', "access denied", "attention required"):
        assert f'b"{guess}' not in source
