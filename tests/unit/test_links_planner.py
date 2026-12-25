"""`links_refresh` planning, the retry hint and the runner guard (A18b step 1). Made-up data."""

import asyncio
import hashlib
import random
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from fanfeed.config.links import LinksSettings, load_links_settings
from fanfeed.config.scheduler import load_scheduler_settings
from fanfeed.scheduler.due_jobs import (
    DuePlan,
    JobKey,
    JobKind,
    ScheduleState,
    plan_due_jobs,
)
from fanfeed.scheduler.jobs import JobContext, JobOutcome, JobResult
from fanfeed.scheduler.windows import plan_watch_windows
from tests.fakes.runner_fakes import (
    START,
    FixedRandom,
    RecordingHandler,
    Setup,
    made_up_match,
    make_runner,
)

SCHEDULER = load_scheduler_settings({})
LINKS = load_links_settings({})
KEY = JobKey(kind="links_refresh", match_id="", source="scores365")
FIXTURES = Path(__file__).parents[1] / "fixtures"


def hashes() -> dict[str, str]:
    return {
        str(path): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(FIXTURES.rglob("*"))
        if path.is_file()
    }


@pytest.fixture(scope="module", autouse=True)
def samples_stay_unchanged():  # type: ignore[no-untyped-def]
    before = hashes()
    yield
    assert hashes() == before


def plan(
    now: datetime,
    state: ScheduleState,
    links: LinksSettings | None = LINKS,
    u: float = 0.0,
) -> DuePlan:
    return plan_due_jobs(
        now, (), SCHEDULER, state, FixedRandom(u), {JobKind.LINKS_REFRESH}, links=links
    )


def test_due_after_the_start_delay_and_not_before() -> None:
    first = plan(START, ScheduleState())
    assert first.due == ()
    assert [job.key for job in first.state.jobs] == [KEY]
    assert plan(START + timedelta(seconds=59), first.state).due == ()
    at_delay = plan(START + timedelta(seconds=60), first.state)
    assert [job.key for job in at_delay.due] == [KEY]


@pytest.mark.parametrize(("u", "step"), [(0.0, 21600.0), (0.5, 22680.0), (0.999999, 23760.0)])
def test_next_run_is_the_interval_plus_jitter(u: float, step: float) -> None:
    due = START + timedelta(seconds=60)
    fired = plan(due, plan(START, ScheduleState()).state, u=u)
    entry = fired.state.get(KEY)
    assert entry is not None
    assert (entry.next_due_at - due).total_seconds() == pytest.approx(step, abs=0.1)


@pytest.mark.parametrize("links", [None, load_links_settings({"FANFEED_LINKS_ENABLED": "false"})])
def test_not_planned_without_settings_or_when_switched_off(links: LinksSettings | None) -> None:
    assert plan(START, ScheduleState(), links).state.jobs == ()


def test_a_restart_waits_for_the_delay_again() -> None:
    later = START + timedelta(days=1)
    again = plan(later, ScheduleState())
    assert again.due == ()
    entry = again.state.get(KEY)
    assert entry is not None
    assert entry.next_due_at == later + timedelta(seconds=60)


def test_other_kinds_plan_as_before() -> None:
    matches = [made_up_match("m1").match]
    windows = plan_watch_windows(matches, SCHEDULER, now=START)
    without = plan_due_jobs(START, windows, SCHEDULER, ScheduleState(), random.Random(3))
    with_links = plan_due_jobs(
        START, windows, SCHEDULER, ScheduleState(), random.Random(3), links=LINKS
    )
    assert with_links.due == without.due
    assert tuple(j for j in with_links.state.jobs if j.key != KEY) == without.state.jobs


def runner_with(handler: RecordingHandler) -> Setup:
    return make_runner({JobKind.LINKS_REFRESH: handler}, links_settings=LINKS, rng=FixedRandom(0.0))


async def run_at(setup: Setup, seconds: float) -> None:
    setup.clock.advance((START + timedelta(seconds=seconds) - setup.clock.now()).total_seconds())
    await setup.runner.tick()
    await setup.clock.sleep(0)


def hinting(retry: float | None) -> RecordingHandler:
    async def behavior(context: JobContext) -> JobResult:
        return JobResult(JobOutcome.FAILED, retry_after_seconds=retry)

    return RecordingHandler(behavior)


@pytest.mark.parametrize(
    ("retry", "gap"),
    [(None, 21600), (1800.0, 1800), (600.0, 600), (999999.0, 21600)],
)
async def test_the_retry_hint_moves_only_the_next_run_forward(
    retry: float | None, gap: int
) -> None:
    handler = hinting(retry)
    setup = runner_with(handler)
    await setup.runner.start()
    await run_at(setup, 0)
    await run_at(setup, 60)
    await run_at(setup, 60 + gap - 1)
    assert len(handler.calls) == 1
    await run_at(setup, 60 + gap)
    assert len(handler.calls) == 2
    await setup.runner.shutdown()


def test_a_retry_hint_below_the_floor_is_refused() -> None:
    with pytest.raises(ValueError, match="retry hint"):
        JobResult(JobOutcome.FAILED, retry_after_seconds=2.0)


async def test_a_run_that_raises_follows_the_normal_interval() -> None:
    async def boom(context: JobContext) -> JobResult:
        raise RuntimeError("made up")

    handler = RecordingHandler(boom)
    setup = runner_with(handler)
    await setup.runner.start()
    await run_at(setup, 0)
    await run_at(setup, 60)
    await run_at(setup, 60 + 1800)
    assert len(handler.calls) == 1
    await run_at(setup, 60 + 21600)
    assert len(handler.calls) == 2
    await setup.runner.shutdown()


async def test_a_new_runner_forgets_the_hint() -> None:
    first = runner_with(hinting(1800.0))
    await first.runner.start()
    await run_at(first, 0)
    await run_at(first, 60)
    await first.runner.shutdown()
    handler = RecordingHandler()
    second = runner_with(handler)
    await second.runner.start()
    await run_at(second, 100)
    await run_at(second, 159)
    assert handler.calls == []
    await run_at(second, 160)
    assert len(handler.calls) == 1
    await second.runner.shutdown()


async def test_a_running_links_job_is_not_started_again_and_is_counted() -> None:
    gate = asyncio.Event()

    async def wait(context: JobContext) -> None:
        await gate.wait()

    handler = RecordingHandler(wait)
    setup = make_runner(
        {JobKind.LINKS_REFRESH: handler},
        links_settings=load_links_settings({}),
        rng=FixedRandom(0.0),
    )
    await setup.runner.start()
    await run_at(setup, 0)
    await run_at(setup, 60)
    await run_at(setup, 60 + 21600)
    stats = setup.runner.snapshot()["jobs"]["links_refresh"]
    assert (stats["started"], stats["skipped_overlap"], len(handler.calls)) == (1, 1, 1)
    gate.set()
    await setup.runner.shutdown()
