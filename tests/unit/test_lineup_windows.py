"""A14b step 1: the pure lineup windows. Offline. Matches are MADE UP unless said otherwise."""

import copy
import hashlib
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fanfeed.config.lineups_poll import LineupsPollSettings
from fanfeed.db.planning_matches import PlanningMatch
from fanfeed.domain.enums import MatchStatus
from fanfeed.scheduler.lineup_windows import (
    LineupWindow,
    LineupWindowReason,
    plan_lineup_windows,
)
from tests.unit.test_watch_windows import make_match, make_unknown_status_match

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
SETTINGS = LineupsPollSettings()  # lead 90 min, grace 15 min
MINUTE = timedelta(minutes=1)
SECOND = timedelta(seconds=1)

SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "flashscore"
OFFICIAL_SAMPLE = "lineups_not_started_20261220-153544.json"
PREDICTED_SAMPLE = "lineups_lineup_unpublished_20261219-151852.json"


def planning(
    kickoff: datetime,
    status: MatchStatus = MatchStatus.NOT_STARTED,
    *,
    source_id: str | None = "made-up-src",
    match_id: str = "made-up-1",
) -> PlanningMatch:
    match = make_match(status, kickoff, match_id=match_id)
    return PlanningMatch(match=match, flashscore_match_id=source_id)


def one(item: PlanningMatch, now: datetime = NOW) -> LineupWindow:
    (window,) = plan_lineup_windows([item], SETTINGS, now=now)
    return window


@pytest.mark.parametrize(
    ("minutes_to_kickoff", "is_open"),
    [(91, False), (90, True), (89, True), (1, True), (0, True)],
)
def test_the_window_opens_at_the_lead_time(minutes_to_kickoff: int, is_open: bool) -> None:
    window = one(planning(NOW + minutes_to_kickoff * MINUTE))
    assert window.is_open is is_open
    assert window.after_kickoff is False
    expected = LineupWindowReason.OPEN if is_open else LineupWindowReason.WAITING
    assert window.reason is expected


@pytest.mark.parametrize(
    ("minutes_after_kickoff", "is_open"),
    [(14, True), (15, True), (16, False), (600, False)],
)
def test_the_window_closes_after_the_grace(minutes_after_kickoff: int, is_open: bool) -> None:
    window = one(planning(NOW - minutes_after_kickoff * MINUTE))
    assert window.is_open is is_open
    assert window.after_kickoff is is_open
    expected = LineupWindowReason.OPEN if is_open else LineupWindowReason.WINDOW_OVER
    assert window.reason is expected


def test_both_boundaries_are_inclusive_to_the_second() -> None:
    kickoff = NOW
    item = planning(kickoff)
    assert not one(item, kickoff - 90 * MINUTE - SECOND).is_open
    assert one(item, kickoff - 90 * MINUTE).is_open
    assert one(item, kickoff + 15 * MINUTE).is_open
    assert not one(item, kickoff + 15 * MINUTE + SECOND).is_open


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (MatchStatus.LIVE, LineupWindowReason.NOT_PRE_MATCH),
        (MatchStatus.HALF_TIME, LineupWindowReason.NOT_PRE_MATCH),
        (MatchStatus.FINISHED, LineupWindowReason.NOT_PRE_MATCH),
        (MatchStatus.POSTPONED, LineupWindowReason.NEVER_POLLED),
        (MatchStatus.CANCELLED, LineupWindowReason.NEVER_POLLED),
        (MatchStatus.ABANDONED, LineupWindowReason.NEVER_POLLED),
    ],
)
def test_other_statuses_have_no_window(status: MatchStatus, reason: LineupWindowReason) -> None:
    window = one(planning(NOW + 30 * MINUTE, status))
    assert not window.is_open
    assert window.reason is reason


def test_an_unknown_status_is_closed_and_flagged() -> None:
    match = make_unknown_status_match(NOW + 30 * MINUTE)
    window = one(PlanningMatch(match=match, flashscore_match_id="made-up-src"))
    assert not window.is_open
    assert window.unknown_status
    assert window.status == "suspended"


@pytest.mark.parametrize("source_id", [None, ""])
def test_a_match_without_a_source_id_is_flagged_and_not_polled(source_id: str | None) -> None:
    window = one(planning(NOW + 30 * MINUTE, source_id=source_id))
    assert not window.is_open
    assert window.no_source_id


def test_a_window_across_midnight() -> None:
    kickoff = datetime(2026, 12, 7, 0, 30, tzinfo=UTC)
    window = one(planning(kickoff), datetime(2026, 12, 6, 23, 0, tzinfo=UTC))
    assert window.is_open
    assert window.opens_at == datetime(2026, 12, 6, 23, 0, tzinfo=UTC)


def test_overlapping_matches_give_two_windows_in_input_order() -> None:
    items = [
        planning(NOW + 60 * MINUTE, match_id="made-up-b"),
        planning(NOW + 30 * MINUTE, match_id="made-up-a"),
    ]
    windows = plan_lineup_windows(items, SETTINGS, now=NOW)
    assert [(w.match_id, w.is_open) for w in windows] == [
        ("made-up-b", True),
        ("made-up-a", True),
    ]


def test_deterministic_and_inputs_not_changed() -> None:
    items = [planning(NOW + 30 * MINUTE), planning(NOW, source_id=None, match_id="made-up-2")]
    before = copy.deepcopy(items)
    first = plan_lineup_windows(items, SETTINGS, now=NOW)
    assert plan_lineup_windows(items, SETTINGS, now=NOW) == first
    assert items == before


def test_a_naive_now_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        plan_lineup_windows([], SETTINGS, now=datetime(2026, 12, 6, 12, 0))


def test_thousands_of_matches_are_fast() -> None:
    items = [planning(NOW + index * MINUTE, match_id=f"made-up-{index}") for index in range(5000)]
    started = time.perf_counter()
    windows = plan_lineup_windows(items, SETTINGS, now=NOW)
    assert time.perf_counter() - started < 5.0
    assert sum(window.is_open for window in windows) == 91


@pytest.mark.parametrize(
    ("sample", "captured", "kickoff", "is_open"),
    [
        (
            OFFICIAL_SAMPLE,
            datetime(2026, 12, 20, 15, 35, 44, tzinfo=UTC),
            datetime(2026, 12, 20, 16, 30, tzinfo=UTC),
            True,
        ),
        (
            PREDICTED_SAMPLE,
            datetime(2026, 12, 19, 15, 18, tzinfo=UTC),
            datetime(2026, 12, 19, 17, 30, tzinfo=UTC),
            False,
        ),
    ],
    ids=["official-inside", "predicted-outside"],
)
def test_times_derived_from_the_real_samples(
    sample: str, captured: datetime, kickoff: datetime, is_open: bool
) -> None:
    """DERIVED FROM THE SAMPLES: capture and kickoff times as recorded in BUILD_LOG A13a.

    The official lineup (about 54 minutes before kickoff) is inside a 90 minute window; the
    predicted one (about 2 h 12 min before) is outside it.
    """
    path = SAMPLES / sample
    if not path.is_file():
        pytest.skip(f"real sample {sample} is not in tests/fixtures/flashscore")
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    assert one(planning(kickoff), captured).is_open is is_open
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
