"""Flashscore day feed kickoff (A10a step 1). Offline: nothing here touches the network.

Two kinds of input:
- the REAL day feed samples in tests/fixtures/flashscore (read only; skipped, with a reason, when
  absent). Each real raw value was READ FROM THE RAW SAMPLE TEXT and is looked up again in the
  sample by plain string methods. The expected UTC time of each was worked out by hand with the
  shell command `date -u -d @<seconds> "+%F %T"`, not with the code under test;
- values that are MADE UP in this file (labeled). The epoch seconds of the made-up dates were
  also made with `date -u -d "<date>" +%s`.
"""

import socket
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.flashscore import live_kickoff
from fanfeed.sources.flashscore.kickoff import kickoff_to_utc
from fanfeed.sources.flashscore.live_kickoff import day_feed_kickoff_to_utc
from tests.unit.day_feed_raw_helpers import (
    FINISHED_TAB,
    LIVE_TAB,
    SAMPLE_SHA256,
    SAMPLES,
    every_value,
    record_of,
    sample_sha256,
)

needs_samples = pytest.mark.skipif(
    not all((SAMPLES / name).is_file() for name in SAMPLE_SHA256),
    reason="the two real day feed samples are not in tests/fixtures/flashscore",
)
SECRET = "SECRET-KICKOFF-4711"


@needs_samples
@pytest.mark.parametrize(
    ("match_id", "raw", "expected"),
    [
        # Not started: Coventry v Aston Villa, AD 1797179400. The A10 study says 16:30 UTC.
        pytest.param(
            "pfreXNmm", "1797179400", datetime(2026, 12, 13, 16, 30, tzinfo=UTC), id="coventry"
        ),
        # Second half: Arsenal v Bournemouth, AD 1797170400 (date -u: 2026-12-13 14:00:00).
        pytest.param(
            "Op5wFtYI", "1797170400", datetime(2026, 12, 13, 14, 0, tzinfo=UTC), id="arsenal"
        ),
        # First half, La Liga: Dep. A Coruna v Ath Bilbao, AD 1797174900 (15:15:00).
        pytest.param(
            "SOQJJNe2", "1797174900", datetime(2026, 12, 13, 15, 15, tzinfo=UTC), id="la-coruna"
        ),
        # Finished the day before: CR Belouizdad v Red Arrows, AD 1797102000 (2026-12-12 19:00).
        pytest.param(
            "juRdztr4", "1797102000", datetime(2026, 12, 12, 19, 0, tzinfo=UTC), id="belouizdad"
        ),
    ],
)
def test_real_raw_kickoffs(match_id: str, raw: str, expected: datetime) -> None:
    assert record_of(LIVE_TAB, match_id)["AD"] == raw
    converted = day_feed_kickoff_to_utc(raw, 0)
    assert converted == expected
    assert converted.tzinfo is UTC
    assert converted.utcoffset() == timedelta(0)


@needs_samples
def test_the_same_match_has_the_same_kickoff_in_both_feeds() -> None:
    assert record_of(FINISHED_TAB, "Op5wFtYI")["AD"] == record_of(LIVE_TAB, "Op5wFtYI")["AD"]


