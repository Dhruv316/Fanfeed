"""Pure watch-window planning (A09 part 1). Offline. Every match here is MADE UP.

All boundaries are inclusive (see src/fanfeed/scheduler/windows.py): a window is open from
`opens_at` to `closes_at`, both moments included. `NOW` is fixed; the code never reads the clock.
"""

import copy
import inspect
import time
from datetime import UTC, datetime, timedelta, timezone
from typing import cast

import pytest

from fanfeed.config.scheduler import SchedulerSettings
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.models import Match
from fanfeed.scheduler import windows as windows_module
from fanfeed.scheduler.windows import WatchWindow, WindowReason, plan_watch_windows

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
SETTINGS = SchedulerSettings()  # lead 10 min, grace 15 min, cap 3 hours
MINUTE = timedelta(minutes=1)
SECOND = timedelta(seconds=1)
HOUR = timedelta(hours=1)
CAP = 3 * HOUR


def make_match(
    status: MatchStatus,
    kickoff: datetime,
    *,
    updated_at: datetime | None = None,
    match_id: str = "made-up-1",
) -> Match:
    """A MADE UP match. `updated_at` defaults to a day before the kickoff."""
    return Match(
        id=match_id,
        league_id="made-up-league",
        home_team_id="made-up-home",
        away_team_id="made-up-away",
        kickoff=kickoff,
        status=status,
        source=Source.FLASHSCORE,
        updated_at=updated_at if updated_at is not None else kickoff - 24 * HOUR,
    )


def make_unknown_status_match(kickoff: datetime, status: str = "suspended") -> Match:
    """A MADE UP match whose status is not in the enum (what a future enum value would look like).

    `model_construct` skips validation on purpose: the planner must survive such a value.
    """
    return Match.model_construct(
        id="made-up-unknown",
        league_id="made-up-league",
        home_team_id="made-up-home",
        away_team_id="made-up-away",
        kickoff=kickoff,
        status=cast(MatchStatus, status),  # a wrong type on purpose, see the docstring
        minute=None,
        added_time=None,
        home_score=None,
        away_score=None,
        source=Source.FLASHSCORE,
        updated_at=kickoff,
    )


def one(match: Match, now: datetime = NOW, settings: SchedulerSettings = SETTINGS) -> WatchWindow:
    windows = plan_watch_windows([match], settings, now=now)
    assert len(windows) == 1
    return windows[0]


# ---- not_started ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("minutes_to_kickoff", "is_open", "reason"),
    [
        (9, True, WindowReason.NOT_STARTED_OPEN),
        (10, True, WindowReason.NOT_STARTED_OPEN),  # exactly the lead time: inclusive
        (11, False, WindowReason.NOT_STARTED_WAITING),
        (600, False, WindowReason.NOT_STARTED_WAITING),
    ],
)
def test_not_started_opens_ten_minutes_before_kickoff(
    minutes_to_kickoff: int, is_open: bool, reason: WindowReason
) -> None:
    kickoff = NOW + minutes_to_kickoff * MINUTE
    window = one(make_match(MatchStatus.NOT_STARTED, kickoff))
    assert window.is_open is is_open
    assert window.reason is reason
    assert window.opens_at == kickoff - 10 * MINUTE
    assert window.closes_at == kickoff + CAP


def test_not_started_one_second_either_side_of_the_lead_time() -> None:
    kickoff = NOW + 10 * MINUTE
    match = make_match(MatchStatus.NOT_STARTED, kickoff)
    assert one(match, NOW - SECOND).is_open is False
    assert one(match, NOW).is_open is True
    assert one(match, NOW + SECOND).is_open is True


def test_not_started_just_after_kickoff_is_still_open() -> None:
    kickoff = NOW - SECOND
    window = one(make_match(MatchStatus.NOT_STARTED, kickoff))
    assert window.is_open is True
    assert window.reason is WindowReason.NOT_STARTED_OPEN
    assert window.stale_fixture is False


def test_not_started_at_the_cap_and_one_second_either_side() -> None:
    match = make_match(MatchStatus.NOT_STARTED, NOW - CAP)  # now is exactly kickoff + cap
    at_cap = one(match)
    assert at_cap.is_open is True
    assert at_cap.reason is WindowReason.NOT_STARTED_OPEN
    assert at_cap.stale_fixture is False
    just_before = one(match, NOW - SECOND)
    assert just_before.is_open is True
    just_after = one(match, NOW + SECOND)
    assert just_after.is_open is False
    assert just_after.reason is WindowReason.STALE_FIXTURE
    assert just_after.stale_fixture is True


