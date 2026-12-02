"""Flashscore kickoff conversion, build 2: typed errors and edge cases. Offline: no network.

Two kinds of input:
- values MADE UP in this file (never saved under tests/fixtures). Every expected UTC value was
  worked out by hand (a day count times 86400 plus the time of day, anchored on the La Liga
  page's own `tudate`) and checked separately with `date -u -d "<UTC time>" +%s`, not with the
  code under test. `test_made_up_pairs_agree_with_calendar_timegm` checks every pair again with
  a standard-library function that does not use the code under test;
- the REAL samples in tests/fixtures/flashscore (read only; tests skip with a reason when a
  sample is absent), used only to show that the samples are not changed.

The source gives a UTC epoch (docs/BUILD_LOG.md, "Kickoff time format and time-zone evidence").
So no local time is read, and the clock-change tests below show that the conversion has no gap
and no repeat at the UTC instants where the clocks of England and Spain change.
"""

import calendar
import copy
import hashlib
import pickle
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY
from fanfeed.sources.flashscore.fixtures_reader import RawFixtureEntry, read_raw_fixture_entries
from fanfeed.sources.flashscore.kickoff import (
    MAX_KICKOFF_SECONDS,
    KickoffValueError,
    kickoff_to_utc,
)

SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "flashscore"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
CAPTURED = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)  # MADE UP fetch time for a made-up page

# MADE UP. Anchor: the La Liga page says `tudate = 1795996800`, which is 2026-11-30 00:00:00 UTC
# (BUILD_LOG evidence). Plus 2 days (2 x 86400 = 172800) gives 1796169600 = 2026-12-02 00:00:00
# UTC. The minute before is minus 60 s (1796169540), the minute after plus 60 s (1796169660).
MIDNIGHT_CASES = [
    ("1796169540", datetime(2026, 12, 1, 23, 59, 0, tzinfo=UTC)),
    ("1796169599", datetime(2026, 12, 1, 23, 59, 59, tzinfo=UTC)),
    ("1796169600", datetime(2026, 12, 2, 0, 0, 0, tzinfo=UTC)),
    ("1796169601", datetime(2026, 12, 2, 0, 0, 1, tzinfo=UTC)),
    ("1796169660", datetime(2026, 12, 2, 0, 1, 0, tzinfo=UTC)),
]

# MADE UP. First and last second of one UTC day: 1796169600 (00:00:00) and 1796169600 + 86399 =
# 1796255999 (23:59:59). One second later, 1796256000, is the first second of the next day.
DAY_CASES = [
    ("1796169600", datetime(2026, 12, 2, 0, 0, 0, tzinfo=UTC)),
    ("1796255999", datetime(2026, 12, 2, 23, 59, 59, tzinfo=UTC)),
    ("1796256000", datetime(2026, 12, 3, 0, 0, 0, tzinfo=UTC)),
]

# MADE UP. 2028 is a leap year. 2028-01-01 00:00:00 UTC = 1830297600 (2027-01-01 is 1798761600,
# plus 365 days x 86400 = 31536000). Plus 59 days (31 of January + 28 of February) x 86400 =
# 5097600 gives 2028-02-29 00:00:00 UTC = 1835395200. The last second of 29 February is that plus
# 86399 = 1835481599, and 1835481600 is 1 March. 2027 is not a leap year: 2027-01-01 plus 59 days
# is 2027-03-01 00:00:00 UTC = 1803859200, and the second before it is still 28 February.
LEAP_DAY_CASES = [
    ("1835395199", datetime(2028, 2, 28, 23, 59, 59, tzinfo=UTC)),
    ("1835395200", datetime(2028, 2, 29, 0, 0, 0, tzinfo=UTC)),
    ("1835438400", datetime(2028, 2, 29, 12, 0, 0, tzinfo=UTC)),
    ("1835481599", datetime(2028, 2, 29, 23, 59, 59, tzinfo=UTC)),
    ("1835481600", datetime(2028, 3, 1, 0, 0, 0, tzinfo=UTC)),
    ("1803859199", datetime(2027, 2, 28, 23, 59, 59, tzinfo=UTC)),
    ("1803859200", datetime(2027, 3, 1, 0, 0, 0, tzinfo=UTC)),
]

