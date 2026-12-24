"""The `lineups_poll` job in the planner and the runner (A14b). All matches are MADE UP."""

import asyncio
from datetime import timedelta

import pytest

from fanfeed.config.lineups_poll import LineupsPollSettings
from fanfeed.config.scheduler import load_scheduler_settings
from fanfeed.db.planning_matches import PlanningMatch
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.scheduler.due_jobs import (
    DuePlan,
    JobKey,
    JobKind,
    LineupPlanning,
    ScheduleState,
    plan_due_jobs,
)
from fanfeed.scheduler.jobs import JobContext
from fanfeed.scheduler.lineup_windows import plan_lineup_windows
from tests.fakes.runner_fakes import (
    START,
    FixedRandom,
    RecordingHandler,
    made_up_match,
    make_runner,
)

SETTINGS = load_scheduler_settings({})
KEY = JobKey.of(JobKind.LINEUPS_POLL, None, Source.FLASHSCORE)


def upcoming(name: str = "m1") -> PlanningMatch:
    return made_up_match(name, status=MatchStatus.NOT_STARTED, kickoff=START + timedelta(hours=1))


def plan(
    matches: list[PlanningMatch],
    state: ScheduleState | None = None,
    *,
    after: float = 0.0,
    draw: float = 0.0,
    enabled: bool = True,
) -> DuePlan:
    now = START + timedelta(seconds=after)
    settings = LineupsPollSettings(lineups_enabled=enabled)
    lineups = LineupPlanning(settings, plan_lineup_windows(matches, settings, now=now))
    return plan_due_jobs(
        now,
        (),
        SETTINGS,
        state or ScheduleState(),
        FixedRandom(draw),
        {JobKind.LINEUPS_POLL},
        lineups=lineups,
    )


def next_due(result: DuePlan) -> float:
    entry = result.state.get(KEY)
    assert entry is not None
    return (entry.next_due_at - START).total_seconds()


def test_one_job_for_the_source_however_many_windows_are_open() -> None:
    result = plan([upcoming(f"m{n}") for n in range(5)])
    assert [job.key for job in result.state.jobs] == [KEY]
    assert [job.key for job in result.due] == [KEY]  # draw 0: due at once


@pytest.mark.parametrize(
    "matches",
    [
        [],
        [made_up_match("m1")],  # live
        [made_up_match("m1", status=MatchStatus.NOT_STARTED, kickoff=START + timedelta(days=1))],
    ],
)
def test_no_job_without_an_open_window(matches: list[PlanningMatch]) -> None:
    assert plan(matches).state.jobs == ()


def test_no_job_when_disabled_and_none_without_the_planning_input() -> None:
    assert plan([upcoming()], enabled=False).state.jobs == ()
    without = plan_due_jobs(START, (), SETTINGS, ScheduleState(), FixedRandom(0.0))
    assert all(job.key.kind != "lineups_poll" for job in without.state.jobs)


@pytest.mark.parametrize(("draw", "step"), [(0.0, 120.0), (0.5, 126.0), (0.999999, 132.0)])
def test_the_step_is_the_search_interval_plus_jitter(draw: float, step: float) -> None:
    first = plan([upcoming()], draw=0.0)
    second = plan([upcoming()], first.state, after=120, draw=draw)
    assert next_due(second) == pytest.approx(120 + step, abs=0.01)


def test_the_job_is_dropped_when_the_last_window_closes_and_a_restart_is_valid() -> None:
    first = plan([upcoming()])
    assert plan([upcoming()], first.state, after=3600 + 901).state.jobs == ()
    restarted = plan([upcoming()], after=600, draw=0.5)
    assert next_due(restarted) == pytest.approx(600 + 66.0)


async def test_the_runner_never_overlaps_two_lineups_runs() -> None:
    gate = asyncio.Event()

    async def wait(_context: JobContext) -> None:
        await gate.wait()

    handler = RecordingHandler(wait)
    setup = make_runner(
        {JobKind.LINEUPS_POLL: handler},
        matches=[upcoming()],
        rng=FixedRandom(0.0),
        lineups_settings=LineupsPollSettings(),
    )
    await setup.runner.start()
    await setup.ticks(30, seconds=10)  # 300 s: due again twice while the first run hangs
    assert len(handler.calls) == 1 and handler.max_running == 1
    stats = setup.runner.snapshot()["jobs"]["lineups_poll"]
    assert stats["skipped_overlap"] >= 1
    gate.set()
    await setup.runner.shutdown()