@needs_samples
def test_every_kickoff_of_both_real_feeds_converts_to_aware_utc_in_the_documented_window() -> None:
    # BUILD_LOG: the day set runs from 2026-12-12 18:00 UTC to 2026-12-13 19:45 UTC. The window
    # is re-checked here with `date -u`: 1797098400 is 2026-12-12 18:00:00, 1797191100 is
    # 2026-12-13 19:45:00.
    first = datetime(2026, 12, 12, 18, 0, tzinfo=UTC)
    last = datetime(2026, 12, 13, 19, 45, tzinfo=UTC)
    for name in (LIVE_TAB, FINISHED_TAB):
        values = every_value(name, "AD")
        assert len(values) == 953
        converted = [day_feed_kickoff_to_utc(raw, position) for position, raw in enumerate(values)]
        assert all(value.tzinfo is UTC for value in converted)
        assert min(converted) == first
        assert max(converted) == last


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # MADE UP values (epoch seconds from `date -u -d "<date>" +%s`).
        ("1797206400", datetime(2026, 12, 14, 0, 0, 0, tzinfo=UTC)),  # midnight UTC
        ("1797206399", datetime(2026, 12, 13, 23, 59, 59, tzinfo=UTC)),  # one second before
        ("0000000000", datetime(1970, 1, 1, tzinfo=UTC)),  # the epoch itself
        # UK clock change, spring 2027-03-28: the local hour 01:00 does not exist; UTC is steady.
        ("1806195599", datetime(2027, 3, 28, 0, 59, 59, tzinfo=UTC)),
        ("1806195600", datetime(2027, 3, 28, 1, 0, 0, tzinfo=UTC)),
        # UK clock change, autumn 2026-10-25: the local hour 01:00 repeats; UTC is steady.
        ("1792890000", datetime(2026, 10, 25, 1, 0, 0, tzinfo=UTC)),
        # US clock changes (2027-03-14 07:00 UTC and 2027-11-07 06:00 UTC).
        ("1805007600", datetime(2027, 3, 14, 7, 0, 0, tzinfo=UTC)),
        ("1825567200", datetime(2027, 11, 7, 6, 0, 0, tzinfo=UTC)),
    ],
)
def test_made_up_kickoffs_midnight_and_clock_changes(raw: str, expected: datetime) -> None:
    converted = day_feed_kickoff_to_utc(raw, 0)
    assert converted == expected
    assert converted.tzinfo is UTC


def test_one_second_across_a_clock_change_is_still_one_second() -> None:
    before = day_feed_kickoff_to_utc("1806195599", 0)
    after = day_feed_kickoff_to_utc("1806195600", 1)
    assert after - before == timedelta(seconds=1)


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        # MADE UP: each unreadable form; the reason word is one of the A07 problem words.
        (SECRET, "not_10_digits"),
        ("17971704", "not_10_digits"),
        ("17971704000", "not_10_digits"),
        ("1797170400.0", "not_10_digits"),
        (" 797170400", "not_10_digits"),
        ("١٧٩٧١٧٠٤٠٠", "not_10_digits"),
        ("2026-12-13T14:00:00Z", "not_10_digits"),
        ("-179717040", "negative"),
        ("", "empty"),
        ("   ", "empty"),
        (None, "missing"),
        ("4102444800", "out_of_range"),
    ],
)
def test_unreadable_kickoffs_raise_with_the_position_and_without_the_text(
    raw: str | None, reason: str
) -> None:
    with pytest.raises(SourceFormatError) as caught:
        day_feed_kickoff_to_utc(raw, 12)
    message = str(caught.value)
    assert f"the kickoff of entry 12 is not usable ({reason})" in message
    assert SECRET not in message
    for piece in ("17971704", "4102444800", "2026-12-13"):
        assert piece not in message
    assert caught.value.source is Source.FLASHSCORE
    # The A07 error shows the value in its message: it must not stay reachable.
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_a_value_that_is_not_text_is_refused_without_its_content() -> None:
    # MADE UP: the reader gives text only.
    with pytest.raises(SourceFormatError, match=r"entry 4 is not usable \(wrong_type\)"):
        day_feed_kickoff_to_utc(1797170400, 4)  # type: ignore[arg-type]


def test_the_conversion_is_the_a07_one_imported_not_copied() -> None:
    assert vars(live_kickoff)["kickoff_to_utc"] is kickoff_to_utc
    for raw in ("1797170400", "1797179400", "0000000001"):
        assert day_feed_kickoff_to_utc(raw, 0) == kickoff_to_utc(raw)


def test_the_function_makes_no_network_call() -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network used")

    with patch.object(socket, "socket", refuse):
        assert day_feed_kickoff_to_utc("1797170400", 0).hour == 14


@needs_samples
def test_the_real_samples_are_unchanged() -> None:
    for name, digest in SAMPLE_SHA256.items():
        assert sample_sha256(name) == digest