# MADE UP. 2027-01-01 00:00:00 UTC = 1796169600 (2026-12-02) + 30 days x 86400 = 1798761600, so
# 1798761599 is 2026-12-31 23:59:59. 2028-01-01 is 1830297600 (see above), so 1830297599 is
# 2027-12-31 23:59:59.
NEW_YEAR_CASES = [
    ("1798761599", datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC)),
    ("1798761600", datetime(2027, 1, 1, 0, 0, 0, tzinfo=UTC)),
    ("1830297599", datetime(2027, 12, 31, 23, 59, 59, tzinfo=UTC)),
    ("1830297600", datetime(2028, 1, 1, 0, 0, 0, tzinfo=UTC)),
]

# MADE UP values near the UTC instants of the European clock changes: the last Sunday of March
# and of October, at 01:00:00 UTC (spring 2026-03-29, autumn 2026-10-25, spring 2027-03-28,
# autumn 2027-10-31; each was checked to be a Sunday and the last one of its month). That England
# and Spain both change at these instants is general knowledge, UNVERIFIED in the samples (no
# sample is in a clock-change period). The assertions below do not depend on it: they only check
# that the UTC conversion is continuous. Each value was worked out as day count x 86400 + 3600.
CLOCK_CHANGE_INSTANTS = [
    pytest.param(1774746000, id="spring-2026-03-29"),
    pytest.param(1792890000, id="autumn-2026-10-25"),
    pytest.param(1806195600, id="spring-2027-03-28"),
    pytest.param(1824944400, id="autumn-2027-10-31"),
]
CLOCK_CHANGE_CASES = [
    ("1774745999", datetime(2026, 3, 29, 0, 59, 59, tzinfo=UTC)),
    ("1774746000", datetime(2026, 3, 29, 1, 0, 0, tzinfo=UTC)),
    ("1774746001", datetime(2026, 3, 29, 1, 0, 1, tzinfo=UTC)),
    ("1792889999", datetime(2026, 10, 25, 0, 59, 59, tzinfo=UTC)),
    ("1792890000", datetime(2026, 10, 25, 1, 0, 0, tzinfo=UTC)),
    ("1792890001", datetime(2026, 10, 25, 1, 0, 1, tzinfo=UTC)),
    ("1806195599", datetime(2027, 3, 28, 0, 59, 59, tzinfo=UTC)),
    ("1806195600", datetime(2027, 3, 28, 1, 0, 0, tzinfo=UTC)),
    ("1806195601", datetime(2027, 3, 28, 1, 0, 1, tzinfo=UTC)),
    ("1824944399", datetime(2027, 10, 31, 0, 59, 59, tzinfo=UTC)),
    ("1824944400", datetime(2027, 10, 31, 1, 0, 0, tzinfo=UTC)),
    ("1824944401", datetime(2027, 10, 31, 1, 0, 1, tzinfo=UTC)),
]

# MADE UP. 2099-12-31 23:59:59 UTC = 4102444799: the last value that is accepted.
LAST_ACCEPTED = ("4102444799", datetime(2099, 12, 31, 23, 59, 59, tzinfo=UTC))

ALL_MADE_UP = [
    *MIDNIGHT_CASES,
    *DAY_CASES,
    *LEAP_DAY_CASES,
    *NEW_YEAR_CASES,
    *CLOCK_CHANGE_CASES,
    LAST_ACCEPTED,
]


@pytest.mark.parametrize(("raw", "expected"), ALL_MADE_UP)
def test_made_up_value_converts_to_the_hand_worked_utc(raw: str, expected: datetime) -> None:
    assert kickoff_to_utc(raw) == expected


@pytest.mark.parametrize(("raw", "expected"), ALL_MADE_UP)
def test_made_up_pairs_agree_with_calendar_timegm(raw: str, expected: datetime) -> None:
    # An independent check of the test data itself: calendar.timegm is not the code under test.
    assert calendar.timegm(expected.utctimetuple()) == int(raw)


@pytest.mark.parametrize(("raw", "expected"), ALL_MADE_UP)
def test_converted_value_is_never_naive(raw: str, expected: datetime) -> None:
    result = kickoff_to_utc(raw)
    assert result.tzinfo is UTC
    assert result.utcoffset() == timedelta(0)


def test_midnight_is_ordered_and_one_second_apart() -> None:
    results = [kickoff_to_utc(raw) for raw, _ in MIDNIGHT_CASES]
    assert results == sorted(results)
    assert results[2] - results[1] == timedelta(seconds=1)
    assert results[3] - results[2] == timedelta(seconds=1)
    assert results[2] - results[0] == timedelta(seconds=60)
    assert results[4] - results[2] == timedelta(seconds=60)


