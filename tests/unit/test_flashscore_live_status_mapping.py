"""Flashscore day feed status table (A10a step 1). Offline: nothing here touches the network.

Two kinds of input:
- the REAL day feed samples in tests/fixtures/flashscore (read only; a test is skipped, with a
  reason, when a sample is absent). Every real value below was READ FROM THE RAW SAMPLE TEXT and
  each test also looks it up again in the sample with plain string methods (`day_feed_raw_helpers`),
  so a wrongly copied value fails;
- values that are MADE UP in this file. They prove how the lookup treats an unknown value and say
  nothing about the real site.
"""

import socket
from collections import Counter
from dataclasses import FrozenInstanceError
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import MatchStatus
from fanfeed.sources.flashscore.live_status_mapping import (
    LIVE_STATUS_TABLE,
    SEEN_BUT_UNMAPPED_LIVE_CODES,
    UNOBSERVED_LIVE_CODES,
    LiveStatusRow,
    map_live_status,
)
from fanfeed.sources.flashscore.status_mapping import FIXTURE_STATUS_TABLE, MappedStatus
from tests.unit.day_feed_raw_helpers import (
    FINISHED_TAB,
    LIVE_TAB,
    SAMPLE_SHA256,
    SAMPLES,
    every_value,
    match_records,
    record_of,
    sample_sha256,
)

pytestmark = pytest.mark.skipif(
    not all((SAMPLES / name).is_file() for name in SAMPLE_SHA256),
    reason="the two real day feed samples are not in tests/fixtures/flashscore",
)

# (code, status we expect, live feed match id, match, class AB), all read from LIVE_TAB.
REAL_ROWS = [
    pytest.param("1", MatchStatus.NOT_STARTED, "pfreXNmm", "Coventry v Aston Villa", "1", id="1"),
    pytest.param("12", MatchStatus.LIVE, "SOQJJNe2", "Dep. A Coruna v Ath Bilbao", "2", id="12"),
    pytest.param("38", MatchStatus.HALF_TIME, "fwJAMbbq", "Sabah FC v Safa Baku", "2", id="38"),
    pytest.param("13", MatchStatus.LIVE, "Op5wFtYI", "Arsenal v Bournemouth", "2", id="13"),
    pytest.param("6", MatchStatus.LIVE, "GMpEEoJj", "an extra time match", "2", id="6"),
    pytest.param("3", MatchStatus.FINISHED, "juRdztr4", "CR Belouizdad v Red Arrows", "3", id="3"),
    pytest.param("10", MatchStatus.FINISHED, "4p2DefR6", "an after extra time match", "3", id="10"),
    pytest.param("11", MatchStatus.FINISHED, "zwUtdXmo", "an after penalties match", "3", id="11"),
    pytest.param("4", MatchStatus.POSTPONED, "W0ZYZAwh", "Jablonec v Bohemians", "3", id="4"),
    pytest.param("37", MatchStatus.ABANDONED, "tKzK1KJ0", "Odishi 1919 v Gonio", "3", id="37"),
]
# Counts of every `AC` value in each feed, made with a regular expression over the raw text
# (the BUILD_LOG table "Flashscore day feed: where the fields sit", re-counted in A10a step 1).
COUNTS_LIVE = {
    "3": 497,
    "1": 267,
    "12": 91,
    "13": 56,
    "4": 21,
    "11": 8,
    "38": 7,
    "10": 3,
    "6": 1,
    "46": 1,
    "37": 1,
}
COUNTS_FINISHED = {"3": 897, "4": 23, "11": 10, "10": 10, "1": 7, "13": 5, "37": 1}
MATCHES_PER_FEED = 953


@pytest.mark.parametrize(("code", "expected", "match_id", "match", "status_class"), REAL_ROWS)
def test_each_mapped_value_copied_from_a_real_sample(
    code: str, expected: MatchStatus, match_id: str, match: str, status_class: str
) -> None:
    # `code` is the `AC` value of match `match_id` in the live tab feed; checked in the sample.
    record = record_of(LIVE_TAB, match_id)
    assert record["AC"] == code
    assert record["AB"] == status_class
    mapped = map_live_status(record["AC"])
    assert mapped == MappedStatus(status=expected, raw_status=code)
    assert mapped.is_known


def test_the_raw_value_is_kept_next_to_the_mapped_status() -> None:
    mapped = map_live_status("13")
    assert (mapped.status, mapped.raw_status) == (MatchStatus.LIVE, "13")


def test_code_46_is_seen_but_deliberately_unmapped() -> None:
    # Copied from the live tab feed: match zy9l3Cw8, AB 2, AC 46 ("Break Time" in the match page).
    record = record_of(LIVE_TAB, "zy9l3Cw8")
    assert (record["AB"], record["AC"]) == ("2", "46")
    assert set(SEEN_BUT_UNMAPPED_LIVE_CODES) == {"46"}
    mapped = map_live_status(record["AC"])
    assert mapped == MappedStatus(status=None, raw_status="46")
    assert not mapped.is_known


