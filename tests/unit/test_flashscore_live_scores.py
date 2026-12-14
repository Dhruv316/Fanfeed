"""Flashscore day feed scores (A10a step 1). Offline: nothing here touches the network.

Two kinds of input:
- the REAL day feed samples in tests/fixtures/flashscore (read only; skipped, with a reason, when
  absent). Each real value was READ FROM THE RAW SAMPLE TEXT and is looked up again in the sample
  by plain string methods (`day_feed_raw_helpers`), so a wrongly copied value fails;
- values that are MADE UP in this file. They prove how values are treated, not what the site does.
"""

import socket
from dataclasses import FrozenInstanceError
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.flashscore.live_scores import Goals, goals_from_raw_scores
from fanfeed.sources.records import LiveStateRecord
from tests.unit.day_feed_raw_helpers import (
    FINISHED_TAB,
    LIVE_TAB,
    SAMPLE_SHA256,
    SAMPLES,
    match_records,
    record_of,
    sample_sha256,
)

needs_samples = pytest.mark.skipif(
    not all((SAMPLES / name).is_file() for name in SAMPLE_SHA256),
    reason="the two real day feed samples are not in tests/fixtures/flashscore",
)
SECRET = "SECRET-SCORE-4711"


@needs_samples
@pytest.mark.parametrize(
    ("feed", "match_id", "raw_home", "raw_away", "expected"),
    [
        # Live (second half): Arsenal v Bournemouth, AB 2, AC 13, read as AG 4, AH 1.
        pytest.param(LIVE_TAB, "Op5wFtYI", "4", "1", Goals(4, 1), id="live-arsenal"),
        # Live: Brighton v Everton, AG 2, AH 1 (the external hint says 2-1).
        pytest.param(LIVE_TAB, "lOdPxpQP", "2", "1", Goals(2, 1), id="live-brighton"),
        # Live (first half): Dep. A Coruna v Ath Bilbao, AG 0, AH 1.
        pytest.param(LIVE_TAB, "SOQJJNe2", "0", "1", Goals(0, 1), id="live-first-half"),
        # Finished: CR Belouizdad v Red Arrows, AB 3, AC 3, AG 4, AH 0.
        pytest.param(LIVE_TAB, "juRdztr4", "4", "0", Goals(4, 0), id="finished"),
        # Finished in the finished tab feed: Coventry v Aston Villa, AG 0, AH 6.
        pytest.param(FINISHED_TAB, "pfreXNmm", "0", "6", Goals(0, 6), id="finished-tab-0-6"),
        # A real 0-0 (abandoned match, AC 37): zero is a real value, kept as 0.
        pytest.param(LIVE_TAB, "tKzK1KJ0", "0", "0", Goals(0, 0), id="real-zero-zero"),
    ],
)
def test_scores_copied_from_real_samples(
    feed: str, match_id: str, raw_home: str, raw_away: str, expected: Goals
) -> None:
    record = record_of(feed, match_id)
    assert (record["AG"], record["AH"]) == (raw_home, raw_away)
    assert goals_from_raw_scores(raw_home, raw_away, 0) == expected


@needs_samples
def test_a_match_that_has_not_started_gets_no_score_and_no_invented_zero() -> None:
    # Coventry v Aston Villa in the live tab feed: AB 1, AC 1, and no AG or AH at all.
    record = record_of(LIVE_TAB, "pfreXNmm")
    assert record["AB"] == "1"
    assert "AG" not in record
    assert "AH" not in record
    goals = goals_from_raw_scores(record.get("AG"), record.get("AH"), 137)
    assert goals == Goals(home=None, away=None)
    assert goals.home is None
    assert goals.away is None


@needs_samples
def test_a_postponed_match_has_no_score_either() -> None:
    # Jablonec v Bohemians in the live tab feed: AB 3, AC 4 (postponed), no AG or AH.
    record = record_of(LIVE_TAB, "W0ZYZAwh")
    assert (record["AB"], record["AC"]) == ("3", "4")
    assert goals_from_raw_scores(record.get("AG"), record.get("AH"), 5) == Goals(None, None)


@needs_samples
@pytest.mark.parametrize("feed", [LIVE_TAB, FINISHED_TAB])
def test_every_entry_of_both_real_feeds_converts_and_agrees_with_a_plain_read(feed: str) -> None:
    both = neither = 0
    for position, record in enumerate(match_records(feed)):
        raw_home, raw_away = record.get("AG"), record.get("AH")
        goals = goals_from_raw_scores(raw_home, raw_away, position)
        if raw_home is None and raw_away is None:
            neither += 1
            assert goals == Goals(None, None)
        else:
            both += 1
            assert raw_home is not None
            assert raw_away is not None
            assert goals == Goals(int(raw_home), int(raw_away))
    # Counts made by the same plain read: AG and AH are always together (BUILD_LOG).
    expected_neither = {LIVE_TAB: 267 + 21, FINISHED_TAB: 7 + 23}[feed]
    assert neither == expected_neither
    assert both + neither == 953