def test_a_stale_not_started_fixture_is_closed_and_flagged() -> None:
    window = one(make_match(MatchStatus.NOT_STARTED, NOW - 3 * 24 * HOUR))
    assert window.is_open is False
    assert window.reason is WindowReason.STALE_FIXTURE
    assert window.stale_fixture is True
    assert window.past_cap is False
    assert window.unknown_status is False


# ---- live and half_time --------------------------------------------------------------------


@pytest.mark.parametrize("status", [MatchStatus.LIVE, MatchStatus.HALF_TIME])
def test_live_is_open_inside_the_cap(status: MatchStatus) -> None:
    window = one(make_match(status, NOW - 50 * MINUTE))
    assert window.is_open is True
    assert window.reason is WindowReason.LIVE
    assert window.past_cap is False


@pytest.mark.parametrize("status", [MatchStatus.LIVE, MatchStatus.HALF_TIME])
def test_live_is_open_before_the_lead_time_when_the_source_says_live(status: MatchStatus) -> None:
    # Made up: the source says live although kickoff is one day away (a wrong or early status).
    window = one(make_match(status, NOW + 24 * HOUR))
    assert window.is_open is True
    assert window.reason is WindowReason.LIVE
    assert window.past_cap is False


@pytest.mark.parametrize("status", [MatchStatus.LIVE, MatchStatus.HALF_TIME])
def test_live_beyond_the_cap_stays_open_and_is_flagged(status: MatchStatus) -> None:
    window = one(make_match(status, NOW - CAP - SECOND))
    assert window.is_open is True
    assert window.reason is WindowReason.LIVE_PAST_CAP
    assert window.past_cap is True


def test_live_exactly_at_the_cap_is_not_yet_past_it() -> None:
    match = make_match(MatchStatus.LIVE, NOW - CAP)
    assert one(match).reason is WindowReason.LIVE
    assert one(match, NOW + SECOND).reason is WindowReason.LIVE_PAST_CAP
    assert one(match, NOW - SECOND).reason is WindowReason.LIVE


# ---- finished ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("minutes_after_update", "is_open", "reason"),
    [
        (14, True, WindowReason.FINISHED_IN_GRACE),
        (15, True, WindowReason.FINISHED_IN_GRACE),  # exactly the grace time: inclusive
        (16, False, WindowReason.FINISHED_CLOSED),
    ],
)
def test_finished_stays_open_for_the_grace_time_after_updated_at(
    minutes_after_update: int, is_open: bool, reason: WindowReason
) -> None:
    updated_at = NOW - minutes_after_update * MINUTE
    window = one(make_match(MatchStatus.FINISHED, NOW - 2 * HOUR, updated_at=updated_at))
    assert window.is_open is is_open
    assert window.reason is reason
    assert window.closes_at == updated_at + 15 * MINUTE


def test_a_later_correction_moves_updated_at_and_extends_the_grace() -> None:
    kickoff = NOW - 3 * HOUR
    original = make_match(MatchStatus.FINISHED, kickoff, updated_at=NOW - 30 * MINUTE)
    corrected = make_match(MatchStatus.FINISHED, kickoff, updated_at=NOW - MINUTE)
    assert one(original).is_open is False
    assert one(corrected).is_open is True


def test_finished_before_its_own_lead_time_never_gets_an_inverted_window() -> None:
    # Made up and contradictory: finished, with kickoff still a day away.
    window = one(make_match(MatchStatus.FINISHED, NOW + 24 * HOUR, updated_at=NOW - MINUTE))
    assert window.opens_at is not None
    assert window.closes_at is not None
    assert window.opens_at <= window.closes_at
    assert window.is_open is True


# ---- never watched and unknown -------------------------------------------------------------


@pytest.mark.parametrize(
    "status", [MatchStatus.POSTPONED, MatchStatus.CANCELLED, MatchStatus.ABANDONED]
)
@pytest.mark.parametrize("minutes_to_kickoff", [-600, -30, 0, 5, 600])
def test_postponed_cancelled_and_abandoned_are_never_open(
    status: MatchStatus, minutes_to_kickoff: int
) -> None:
    window = one(make_match(status, NOW + minutes_to_kickoff * MINUTE, updated_at=NOW - SECOND))
    assert window.is_open is False
    assert window.reason is WindowReason.NEVER_WATCHED
    assert window.opens_at is None
    assert window.closes_at is None
    assert window.status == status.value


