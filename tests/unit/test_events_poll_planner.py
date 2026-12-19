"""A14d step 1: `events_poll` in the planner and the runner. All data is MADE UP; offline.

The planner is pure, so the "fake clock" is the `now` argument. The real sample files are hashed
before and after this module and must not change.
"""

import asyncio
import hashlib
import random
from collections.abc import Iterator, Sequence
from datetime import timedelta
from pathlib import Path

import pytest

from fanfeed.config.events_poll import EventsPollSettings
from fanfeed.config.scheduler import SchedulerSettings
from fanfeed.db.planning_matches import PlanningMatch
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.scheduler.due_jobs import (
    DuePlan,
    EventsPhase,
    EventsPlanning,
    JobKey,
    JobKind,
    JobState,
    ScheduleState,
    events_phase,
    plan_due_jobs,
)
from fanfeed.scheduler.jobs import JobContext, JobResult
from fanfeed.scheduler.windows import WatchWindow, plan_watch_windows
from tests.fakes.runner_fakes import (
    START,
    FixedRandom,
    RecordingHandler,
    made_up_match,
    make_runner,
)

SCHEDULER = SchedulerSettings()
EVENTS = EventsPollSettings()
EVENTS_KEY = JobKey.of(JobKind.EVENTS_POLL, None, Source.FLASHSCORE)
FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


