"""`ParseResult.skipped` and `ParseResult.warnings` (A07b part 1). Offline, MADE UP data."""

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import ParseResult, build_result, empty_result
from fanfeed.sources.records import FixtureRecord

NOW = datetime(2026, 1, 1, tzinfo=UTC)
HASH = "0" * 64


def _raw() -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://example.invalid/x",
        status=200,
        headers={},
        body=b"x",
        fetched_at=NOW,
        elapsed_ms=1,
    )


def test_the_four_value_form_still_works_and_means_nothing_skipped_no_warnings() -> None:
    result: ParseResult[FixtureRecord] = ParseResult(Source.FLASHSCORE, NOW, HASH, ())
    assert result.skipped == 0
    assert result.warnings == ()


def test_build_result_and_empty_result_defaults() -> None:
    assert build_result(_raw(), ()).skipped == 0
    assert build_result(_raw(), ()).warnings == ()
    assert empty_result(_raw()).warnings == ()


def test_build_result_keeps_skipped_and_warnings_in_order() -> None:
    result: ParseResult[FixtureRecord] = build_result(
        _raw(), (), skipped=3, warnings=iter(["b", "a"])
    )
    assert result.skipped == 3
    assert result.warnings == ("b", "a")


def test_the_new_fields_are_checked() -> None:
    for bad in (-1, True, 1.5, "1"):
        with pytest.raises(ValueError, match="skipped"):
            ParseResult(Source.FLASHSCORE, NOW, HASH, (), skipped=bad)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="warnings"):
        ParseResult(Source.FLASHSCORE, NOW, HASH, (), warnings=["a"])  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="warnings"):
        ParseResult(Source.FLASHSCORE, NOW, HASH, (), warnings=(1,))  # type: ignore[arg-type]


def test_the_result_stays_frozen_and_equality_includes_the_new_fields() -> None:
    one: ParseResult[FixtureRecord] = build_result(_raw(), (), skipped=1, warnings=["w"])
    assert one == build_result(_raw(), (), skipped=1, warnings=["w"])
    assert one != build_result(_raw(), (), skipped=2, warnings=["w"])
    assert one != build_result(_raw(), (), skipped=1, warnings=["other"])
    with pytest.raises(FrozenInstanceError):
        one.skipped = 5  # type: ignore[misc]