def test_the_result_is_the_utc_day_not_a_local_day() -> None:
    # MADE UP: 2026-12-01 23:30:00 UTC = 1796169600 - 1800 = 1796167800.
    late = kickoff_to_utc("1796167800")
    assert (late.date(), late.hour, late.minute) == (date(2026, 12, 1), 23, 30)
    # MADE UP: 2026-12-02 00:30:00 UTC = 1796169600 + 1800 = 1796171400.
    early = kickoff_to_utc("1796171400")
    assert (early.date(), early.hour, early.minute) == (date(2026, 12, 2), 0, 30)
    # The same instants for a viewer at a made-up fixed offset of one hour (NOT a claim about
    # any league or zone): for a viewer one hour ahead the late value is already the next day,
    # and for a viewer one hour behind the early value is still the previous day. The function
    # itself never applies an offset.
    ahead = timezone(timedelta(hours=1))
    behind = timezone(timedelta(hours=-1))
    assert late.astimezone(ahead).date() == date(2026, 12, 2)
    assert early.astimezone(behind).date() == date(2026, 12, 1)
    assert late.date() == date(2026, 12, 1)
    assert early.date() == date(2026, 12, 2)


def test_the_last_second_of_a_day_is_followed_by_the_next_day() -> None:
    last = kickoff_to_utc("1796255999")
    first = kickoff_to_utc("1796256000")
    assert first - last == timedelta(seconds=1)
    assert (first.date() - last.date()).days == 1


def test_there_is_a_leap_day_in_2028_and_none_in_2027() -> None:
    after_28_feb_2028 = kickoff_to_utc("1835395200")
    assert after_28_feb_2028.date() == date(2028, 2, 29)
    assert kickoff_to_utc("1835481600").date() == date(2028, 3, 1)
    # 2027: the next second after 28 February 23:59:59 is already 1 March.
    assert kickoff_to_utc("1803859200") - kickoff_to_utc("1803859199") == timedelta(seconds=1)
    assert kickoff_to_utc("1803859200").date() == date(2027, 3, 1)


def test_the_new_year_follows_the_last_second_of_december() -> None:
    last = kickoff_to_utc("1798761599")
    first = kickoff_to_utc("1798761600")
    assert (last.year, last.month, last.day) == (2026, 12, 31)
    assert (first.year, first.month, first.day) == (2027, 1, 1)
    assert first - last == timedelta(seconds=1)


@pytest.mark.parametrize("instant", CLOCK_CHANGE_INSTANTS)
def test_clock_change_instants_have_no_gap_and_no_repeat(instant: int) -> None:
    # No missing hour and no repeated hour: the second before, the instant and the second after
    # are one second apart, and the hour before and the hour after are exactly one hour apart.
    before = kickoff_to_utc(str(instant - 1))
    at = kickoff_to_utc(str(instant))
    after = kickoff_to_utc(str(instant + 1))
    assert at - before == timedelta(seconds=1)
    assert after - at == timedelta(seconds=1)
    assert kickoff_to_utc(str(instant + 3600)) - at == timedelta(hours=1)
    assert at - kickoff_to_utc(str(instant - 3600)) == timedelta(hours=1)
    # The value for an instant is one single moment: converting it twice gives equal results.
    assert kickoff_to_utc(str(instant)) == at


def test_the_last_accepted_value_and_the_first_refused_value() -> None:
    assert MAX_KICKOFF_SECONDS == 4102444800  # 2100-01-01 00:00:00 UTC
    assert kickoff_to_utc("4102444799").year == 2099
    problem = _fail("4102444800")
    assert problem.reason == "out_of_range"


def _fail(raw: Any) -> KickoffValueError:
    """Call the function with a bad value; check that it raises and returns nothing."""
    result: datetime | None = None
    with pytest.raises(KickoffValueError) as info:
        result = kickoff_to_utc(raw)
    assert result is None
    return info.value


def _check(raw: Any, reason: str, message_part: str) -> None:
    error = _fail(raw)
    assert isinstance(error, SourceFormatError)
    assert isinstance(error, ValueError)
    assert error.source is Source.FLASHSCORE
    assert error.reason == reason
    assert message_part in error.message
    assert str(error).startswith("flashscore: ")


def test_missing_value_none() -> None:
    _check(None, "missing", "missing")


def test_missing_value_absent_in_the_entry() -> None:
    # MADE UP page: the first record has no `AD` key at all, so the reader gives None.
    body = "SA÷1¬~AA÷MADEUP01¬AE÷Made Up Home¬AF÷Made Up Away¬~"
    entry = _entries(body)[0]
    assert entry.aa == "MADEUP01"
    assert entry.ad is None
    _check(entry.ad, "missing", "missing")


