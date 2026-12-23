"""A14b step 2: `lineups_poll` in the planner and the runner. All data is MADE UP; offline.

The planner is pure, so the "fake clock" is the `now` argument.
"""

import asyncio
import random
from collections.abc import Sequence
from datetime import timedelta

import pytest

from fanfeed.config.events_poll import EventsPollSettings
from fanfeed.config.lineups_poll import LineupsPollSettings
from fanfeed.config.scheduler import SchedulerSettings
from fanfeed.db.planning_matches import PlanningMatch
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.scheduler.due_jobs import (
    DuePlan,
    EventsPlanning,
    JobKey,
    JobKind,
    JobState,
    LineupsPlanning,
    ScheduleState,
    plan_due_jobs,
)
from fanfeed.scheduler.jobs import JobContext, JobResult
from fanfeed.scheduler.lineup_windows import plan_lineup_windows
from fanfeed.scheduler.windows import plan_watch_windows
from tests.fakes.runner_fakes import (
    START,
    FixedRandom,
    RecordingHandler,
    made_up_match,
    make_runner,
)

SCHEDULER = SchedulerSettings()
LINEUPS = LineupsPollSettings()
KEY = JobKey.of(JobKind.LINEUPS_POLL, None, Source.FLASHSCORE)


def upcoming(match_id: str = "up1", *, ahead: float = 60.0) -> PlanningMatch:
    """Not started, kickoff `ahead` minutes from START (60: inside 90, outside the 10 min lead)."""
    return made_up_match(
        match_id, status=MatchStatus.NOT_STARTED, kickoff=START + timedelta(minutes=ahead)
    )


def unmapped(match_id: str = "nomap") -> PlanningMatch:
    return PlanningMatch(match=upcoming(match_id).match, flashscore_match_id=None)


def plan(
    items: Sequence[PlanningMatch],
    *,
    state: ScheduleState | None = None,
    rng: random.Random | FixedRandom | None = None,
    settings: LineupsPollSettings = LINEUPS,
    now_shift: float = 0.0,
    with_lineups: bool = True,
    with_events: bool = False,
) -> DuePlan:
    now = START + timedelta(seconds=now_shift)
    windows = plan_watch_windows([i.match for i in items], SCHEDULER, now=now)
    lineups = None
    if with_lineups:
        lineups = LineupsPlanning(settings, tuple(plan_lineup_windows(items, settings, now=now)))
    events = None
    if with_events:
        events = EventsPlanning(EventsPollSettings(), frozenset(i.match.id for i in items))
    return plan_due_jobs(
        now,
        windows,
        SCHEDULER,
        state if state is not None else ScheduleState(),
        rng if rng is not None else FixedRandom(0.0),
        events=events,
        lineups=lineups,
    )


def lineup_jobs(result: DuePlan) -> list[JobState]:
    return [job for job in result.state.jobs if job.key.kind == "lineups_poll"]


def test_one_job_per_source_with_no_match_id_while_windows_are_open() -> None:
    result = plan([upcoming("a"), upcoming("b"), unmapped()])
    assert [job.key for job in lineup_jobs(result)] == [KEY]
    assert (KEY.kind, KEY.match_id, KEY.source) == ("lineups_poll", "", "flashscore")


def test_the_job_exists_before_any_watch_window_is_open() -> None:
    result = plan([upcoming(ahead=60.0)])
    assert {job.key.kind for job in result.state.jobs} == {"fixtures_refresh", "lineups_poll"}


@pytest.mark.parametrize(
    "items",
    [
        [],
        [upcoming(ahead=91.0)],
        [upcoming(ahead=-16.0)],
        [made_up_match("live1", status=MatchStatus.LIVE)],
        [unmapped()],
        [unmapped("x"), unmapped("y")],
    ],
    ids=["none", "too early", "past grace", "live", "no source id", "all no source id"],
)
def test_no_job_without_an_open_polled_window(items: list[PlanningMatch]) -> None:
    assert lineup_jobs(plan(items)) == []


def test_no_job_when_lineups_are_switched_off_or_the_input_is_not_given() -> None:
    off = LineupsPollSettings(lineups_enabled=False)
    assert lineup_jobs(plan([upcoming()], settings=off)) == []
    assert lineup_jobs(plan([upcoming()], with_lineups=False)) == []


def test_the_enabled_kinds_parameter_can_leave_the_kind_out() -> None:
    windows = tuple(plan_lineup_windows([upcoming()], LINEUPS, now=START))
    result = plan_due_jobs(
        START,
        [],
        SCHEDULER,
        ScheduleState(),
        FixedRandom(0.0),
        {JobKind.LIVE_POLL},
        lineups=LineupsPlanning(LINEUPS, windows),
    )
    assert result.state.jobs == ()


def test_the_job_stops_when_the_last_match_passes_kickoff_plus_grace() -> None:
    items = [upcoming("a", ahead=1.0), upcoming("b", ahead=2.0)]
    first = plan(items)
    grace = LINEUPS.lineups_grace_seconds
    # "a" is over, "b" is at its inclusive last second
    last = plan(items, state=first.state, now_shift=120.0 + grace)
    assert last.state.get(KEY) is not None
    after = plan(items, state=last.state, now_shift=121.0 + grace)
    assert after.state.get(KEY) is None