def _sample_hashes() -> dict[str, str]:
    return {
        str(path.relative_to(FIXTURES_DIR)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(FIXTURES_DIR.rglob("*"))
        if path.is_file()
    }


@pytest.fixture(scope="module", autouse=True)
def real_samples_stay_unchanged() -> Iterator[None]:
    before = _sample_hashes()
    assert before  # the real samples are there
    yield
    assert _sample_hashes() == before


def made(
    match_id: str, status: MatchStatus, *, minutes_since_update: float = 0.0, ahead: float = -30.0
) -> PlanningMatch:
    """A made-up match: kickoff `ahead` minutes from START, last content change as given."""
    return made_up_match(
        match_id,
        status=status,
        kickoff=START + timedelta(minutes=ahead),
        updated_at=START - timedelta(minutes=minutes_since_update),
    )


def live(match_id: str = "live1") -> PlanningMatch:
    return made(match_id, MatchStatus.LIVE)


def half_time(match_id: str = "ht1") -> PlanningMatch:
    return made(match_id, MatchStatus.HALF_TIME)


def finished(match_id: str = "fin1", *, minutes_ago: float = 5.0) -> PlanningMatch:
    return made(match_id, MatchStatus.FINISHED, minutes_since_update=minutes_ago, ahead=-150.0)


def not_started(match_id: str = "ns1") -> PlanningMatch:
    return made(match_id, MatchStatus.NOT_STARTED, ahead=5.0)  # inside the 10 minute lead


def windows_of(items: Sequence[PlanningMatch]) -> list[WatchWindow]:
    return plan_watch_windows([item.match for item in items], SCHEDULER, now=START)


def mapped_ids(items: Sequence[PlanningMatch]) -> frozenset[str]:
    return frozenset(i.match.id for i in items if i.flashscore_match_id is not None)


def plan(
    items: Sequence[PlanningMatch],
    *,
    state: ScheduleState | None = None,
    rng: random.Random | FixedRandom | None = None,
    events_settings: EventsPollSettings = EVENTS,
    scheduler: SchedulerSettings = SCHEDULER,
    mapped: frozenset[str] | None = None,
    now_shift: float = 0.0,
    with_events: bool = True,
) -> DuePlan:
    now = START + timedelta(seconds=now_shift)
    windows = plan_watch_windows([i.match for i in items], scheduler, now=now)
    planning = (
        EventsPlanning(events_settings, mapped_ids(items) if mapped is None else mapped)
        if with_events
        else None
    )
    return plan_due_jobs(
        now,
        windows,
        scheduler,
        state if state is not None else ScheduleState(),
        rng if rng is not None else FixedRandom(0.0),
        events=planning,
    )


def events_jobs(result: DuePlan) -> list[JobState]:
    return [job for job in result.state.jobs if job.key.kind == "events_poll"]


def due_times(
    items: Sequence[PlanningMatch], seconds: int, rng: random.Random, *, kind: str
) -> list[float]:
    """Plan every second for `seconds` seconds (matches kept as given); the due moments."""
    state = ScheduleState()
    found: list[float] = []
    for second in range(seconds):
        result = plan(items, state=state, rng=rng, now_shift=float(second))
        state = result.state
        found.extend(
            (job.due_at - START).total_seconds() for job in result.due if job.key.kind == kind
        )
    return found


# ---- which windows give the job --------------------------------------------------------------


def test_one_events_job_per_source_with_no_match_id_while_a_match_is_live() -> None:
    result = plan([live(), live("live2"), not_started()])
    jobs = events_jobs(result)
    assert [job.key for job in jobs] == [EVENTS_KEY]
    assert EVENTS_KEY.match_id == ""
    assert (EVENTS_KEY.kind, EVENTS_KEY.source) == ("events_poll", "flashscore")
    assert JobKey.of(JobKind.EVENTS_POLL, None, Source.FLASHSCORE) == EVENTS_KEY


def test_the_key_is_kind_plus_source_so_two_sources_give_two_keys() -> None:
    other = JobKey.of(JobKind.EVENTS_POLL, None, Source.SCORES365)
    assert other != EVENTS_KEY
    assert len({other, EVENTS_KEY}) == 2
    assert other.match_id == EVENTS_KEY.match_id == ""


def test_a_half_time_match_gives_the_job() -> None:
    assert [job.key for job in events_jobs(plan([half_time()]))] == [EVENTS_KEY]


def test_a_live_match_past_the_cap_still_counts_as_live() -> None:
    old = made("old", MatchStatus.LIVE, ahead=-300.0)  # kicked off 5 hours ago, still live
    assert windows_of([old])[0].past_cap
    assert [job.key for job in events_jobs(plan([old]))] == [EVENTS_KEY]


def test_a_finished_match_inside_the_grace_time_gives_the_job() -> None:
    assert [job.key for job in events_jobs(plan([finished()]))] == [EVENTS_KEY]


def test_no_job_once_the_grace_time_has_passed() -> None:
    late = finished(minutes_ago=20.0)  # grace is 15 minutes
    assert not windows_of([late])[0].is_open
    result = plan([late])
    assert events_jobs(result) == []
    assert result.state.get(EVENTS_KEY) is None


def test_no_job_for_not_started_matches_only() -> None:
    result = plan([not_started(), not_started("ns2")])
    assert all(window.is_open for window in windows_of([not_started()]))
    assert events_jobs(result) == []
    # The live poll is still planned for them (A09 and A12 unchanged).
    assert result.state.get(JobKey.of(JobKind.LIVE_POLL, None, Source.FLASHSCORE)) is not None


def test_no_job_when_events_are_switched_off() -> None:
    off = EventsPollSettings(events_enabled=False)
    assert events_jobs(plan([live(), finished("f")], events_settings=off)) == []


def test_no_job_when_no_open_match_has_a_flashscore_mapping() -> None:
    unmapped = PlanningMatch(match=live().match, flashscore_match_id=None)
    assert events_jobs(plan([unmapped])) == []
    # a mapped match that is NOT open does not help either
    closed = finished("closed", minutes_ago=40.0)
    assert events_jobs(plan([unmapped, closed])) == []


def test_without_the_events_input_the_kind_is_never_planned() -> None:
    assert events_jobs(plan([live()], with_events=False)) == []


def test_the_enabled_kinds_parameter_can_leave_the_kind_out() -> None:
    now = START
    result = plan_due_jobs(
        now,
        windows_of([live()]),
        SCHEDULER,
        ScheduleState(),
        FixedRandom(0.0),
        {JobKind.LIVE_POLL},
        EventsPlanning(EVENTS, frozenset({"live1"})),
    )
    assert {job.key.kind for job in result.state.jobs} == {"live_poll"}


def test_phase_only_counts_open_mapped_windows() -> None:
    items = [live("unmapped"), finished("fin")]
    windows = windows_of(items)
    assert events_phase(windows, {"fin"}) is EventsPhase.FINISHED
    assert events_phase(windows, {"unmapped", "fin"}) is EventsPhase.LIVE
    assert events_phase(windows, set()) is None
    assert events_phase([], {"x"}) is None


# ---- timing ----------------------------------------------------------------------------------


def test_the_first_due_moment_is_a_random_phase_over_the_live_step() -> None:
    soon = plan([live()], rng=FixedRandom(0.5))
    assert events_jobs(soon)[0].next_due_at == START + timedelta(seconds=10.0)  # 0.5 * (15 + 5)
    assert [job for job in soon.due if job.key == EVENTS_KEY] == []
    at_once = plan([live()], rng=FixedRandom(0.0))
    assert [job.key for job in at_once.due if job.key == EVENTS_KEY] == [EVENTS_KEY]


def test_live_steps_keep_the_live_interval_and_jitter_bounds_like_the_live_poll() -> None:
    items = [live()]
    events_times = due_times(items, 400, random.Random(11), kind="events_poll")
    live_times = due_times(items, 400, random.Random(11), kind="live_poll")
    for times in (events_times, live_times):
        assert len(times) >= 18
        gaps = [later - earlier for earlier, later in zip(times, times[1:], strict=False)]
        assert all(15.0 - 1e-6 <= gap <= 20.0 + 1e-6 for gap in gaps)
    assert 400 / 20 - 2 <= len(events_times) <= 400 / 15 + 1


def test_the_live_step_follows_a_changed_a09_setting() -> None:
    slow = SchedulerSettings(live_poll_base_seconds=40.0, live_poll_jitter_seconds=10.0)
    times = due_times_with(slow, [live()], 600, random.Random(5))
    gaps = [later - earlier for earlier, later in zip(times, times[1:], strict=False)]
    assert gaps
    assert all(40.0 - 1e-6 <= gap <= 50.0 + 1e-6 for gap in gaps)


def due_times_with(
    scheduler: SchedulerSettings, items: Sequence[PlanningMatch], seconds: int, rng: random.Random
) -> list[float]:
    state = ScheduleState()
    found: list[float] = []
    for second in range(seconds):
        result = plan(items, state=state, rng=rng, scheduler=scheduler, now_shift=float(second))
        state = result.state
        found.extend(
            (job.due_at - START).total_seconds()
            for job in result.due
            if job.key.kind == "events_poll"
        )
    return found


def test_only_finished_matches_use_the_slower_interval_exactly() -> None:
    times = due_times([finished(minutes_ago=0.0)], 800, random.Random(2), kind="events_poll")
    # grace is 900 s from START: the window closes at 900, so 800 s is inside it
    gaps = [later - earlier for earlier, later in zip(times, times[1:], strict=False)]
    assert len(times) >= 12
    assert all(abs(gap - 60.0) < 1e-6 for gap in gaps)


def test_the_finished_interval_is_the_setting() -> None:
    custom = EventsPollSettings(events_finished_interval_seconds=120.0)
    state = ScheduleState()
    found: list[float] = []
    rng = random.Random(4)
    for second in range(800):
        result = plan(
            [finished(minutes_ago=0.0)],
            state=state,
            rng=rng,
            events_settings=custom,
            now_shift=float(second),
        )
        state = result.state
        found.extend((j.due_at - START).total_seconds() for j in result.due if j.key == EVENTS_KEY)
    gaps = [later - earlier for earlier, later in zip(found, found[1:], strict=False)]
    assert gaps
    assert all(abs(gap - 120.0) < 1e-6 for gap in gaps)


def test_a_match_going_live_does_not_wait_for_the_slow_finished_step() -> None:
    slow = ScheduleState(
        jobs=(
            JobState(
                key=EVENTS_KEY,
                last_due_at=START - timedelta(seconds=5),
                next_due_at=START + timedelta(seconds=55),
            ),
        )
    )
    now_live = plan([live(), finished()], state=slow)
    assert events_jobs(now_live)[0].next_due_at == START + timedelta(seconds=20)  # 15 + 5
    still_finished = plan([finished()], state=slow)
    assert events_jobs(still_finished)[0].next_due_at == START + timedelta(seconds=55)


def test_a_key_already_close_is_not_moved_when_the_phase_turns_live() -> None:
    near = ScheduleState(
        jobs=(
            JobState(
                key=EVENTS_KEY,
                last_due_at=START - timedelta(seconds=40),
                next_due_at=START + timedelta(seconds=9),
            ),
        )
    )
    assert events_jobs(plan([live()], state=near))[0].next_due_at == START + timedelta(seconds=9)


def test_a_live_run_followed_by_a_finished_phase_steps_by_the_finished_interval() -> None:
    due_now = ScheduleState(
        jobs=(JobState(key=EVENTS_KEY, last_due_at=None, next_due_at=START),),
    )
    result = plan([finished()], state=due_now)
    assert [job.key for job in result.due if job.key == EVENTS_KEY] == [EVENTS_KEY]
    assert events_jobs(result)[0].next_due_at == START + timedelta(seconds=60)


def test_the_key_is_dropped_when_the_work_is_gone_and_a_restart_is_valid() -> None:
    running = plan([live()], rng=FixedRandom(0.0))
    assert running.state.get(EVENTS_KEY) is not None
    gone = plan([not_started()], state=running.state)
    assert gone.state.get(EVENTS_KEY) is None
    restarted = plan([live()], state=ScheduleState(), rng=FixedRandom(0.7))
    assert restarted.state.get(EVENTS_KEY) is not None  # a fresh phase, nothing lost
    assert restarted.state.get(EVENTS_KEY) != running.state.get(EVENTS_KEY)


def test_planning_changes_neither_the_input_state_nor_the_windows() -> None:
    items = [live(), finished()]
    windows = windows_of(items)
    snapshot = list(windows)
    state = ScheduleState()
    plan_due_jobs(
        START,
        windows,
        SCHEDULER,
        state,
        FixedRandom(0.0),
        events=EventsPlanning(EVENTS, frozenset({"live1", "fin1"})),
    )
    assert state == ScheduleState()
    assert windows == snapshot


# ---- the other kinds are unchanged -----------------------------------------------------------


@pytest.mark.parametrize("value", [0.0, 0.3, 0.9])
def test_the_other_kinds_plan_exactly_as_before_for_the_same_inputs(value: float) -> None:
    items = [live(), finished(), not_started(), live("live2")]
    before = plan(items, rng=FixedRandom(value), with_events=False)
    after = plan(items, rng=FixedRandom(value))

    def others(result: DuePlan) -> tuple[list[JobState], list[JobKey]]:
        jobs = [job for job in result.state.jobs if job.key.kind != "events_poll"]
        return jobs, [due.key for due in result.due if due.key.kind != "events_poll"]

    assert others(after) == others(before)
    assert {job.key.kind for job in before.state.jobs} == {
        "fixtures_refresh",
        "live_poll",
        "ratings_poll",
    }


def test_the_default_call_of_a09_has_no_events_job_and_the_same_draws() -> None:
    items = [live(), finished()]
    windows = windows_of(items)
    plain = plan_due_jobs(START, windows, SCHEDULER, ScheduleState(), random.Random(9))
    with_none = plan_due_jobs(
        START, windows, SCHEDULER, ScheduleState(), random.Random(9), events=None
    )
    assert plain == with_none
    assert all(job.key.kind != "events_poll" for job in plain.state.jobs)


# ---- the runner ------------------------------------------------------------------------------


async def test_the_overlap_guard_blocks_a_second_run_of_the_same_events_key() -> None:
    gate = asyncio.Event()

    async def hold(_context: JobContext) -> JobResult | None:
        await gate.wait()
        return None

    handler = RecordingHandler(hold)
    setup = make_runner(
        {JobKind.EVENTS_POLL: handler},
        matches=[live("m1"), live("m2")],
        rng=FixedRandom(0.0),
        events_settings=EVENTS,
    )
    await setup.runner.start()
    await setup.ticks(60)  # 120 made-up seconds, a poll is due about every 15 s
    held = setup.runner.snapshot()["jobs"]["events_poll"]
    assert len(handler.calls) == 1  # ONE run for both matches, never a second at the same time
    assert handler.max_running == 1
    assert handler.calls[0].match_id is None
    assert handler.calls[0].key == EVENTS_KEY
    assert held["handler"] is True
    assert held["started"] == 1
    assert held["skipped_overlap"] >= 5
    assert setup.runner.snapshot()["jobs_waiting"] == 0
    gate.set()
    await setup.ticks(20)
    await setup.runner.shutdown()
    assert handler.max_running == 1
    final = setup.runner.snapshot()["jobs"]["events_poll"]
    assert final["started"] >= 2
    assert final["ok"] == final["started"]


async def test_the_runner_polls_events_only_for_mapped_open_live_or_finished_matches() -> None:
    unmapped = PlanningMatch(match=live("m1").match, flashscore_match_id=None)
    handler = RecordingHandler()
    setup = make_runner(
        {JobKind.EVENTS_POLL: handler},
        matches=[unmapped, not_started("m2")],
        rng=FixedRandom(0.0),
        events_settings=EVENTS,
    )
    await setup.runner.start()
    await setup.ticks(40)
    await setup.runner.shutdown()
    assert handler.calls == []  # no mapped live match: nothing to poll
    assert setup.runner.snapshot()["jobs"]["events_poll"]["started"] == 0


async def test_the_runner_never_plans_events_when_switched_off_or_given_no_settings() -> None:
    for settings in (EventsPollSettings(events_enabled=False), None):
        handler = RecordingHandler()
        setup = make_runner(
            {JobKind.EVENTS_POLL: handler},
            matches=[live("m1")],
            rng=FixedRandom(0.0),
            events_settings=settings,
        )
        await setup.runner.start()
        await setup.ticks(40)
        await setup.runner.shutdown()
        assert handler.calls == []


async def test_a_finished_match_is_polled_at_the_slower_interval_by_the_runner() -> None:
    handler = RecordingHandler()
    setup = make_runner(
        {JobKind.EVENTS_POLL: handler},
        matches=[finished("m1", minutes_ago=0.0)],
        rng=FixedRandom(0.0),
        events_settings=EVENTS,
    )
    await setup.runner.start()
    await setup.ticks(150)  # 300 made-up seconds, still inside the 900 s grace
    await setup.runner.shutdown()
    gaps = [
        (later - earlier).total_seconds()
        for earlier, later in zip(handler.times(), handler.times()[1:], strict=False)
    ]
    assert len(handler.calls) >= 4
    assert all(58.0 <= gap <= 64.0 for gap in gaps)  # 60 s, seen through 2 s ticks