def test_every_mapped_code_is_a_row_once_and_the_table_is_immutable() -> None:
    codes = [row.code for row in LIVE_STATUS_TABLE]
    assert len(codes) == len(set(codes)) == len(REAL_ROWS)
    assert set(codes) == {str(param.values[0]) for param in REAL_ROWS}
    assert isinstance(LIVE_STATUS_TABLE, tuple)
    with pytest.raises(FrozenInstanceError):
        LIVE_STATUS_TABLE[0].code = "99"  # type: ignore[misc]
    assert all(isinstance(row, LiveStatusRow) for row in LIVE_STATUS_TABLE)


def test_the_code_1_row_takes_its_status_from_the_a07_table() -> None:
    # A07 maps the same code with the same meaning; the row reuses it, it is not a second table.
    row = next(row for row in LIVE_STATUS_TABLE if row.code == "1")
    assert row.status is FIXTURE_STATUS_TABLE["1"]
    assert row.status is MatchStatus.NOT_STARTED


def test_cancelled_has_no_row_because_no_sample_shows_it() -> None:
    assert MatchStatus.CANCELLED not in {row.status for row in LIVE_STATUS_TABLE}


@pytest.mark.parametrize("code", sorted(UNOBSERVED_LIVE_CODES))
def test_codes_no_feed_shows_are_unknown_and_never_guessed(code: str) -> None:
    # Named in the match pages (BUILD_LOG), in neither day feed: checked below.
    assert map_live_status(code) == MappedStatus(status=None, raw_status=code)


def test_unobserved_codes_really_occur_in_neither_feed() -> None:
    seen = set(every_value(LIVE_TAB, "AC")) | set(every_value(FINISHED_TAB, "AC"))
    assert not seen & UNOBSERVED_LIVE_CODES


@pytest.mark.parametrize("value", ["999", "abc", "13x", "012", "-1", "1.0"])
def test_a_made_up_unknown_value_does_not_crash_and_is_unmapped(value: str) -> None:
    # MADE UP values.
    assert map_live_status(value) == MappedStatus(status=None, raw_status=value)


@pytest.mark.parametrize("value", [" 13", "13 ", "\t3", "I3"])
def test_nothing_is_trimmed_or_normalised(value: str) -> None:
    # MADE UP: a code with a space around it is not the code (kept as given, not mapped).
    assert map_live_status(value).status is None
    assert map_live_status(value).raw_status == value


@pytest.mark.parametrize("value", [None, "", "   "])
def test_no_text_means_no_raw_status_to_keep(value: str | None) -> None:
    # MADE UP: the record field cannot hold an empty text, so no raw value is kept.
    assert map_live_status(value) == MappedStatus(status=None, raw_status=None)


def test_a_value_that_is_not_text_is_unknown_and_not_kept() -> None:
    # MADE UP: the reader gives text only; a number must not match "13" by accident.
    assert map_live_status(13) == MappedStatus(status=None, raw_status=None)  # type: ignore[arg-type]


def test_a_new_value_in_the_samples_must_be_in_the_table_or_listed_as_unknown() -> None:
    known = {row.code for row in LIVE_STATUS_TABLE} | SEEN_BUT_UNMAPPED_LIVE_CODES
    for name in (LIVE_TAB, FINISHED_TAB):
        values = set(every_value(name, "AC"))
        assert values <= known, f"{name} has a status code that is neither mapped nor listed"
    # And every code of the table or the unknown list is seen somewhere (nothing mapped unseen).
    seen = set(every_value(LIVE_TAB, "AC")) | set(every_value(FINISHED_TAB, "AC"))
    assert seen == known


@pytest.mark.parametrize(
    ("name", "expected"), [(LIVE_TAB, COUNTS_LIVE), (FINISHED_TAB, COUNTS_FINISHED)]
)
def test_the_evidence_counts_of_each_code_in_each_feed(name: str, expected: dict[str, int]) -> None:
    counted = Counter(every_value(name, "AC"))
    assert dict(counted) == expected
    assert sum(counted.values()) == MATCHES_PER_FEED


def test_every_entry_of_both_feeds_maps_without_error_and_the_class_agrees() -> None:
    # Class AB: 1 not started, 2 in play, 3 ended or called off (BUILD_LOG). Independent read.
    allowed: dict[str, set[MatchStatus | None]] = {
        "1": {MatchStatus.NOT_STARTED},
        "2": {MatchStatus.LIVE, MatchStatus.HALF_TIME, None},
        "3": {MatchStatus.FINISHED, MatchStatus.POSTPONED, MatchStatus.ABANDONED},
    }
    unmapped = 0
    for name in (LIVE_TAB, FINISHED_TAB):
        for record in match_records(name):
            mapped = map_live_status(record["AC"])
            assert mapped.raw_status == record["AC"]
            assert mapped.status in allowed[record["AB"]]
            unmapped += mapped.status is None
    assert unmapped == 1  # the one `46` entry, in the live tab feed only


def test_the_lookup_makes_no_network_call() -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network used")

    with patch.object(socket, "socket", refuse):
        assert map_live_status("12").status is MatchStatus.LIVE
        assert map_live_status("made up").status is None


def test_the_real_samples_are_unchanged() -> None:
    for name, digest in SAMPLE_SHA256.items():
        assert sample_sha256(name) == digest