@pytest.mark.parametrize("draw", [0.0, 0.5, 0.999])
def test_the_step_is_the_search_interval_plus_at_most_the_jitter(draw: float) -> None:
    due_now = ScheduleState(jobs=(JobState(key=KEY, last_due_at=None, next_due_at=START),))
    result = plan([upcoming()], state=due_now, rng=FixedRandom(draw))
    assert [job.key for job in result.due if job.key == KEY] == [KEY]
    step = (lineup_jobs(result)[0].next_due_at - START).total_seconds()
    assert step == pytest.approx(120.0 * (1 + draw * 0.10))
    assert 120.0 <= step <= 132.0


def test_the_first_phase_is_spread_over_the_longest_step() -> None:
    result = plan([upcoming()], rng=FixedRandom(0.5))
    assert lineup_jobs(result)[0].next_due_at == START + timedelta(seconds=66.0)


def test_changed_interval_and_zero_jitter_are_used() -> None:
    custom = LineupsPollSettings(
        lineups_search_interval_seconds=300.0, lineups_search_jitter_fraction=0.0
    )
    due_now = ScheduleState(jobs=(JobState(key=KEY, last_due_at=None, next_due_at=START),))
    result = plan([upcoming()], state=due_now, settings=custom, rng=FixedRandom(0.9))
    assert lineup_jobs(result)[0].next_due_at == START + timedelta(seconds=300.0)


def test_a_restart_is_valid_and_a_long_gap_fires_once() -> None:
    first = plan([upcoming()], rng=FixedRandom(0.5))
    restarted = plan([upcoming()], state=ScheduleState(), rng=FixedRandom(0.25))
    assert restarted.state.get(KEY) is not None
    late = plan([upcoming()], state=first.state, now_shift=1000.0)
    assert [job.key for job in late.due if job.key == KEY] == [KEY]
    job = late.state.get(KEY)
    assert job is not None
    assert job.next_due_at > START + timedelta(seconds=1000.0)


@pytest.mark.parametrize("value", [0.0, 0.3, 0.9])
def test_the_other_kinds_plan_exactly_as_before_for_the_same_inputs(value: float) -> None:
    items = [
        made_up_match("live1"),
        made_up_match("fin1", status=MatchStatus.FINISHED, kickoff=START - timedelta(minutes=150)),
        upcoming("soon", ahead=5.0),
    ]
    before = plan(items, rng=FixedRandom(value), with_lineups=False, with_events=True)
    after = plan(items, rng=FixedRandom(value), with_events=True)

    def others(result: DuePlan) -> tuple[list[JobState], list[JobKey]]:
        jobs = [job for job in result.state.jobs if job.key.kind != "lineups_poll"]
        return jobs, [due.key for due in result.due if due.key.kind != "lineups_poll"]

    assert lineup_jobs(after)
    assert others(after) == others(before)
    assert {job.key.kind for job in before.state.jobs} == {
        "fixtures_refresh",
        "live_poll",
        "ratings_poll",
        "events_poll",
    }


def test_without_an_open_window_even_the_random_draws_are_unchanged() -> None:
    items = [made_up_match("live1")]
    before = plan(items, rng=random.Random(9), with_lineups=False, with_events=True)
    after = plan(items, rng=random.Random(9), with_events=True)
    assert after == before


async def test_the_overlap_guard_blocks_a_second_run_and_the_snapshot_counts_it() -> None:
    gate = asyncio.Event()

    async def hold(_context: JobContext) -> JobResult | None:
        await gate.wait()
        return None

    handler = RecordingHandler(hold)
    setup = make_runner(
        {JobKind.LINEUPS_POLL: handler},
        matches=[upcoming("m1"), upcoming("m2")],
        rng=FixedRandom(0.0),
        lineups_settings=LINEUPS,
    )
    await setup.runner.start()
    await setup.ticks(200)  # 400 made-up seconds, a run is due about every 120 s
    held = setup.runner.snapshot()["jobs"]["lineups_poll"]
    assert len(handler.calls) == 1
    assert handler.max_running == 1
    assert handler.calls[0].key == KEY
    assert handler.calls[0].match_id is None
    assert held["handler"] is True
    assert held["started"] == 1
    assert held["skipped_overlap"] >= 2
    gate.set()
    await setup.ticks(100)
    await setup.runner.shutdown()
    final = setup.runner.snapshot()["jobs"]["lineups_poll"]
    assert final["started"] >= 2
    assert final["ok"] == final["started"]
    assert handler.max_running == 1


@pytest.mark.parametrize(
    "settings", [LineupsPollSettings(lineups_enabled=False), None], ids=["off", "not given"]
)
async def test_the_runner_never_plans_it_when_off_or_given_no_settings(
    settings: LineupsPollSettings | None,
) -> None:
    handler = RecordingHandler()
    setup = make_runner(
        {JobKind.LINEUPS_POLL: handler},
        matches=[upcoming()],
        rng=FixedRandom(0.0),
        lineups_settings=settings,
    )
    await setup.runner.start()
    await setup.ticks(100)
    await setup.runner.shutdown()
    assert handler.calls == []


async def test_the_runner_stops_the_job_once_the_window_is_over() -> None:
    handler = RecordingHandler()
    setup = make_runner(
        {JobKind.LINEUPS_POLL: handler},
        matches=[upcoming(ahead=-10.0)],  # 5 minutes of grace left
        rng=FixedRandom(0.0),
        lineups_settings=LINEUPS,
    )
    await setup.runner.start()
    await setup.ticks(300)  # 600 made-up seconds
    await setup.runner.shutdown()
    assert handler.calls
    assert max(handler.times()) <= START + timedelta(seconds=300)
