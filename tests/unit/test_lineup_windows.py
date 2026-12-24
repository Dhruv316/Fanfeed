"""The pure lineup windows (A14b). All matches are MADE UP."""

import time
from datetime import UTC, datetime, timedelta

import pytest

from fanfeed.config.lineups_poll import LineupsPollSettings, load_lineups_poll_settings
from fanfeed.config.settings import SettingsError
from fanfeed.db.planning_matches import PlanningMatch
from fanfeed.domain.enums import MatchStatus
from fanfeed.scheduler.lineup_windows import LineupWindowReason, plan_lineup_windows
from tests.fakes.runner_fakes import made_up_match

SETTINGS = LineupsPollSettings()
KICKOFF = datetime(2026, 12, 20, 16, 30, tzinfo=UTC)  # MADE UP


def match(
    status: MatchStatus = MatchStatus.NOT_STARTED, kickoff: datetime = KICKOFF, name: str = "m"
) -> PlanningMatch:
    return made_up_match(name, status=status, kickoff=kickoff)


def reason(planning: PlanningMatch, now: datetime) -> LineupWindowReason:
    return plan_lineup_windows([planning], SETTINGS, now=now)[0].reason


@pytest.mark.parametrize(
    ("minutes_before", "expected"),
    [
        (91, LineupWindowReason.WAITING),
        (90, LineupWindowReason.OPEN),
        (89, LineupWindowReason.OPEN),
        (0, LineupWindowReason.OPEN),
        (-15, LineupWindowReason.OPEN),
        (-15.01, LineupWindowReason.PASSED),
    ],
)
def test_the_window_boundaries(minutes_before: float, expected: LineupWindowReason) -> None:
    assert reason(match(), KICKOFF - timedelta(minutes=minutes_before)) is expected


@pytest.mark.parametrize(
    "status",
    [
        MatchStatus.LIVE,
        MatchStatus.HALF_TIME,
        MatchStatus.FINISHED,
        MatchStatus.POSTPONED,
        MatchStatus.CANCELLED,
        MatchStatus.ABANDONED,
    ],
)
def test_only_a_not_started_match_has_a_window(status: MatchStatus) -> None:
    window = plan_lineup_windows([match(status)], SETTINGS, now=KICKOFF)[0]
    assert window.reason is LineupWindowReason.NOT_WATCHED
    assert not window.is_open and not window.flagged


def test_an_unknown_status_is_closed_and_flagged_not_an_error() -> None:
    planning = match()
    strange = planning.match.model_copy(update={"status": "made_up_status"})
    window = plan_lineup_windows(
        [PlanningMatch(strange, planning.flashscore_match_id)], SETTINGS, now=KICKOFF
    )[0]
    assert window.reason is LineupWindowReason.UNKNOWN_STATUS
    assert window.flagged and not window.is_open


def test_a_match_without_a_source_id_is_flagged_only_inside_the_window() -> None:
    bare = PlanningMatch(match().match, None)
    inside = plan_lineup_windows([bare], SETTINGS, now=KICKOFF)[0]
    assert inside.reason is LineupWindowReason.NO_SOURCE_ID and inside.flagged
    assert not inside.is_open
    early = KICKOFF - timedelta(hours=5)
    assert reason(bare, early) is LineupWindowReason.WAITING


def test_the_window_crosses_midnight() -> None:
    kickoff = datetime(2026, 12, 31, 0, 30, tzinfo=UTC)
    late = match(kickoff=kickoff)
    assert reason(late, datetime(2026, 12, 30, 23, 0, tzinfo=UTC)) is LineupWindowReason.OPEN
    assert reason(late, datetime(2026, 12, 30, 22, 59, tzinfo=UTC)) is LineupWindowReason.WAITING


def test_a_naive_now_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        plan_lineup_windows([], SETTINGS, now=datetime(2026, 12, 20, 16, 0))  # noqa: DTZ001


def test_thousands_of_matches_are_fast() -> None:
    matches = [match(name=f"m{n}") for n in range(5000)]
    started = time.perf_counter()
    windows = plan_lineup_windows(matches, SETTINGS, now=KICKOFF)
    assert time.perf_counter() - started < 1.0
    assert len(windows) == 5000 and all(window.is_open for window in windows)


def test_the_proposed_defaults() -> None:
    assert SETTINGS.model_dump() == {
        "lineups_enabled": True,
        "lineups_window_before_kickoff_seconds": 5400.0,
        "lineups_search_interval_seconds": 120.0,
        "lineups_search_jitter_fraction": 0.1,
        "lineups_watch_interval_seconds": 600.0,
        "lineups_grace_after_kickoff_seconds": 900.0,
        "lineups_max_matches_per_run": 12,
        "lineups_run_budget_seconds": 50.0,
    }


def test_settings_are_read_from_the_environment() -> None:
    settings = load_lineups_poll_settings(
        {
            "FANFEED_LINEUPS_ENABLED": " false ",
            "FANFEED_LINEUPS_SEARCH_INTERVAL_SECONDS": "180",
        }
    )
    assert settings.lineups_enabled is False
    assert settings.lineups_search_interval_seconds == 180


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("FANFEED_LINEUPS_ENABLED", "maybe"),
        ("FANFEED_LINEUPS_WINDOW_BEFORE_KICKOFF_SECONDS", "10"),
        ("FANFEED_LINEUPS_SEARCH_INTERVAL_SECONDS", "nan"),
        ("FANFEED_LINEUPS_SEARCH_JITTER_FRACTION", "0.9"),
        ("FANFEED_LINEUPS_GRACE_AFTER_KICKOFF_SECONDS", "-1"),
        ("FANFEED_LINEUPS_MAX_MATCHES_PER_RUN", "0"),
        ("FANFEED_LINEUPS_RUN_BUDGET_SECONDS", "60"),
        ("FANFEED_LINEUPS_WATCH_INTERVAL_SECONDS", "60"),
    ],
)
def test_a_wrong_setting_names_its_variable(name: str, value: str) -> None:
    with pytest.raises(SettingsError, match=name):
        load_lineups_poll_settings({name: value})