@pytest.mark.parametrize("status", ["suspended", "interrupted", "", "LIVE", "future_status_9"])
def test_an_unknown_status_is_closed_and_flagged_and_never_an_exception(status: str) -> None:
    window = one(make_unknown_status_match(NOW + 5 * MINUTE, status))
    assert window.is_open is False
    assert window.reason is WindowReason.UNKNOWN_STATUS
    assert window.unknown_status is True
    assert window.opens_at is None
    assert window.closes_at is None
    assert window.status == status


def test_the_provisional_enum_has_every_status_the_rules_name() -> None:
    names = {status.value for status in MatchStatus}
    assert names == {
        "not_started",
        "live",
        "half_time",
        "finished",
        "postponed",
        "cancelled",
        "abandoned",
    }


def test_every_enum_value_gets_a_known_reason() -> None:
    for status in MatchStatus:
        window = one(make_match(status, NOW + MINUTE, updated_at=NOW))
        assert window.reason is not WindowReason.UNKNOWN_STATUS


# ---- window content ------------------------------------------------------------------------


def test_a_window_holds_id_league_kickoff_status_times_and_reason() -> None:
    kickoff = NOW + 5 * MINUTE
    window = one(make_match(MatchStatus.NOT_STARTED, kickoff, match_id="made-up-77"))
    assert window == WatchWindow(
        match_id="made-up-77",
        league_id="made-up-league",
        kickoff=kickoff,
        status="not_started",
        opens_at=kickoff - 10 * MINUTE,
        closes_at=kickoff + CAP,
        is_open=True,
        reason=WindowReason.NOT_STARTED_OPEN,
    )


def test_the_settings_change_the_window() -> None:
    settings = SchedulerSettings(window_lead_seconds=0, window_grace_seconds=60)
    kickoff = NOW + MINUTE
    assert one(make_match(MatchStatus.NOT_STARTED, kickoff), settings=settings).is_open is False
    finished = make_match(MatchStatus.FINISHED, NOW - 3 * HOUR, updated_at=NOW - 2 * MINUTE)
    assert one(finished, settings=settings).is_open is False
    assert one(finished).is_open is True


# ---- midnight crossings --------------------------------------------------------------------


def test_the_lead_time_crosses_midnight() -> None:
    kickoff = datetime(2026, 12, 7, 0, 5, tzinfo=UTC)
    match = make_match(MatchStatus.NOT_STARTED, kickoff)
    assert one(match, datetime(2026, 12, 6, 23, 55, tzinfo=UTC)).is_open is True  # exactly lead
    assert one(match, datetime(2026, 12, 6, 23, 54, 59, tzinfo=UTC)).is_open is False
    assert one(match, datetime(2026, 12, 6, 23, 55, tzinfo=UTC)).opens_at == datetime(
        2026, 12, 6, 23, 55, tzinfo=UTC
    )


def test_the_cap_and_the_grace_time_cross_midnight() -> None:
    kickoff = datetime(2026, 12, 6, 22, 0, tzinfo=UTC)
    live = make_match(MatchStatus.LIVE, kickoff)
    assert one(live, datetime(2026, 12, 7, 1, 0, tzinfo=UTC)).reason is WindowReason.LIVE
    past = one(live, datetime(2026, 12, 7, 1, 0, 1, tzinfo=UTC))
    assert past.reason is WindowReason.LIVE_PAST_CAP
    finished = make_match(
        MatchStatus.FINISHED, kickoff, updated_at=datetime(2026, 12, 6, 23, 55, tzinfo=UTC)
    )
    assert one(finished, datetime(2026, 12, 7, 0, 10, tzinfo=UTC)).is_open is True
    assert one(finished, datetime(2026, 12, 7, 0, 10, 1, tzinfo=UTC)).is_open is False


def test_a_new_year_crossing_works_too() -> None:
    kickoff = datetime(2027, 1, 1, 0, 0, tzinfo=UTC)
    match = make_match(MatchStatus.NOT_STARTED, kickoff)
    assert one(match, datetime(2026, 12, 31, 23, 50, tzinfo=UTC)).is_open is True
    assert one(match, datetime(2026, 12, 31, 23, 49, tzinfo=UTC)).is_open is False


# ---- now, purity, input ---------------------------------------------------------------------


