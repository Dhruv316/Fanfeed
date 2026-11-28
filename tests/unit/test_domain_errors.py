"""Tests for the typed error classes. Every value here is made up for a schema test."""

import pickle

import pytest

from fanfeed.domain import (
    FanFeedError,
    Source,
    SourceBlockedError,
    SourceEmptyResultError,
    SourceError,
    SourceFormatError,
    SourceTimeoutError,
)

_SOURCE_ERRORS = [
    SourceTimeoutError,
    SourceBlockedError,
    SourceFormatError,
    SourceEmptyResultError,
]


def test_base_error_hierarchy() -> None:
    assert issubclass(SourceError, FanFeedError)
    assert issubclass(FanFeedError, Exception)


@pytest.mark.parametrize("error_class", _SOURCE_ERRORS)
def test_each_error_class_carries_source_and_message(error_class: type[SourceError]) -> None:
    error = error_class(Source.FLASHSCORE, "made up message for a test")
    assert isinstance(error, SourceError)
    assert isinstance(error, FanFeedError)
    assert error.source is Source.FLASHSCORE
    assert error.message == "made up message for a test"
    assert str(error) == "flashscore: made up message for a test"


@pytest.mark.parametrize("error_class", _SOURCE_ERRORS)
def test_each_error_class_can_be_caught_as_source_error_and_base(
    error_class: type[SourceError],
) -> None:
    with pytest.raises(SourceError):
        raise error_class(Source.RUBISCORE, "made up message for a test")
    with pytest.raises(FanFeedError):
        raise error_class(Source.SCORES365, "made up message for a test")


@pytest.mark.parametrize("error_class", _SOURCE_ERRORS)
@pytest.mark.parametrize("message", ["", "   "])
def test_blank_message_is_rejected(error_class: type[SourceError], message: str) -> None:
    with pytest.raises(ValueError):
        error_class(Source.FLASHSCORE, message)


@pytest.mark.parametrize("error_class", _SOURCE_ERRORS)
def test_each_error_class_survives_pickling(error_class: type[SourceError]) -> None:
    error = error_class(Source.SCORES365, "made up message for a test")
    copy = pickle.loads(pickle.dumps(error))
    assert type(copy) is error_class
    assert copy.source is Source.SCORES365
    assert copy.message == "made up message for a test"


def test_error_classes_are_distinct() -> None:
    assert len(set(_SOURCE_ERRORS)) == 4
    assert not issubclass(SourceTimeoutError, SourceBlockedError)