@pytest.mark.parametrize("raw", ["", " ", "   ", "\t\n ", "\u00a0"])
def test_empty_or_blank_value(raw: str) -> None:
    _check(raw, "empty", "empty or only spaces")


def test_empty_value_present_in_the_entry() -> None:
    # MADE UP page: the key `AD` is there but its value is empty, and one is only spaces.
    entries = _entries("SA÷1¬~AA÷MADEUP01¬AD÷¬~AA÷MADEUP02¬AD÷   ¬~")
    assert [entry.ad for entry in entries] == ["", "   "]
    for entry in entries:
        _check(entry.ad, "empty", "empty or only spaces")


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param(1795953600, id="int"),
        pytest.param(1795953600.0, id="float"),
        pytest.param(b"1795953600", id="bytes"),
        pytest.param(True, id="bool"),
        pytest.param(["1795953600"], id="list"),
    ],
)
def test_value_of_the_wrong_type(raw: Any) -> None:
    _check(raw, "wrong_type", "must be text")
    assert type(raw).__name__ in _fail(raw).message


@pytest.mark.parametrize("raw", ["-123456789", "-1795953600", "-0000000001", "-1"])
def test_negative_value(raw: str) -> None:
    _check(raw, "negative", "negative")


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param("abc", id="letters"),
        pytest.param("179595360", id="nine-digits"),
        pytest.param("17959536000", id="eleven-digits"),
        pytest.param("1795953600000", id="milliseconds-like"),
        pytest.param("1795953600 ", id="trailing-space"),
        pytest.param(" 1795953600", id="leading-space"),
        pytest.param("1795953600\n", id="trailing-newline"),
        pytest.param("1795953600.5", id="decimal-point"),
        pytest.param("1.79595e9", id="exponent"),
        pytest.param("+795953600", id="plus-sign"),
        pytest.param("17959536OO", id="letter-o-for-zero"),
        pytest.param("\u0661" * 10, id="non-ascii-digits"),
        pytest.param("2026-12-02T18:00:00Z", id="iso-text"),
    ],
)
def test_value_not_in_the_form_of_the_samples(raw: str) -> None:
    _check(raw, "not_10_digits", "is not 10 ASCII digits")


@pytest.mark.parametrize("raw", ["4102444800", "4102444801", "5000000000", "9999999999"])
def test_number_out_of_the_sensible_range(raw: str) -> None:
    _check(raw, "out_of_range", "out of range")
    assert raw in _fail(raw).message


def test_a_long_bad_value_is_shortened_in_the_message() -> None:
    error = _fail("x" * 500)
    assert len(error.message) < 120


def test_the_error_survives_pickle_and_copy() -> None:
    error = _fail("abc")
    for clone in (pickle.loads(pickle.dumps(error)), copy.copy(error), copy.deepcopy(error)):
        assert type(clone) is KickoffValueError
        assert clone.source is Source.FLASHSCORE
        assert clone.reason == "not_10_digits"
        assert clone.message == error.message


def test_the_error_message_must_not_be_blank() -> None:
    with pytest.raises(ValueError, match="non-empty message"):
        KickoffValueError(Source.FLASHSCORE, "  ", "empty")


def _entries(feed: str) -> tuple[RawFixtureEntry, ...]:
    page = f"<html><script>cjs.initialFeeds['fixtures'] = {{ data: `{feed}` }}</script></html>"
    raw = RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/fixtures/",
        status=200,
        headers={},
        body=page.encode("utf-8"),
        fetched_at=CAPTURED,
        elapsed_ms=0,
    )
    return tuple(read_raw_fixture_entries(raw).entries)


def _hashes() -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.glob("fixtures_*"))
        if path.is_file()
    }


def test_real_samples_are_unchanged_by_these_tests() -> None:
    present = [name for name in PAGES.values() if (SAMPLES / name).is_file()]
    if not present:
        pytest.skip("no real fixtures sample is present in tests/fixtures/flashscore")
    before = _hashes()
    for name in present:
        raw = RawResponse(
            source=Source.FLASHSCORE,
            url="https://made-up.invalid/fixtures/",
            status=200,
            headers={},
            body=(SAMPLES / name).read_bytes(),
            fetched_at=CAPTURED,
            elapsed_ms=0,
        )
        first = read_raw_fixture_entries(raw).entries[0]
        assert kickoff_to_utc(first.ad).tzinfo is UTC
    assert _hashes() == before