def test_a_naive_now_is_a_clear_error() -> None:
    match = make_match(MatchStatus.LIVE, NOW)
    with pytest.raises(ValueError, match="now must be timezone-aware"):
        plan_watch_windows([match], SETTINGS, now=datetime(2026, 12, 6, 12, 0))
    with pytest.raises(ValueError, match="now must be timezone-aware"):
        plan_watch_windows([], SETTINGS, now=datetime(2026, 12, 6, 12, 0))


def test_an_aware_now_in_another_zone_gives_the_same_result() -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    kickoff = NOW + 10 * MINUTE
    match = make_match(MatchStatus.NOT_STARTED, kickoff)
    assert plan_watch_windows([match], SETTINGS, now=NOW.astimezone(ist)) == plan_watch_windows(
        [match], SETTINGS, now=NOW
    )


def test_the_code_never_reads_the_clock() -> None:
    source = inspect.getsource(windows_module)
    for forbidden in ("datetime.now", "utcnow", "time.time", "import time", "date.today", "sleep"):
        assert forbidden not in source


def test_two_different_nows_change_only_is_open_and_reason() -> None:
    kickoff = NOW + 30 * MINUTE
    matches = [
        make_match(MatchStatus.NOT_STARTED, kickoff, match_id="a"),
        make_match(MatchStatus.LIVE, NOW - HOUR, match_id="b"),
        make_match(MatchStatus.FINISHED, NOW - 2 * HOUR, updated_at=NOW, match_id="c"),
        make_match(MatchStatus.POSTPONED, kickoff, match_id="d"),
    ]
    early = plan_watch_windows(matches, SETTINGS, now=NOW)
    late = plan_watch_windows(matches, SETTINGS, now=NOW + 25 * MINUTE)
    assert [w.is_open for w in early] == [False, True, True, False]
    assert [w.is_open for w in late] == [True, True, False, False]
    for before, after in zip(early, late, strict=True):
        assert (before.match_id, before.league_id, before.kickoff, before.status) == (
            after.match_id,
            after.league_id,
            after.kickoff,
            after.status,
        )
        assert (before.opens_at, before.closes_at) == (after.opens_at, after.closes_at)


def test_the_same_input_gives_the_same_output() -> None:
    matches = [make_match(MatchStatus.NOT_STARTED, NOW + 5 * MINUTE)]
    assert plan_watch_windows(matches, SETTINGS, now=NOW) == plan_watch_windows(
        matches, SETTINGS, now=NOW
    )


def test_the_input_is_not_changed() -> None:
    matches = [
        make_match(MatchStatus.NOT_STARTED, NOW + 5 * MINUTE, match_id="a"),
        make_match(MatchStatus.LIVE, NOW - HOUR, match_id="b"),
        make_unknown_status_match(NOW),
    ]
    before = copy.deepcopy(matches)
    first_object = matches[0]
    plan_watch_windows(matches, SETTINGS, now=NOW)
    assert matches == before
    assert matches[0] is first_object
    assert len(matches) == 3


def test_one_window_per_match_in_the_same_order_duplicates_included() -> None:
    matches = [
        make_match(MatchStatus.NOT_STARTED, NOW + 5 * MINUTE, match_id="z"),
        make_match(MatchStatus.POSTPONED, NOW, match_id="a"),
        make_match(MatchStatus.NOT_STARTED, NOW + 5 * MINUTE, match_id="z"),
        make_unknown_status_match(NOW),
    ]
    windows = plan_watch_windows(matches, SETTINGS, now=NOW)
    assert isinstance(windows, list)
    assert [window.match_id for window in windows] == ["z", "a", "z", "made-up-unknown"]


def test_an_empty_list_gives_an_empty_list() -> None:
    assert plan_watch_windows([], SETTINGS, now=NOW) == []


def test_a_list_of_several_thousand_matches_is_fast() -> None:
    statuses = list(MatchStatus)
    matches = [
        make_match(
            statuses[index % len(statuses)],
            NOW + (index % 2000 - 1000) * MINUTE,
            updated_at=NOW - (index % 60) * MINUTE,
            match_id=f"made-up-{index}",
        )
        for index in range(5000)
    ]
    started = time.perf_counter()
    windows = plan_watch_windows(matches, SETTINGS, now=NOW)
    elapsed = time.perf_counter() - started
    assert len(windows) == 5000
    assert elapsed < 2.0  # generous: it takes a few milliseconds on an ordinary computer