@needs_samples
def test_the_feeds_show_period_scores_in_other_keys_and_the_totals_are_ag_ah() -> None:
    # Documented in the BUILD_LOG: Arsenal v Bournemouth is 4-1 in AG/AH, and its second-half
    # goals are BC 3, BD 0 (1st half 1-1 per the summary feed). Only the totals are read.
    record = record_of(LIVE_TAB, "Op5wFtYI")
    assert (record["BC"], record["BD"]) == ("3", "0")
    assert goals_from_raw_scores(record["AG"], record["AH"], 134) == Goals(4, 1)


@pytest.mark.parametrize(
    ("raw_home", "raw_away", "expected"),
    [
        # MADE UP values from here on.
        ("0", "0", Goals(0, 0)),
        ("10", "0", Goals(10, 0)),
        ("14", "13", Goals(14, 13)),
        ("99", "100", Goals(99, 100)),
        ("1000", "3", Goals(1000, 3)),
    ],
)
def test_made_up_valid_scores(raw_home: str, raw_away: str, expected: Goals) -> None:
    assert goals_from_raw_scores(raw_home, raw_away, 0) == expected


def test_zero_zero_is_a_score_and_absent_is_not() -> None:
    assert goals_from_raw_scores("0", "0", 0) == Goals(0, 0)
    assert goals_from_raw_scores(None, None, 0) == Goals(None, None)
    assert Goals(0, 0) != Goals(None, None)


def test_the_result_fits_the_live_state_record_rules() -> None:
    # The result goes into `LiveStateRecord` (home_score and away_score; both or neither).
    for raw in (("3", "2"), (None, None)):
        goals = goals_from_raw_scores(raw[0], raw[1], 0)
        record = LiveStateRecord.model_validate(
            {
                "source": Source.FLASHSCORE,
                "fetched_at": "2026-12-13T15:38:24+00:00",
                "match_id": "made-up-id",
                "status": "live",
                "home_score": goals.home,
                "away_score": goals.away,
            }
        )
        assert (record.home_score, record.away_score) == (goals.home, goals.away)


@pytest.mark.parametrize(
    ("raw_home", "raw_away", "words"),
    [
        # MADE UP: each refused form, the side that is wrong, and what the message may say.
        (SECRET, "1", "home score of entry 7 is not a whole number"),
        ("1", SECRET, "away score of entry 7 is not a whole number"),
        ("-1", "0", "home score of entry 7 is negative"),
        ("0", "-12", "away score of entry 7 is negative"),
        ("", "0", "home score of entry 7 is not a whole number"),
        (" 1", "0", "home score of entry 7 is not a whole number"),
        ("1 ", "0", "home score of entry 7 is not a whole number"),
        ("+1", "0", "home score of entry 7 is not a whole number"),
        ("1.0", "0", "home score of entry 7 is not a whole number"),
        ("1,000", "0", "home score of entry 7 is not a whole number"),
        ("01", "0", "home score of entry 7 is not a whole number"),
        ("٤", "0", "home score of entry 7 is not a whole number"),
        ("4a", "0", "home score of entry 7 is not a whole number"),
        ("-", "0", "home score of entry 7 is not a whole number"),
        ("5", None, "away score of entry 7 is missing while the home score is present"),
        (None, "5", "home score of entry 7 is missing while the away score is present"),
        ("9" * 5000, "0", "home score of entry 7 is too large"),
    ],
)
def test_unreadable_scores_raise_with_the_position_and_without_the_content(
    raw_home: str | None, raw_away: str | None, words: str
) -> None:
    with pytest.raises(SourceFormatError) as caught:
        goals_from_raw_scores(raw_home, raw_away, 7)
    message = str(caught.value)
    assert words in message
    assert SECRET not in message
    assert "99999" not in message
    assert caught.value.source is Source.FLASHSCORE
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


@pytest.mark.parametrize("raw", [4, 4.0, True, ["4"]])
def test_a_value_that_is_not_text_is_refused(raw: object) -> None:
    # MADE UP: the reader gives text only; a number is not converted, a bool is not a score.
    with pytest.raises(SourceFormatError, match="home score of entry 3 is not text"):
        goals_from_raw_scores(raw, "0", 3)  # type: ignore[arg-type]


def test_the_error_names_the_position_it_was_given() -> None:
    for position in (0, 41, 952):
        with pytest.raises(SourceFormatError, match=f"entry {position} "):
            goals_from_raw_scores("x", "0", position)


def test_goals_are_immutable() -> None:
    goals = Goals(1, 2)
    with pytest.raises(FrozenInstanceError):
        goals.home = 3  # type: ignore[misc]


def test_the_function_makes_no_network_call() -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network used")

    with patch.object(socket, "socket", refuse):
        assert goals_from_raw_scores("2", "1", 0) == Goals(2, 1)


@needs_samples
def test_the_real_samples_are_unchanged() -> None:
    for name, digest in SAMPLE_SHA256.items():
        assert sample_sha256(name) == digest
