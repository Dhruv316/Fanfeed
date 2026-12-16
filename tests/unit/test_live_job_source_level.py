"""The live poll as ONE job per source (A12 step 1). Offline; every value is MADE UP.

The Flashscore day feed holds every match, so one request serves all of them. The planner plans
`live_poll` with the key (kind, no match, source) while at least one window is open. `ratings_poll`
stays one job per match. The runner's overlap guard and `snapshot()` work for such a key.
"""

import asyncio
import random
from datetime import UTC, datetime, timedelta

from fanfeed.config.scheduler import SchedulerSettings
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.scheduler.due_jobs import (
    JobKey,
    JobKind,
    ScheduleState,
    plan_due_jobs,
)
from fanfeed.scheduler.jobs import JobContext, JobResult
from fanfeed.scheduler.runner import key_text
from fanfeed.scheduler.windows import WatchWindow, WindowReason
from tests.fakes.runner_fakes import (
    START,
    FixedRandom,
    RecordingHandler,
    made_up_match,
    make_runner,
)

SETTINGS = SchedulerSettings()
T0 = datetime(2026, 12, 6, 12, 0, 0, tzinfo=UTC)  # made up
LIVE_KEY = JobKey.of(JobKind.LIVE_POLL, None, Source.FLASHSCORE)


def window(match_id: str, *, is_open: bool = True) -> WatchWindow:
    return WatchWindow(
        match_id=match_id,
        league_id="league-made-up",
        kickoff=T0,
        status="live" if is_open else "finished",
        opens_at=T0,
        closes_at=T0 + timedelta(hours=3),
        is_open=is_open,
        reason=WindowReason.LIVE if is_open else WindowReason.FINISHED_CLOSED,
    )


def kinds(state: ScheduleState, kind: JobKind) -> list[JobKey]:
    return [job.key for job in state.jobs if job.key.kind == kind.value]


# ---- the planner ------------------------------------------------------------------------------


def test_the_live_key_has_no_match_id_and_the_source_is_flashscore() -> None:
    assert JobKey(kind="live_poll", match_id="", source="flashscore") == LIVE_KEY
    assert key_text(LIVE_KEY) == "live_poll|-|flashscore"


def test_many_open_windows_give_exactly_one_live_job() -> None:
    windows = [window(f"m{i}") for i in range(25)]
    plan = plan_due_jobs(T0, windows, SETTINGS, ScheduleState(), random.Random(1))
    assert kinds(plan.state, JobKind.LIVE_POLL) == [LIVE_KEY]
    assert len(kinds(plan.state, JobKind.RATINGS_POLL)) == 25  # ratings stay per match


def test_no_open_window_means_no_live_job() -> None:
    windows = [window(f"m{i}", is_open=False) for i in range(5)]
    plan = plan_due_jobs(T0, windows, SETTINGS, ScheduleState(), random.Random(1))
    assert kinds(plan.state, JobKind.LIVE_POLL) == []
    assert kinds(plan.state, JobKind.RATINGS_POLL) == []
    plan = plan_due_jobs(T0, [], SETTINGS, ScheduleState(), random.Random(1))
    assert kinds(plan.state, JobKind.LIVE_POLL) == []


def test_the_live_job_is_dropped_with_the_last_window_and_gets_a_new_phase_on_reopening() -> None:
    rng = random.Random(3)
    opened = plan_due_jobs(T0, [window("a"), window("b")], SETTINGS, ScheduleState(), rng)
    one_left = plan_due_jobs(
        T0 + timedelta(seconds=1),
        [window("a"), window("b", is_open=False)],
        SETTINGS,
        opened.state,
        rng,
    )
    # One window is enough to keep the job, and its schedule is kept (not reset).
    assert opened.state.get(LIVE_KEY) == one_left.state.get(LIVE_KEY)
    none_left = plan_due_jobs(
        T0 + timedelta(seconds=2), [window("a", is_open=False)], SETTINGS, one_left.state, rng
    )
    assert kinds(none_left.state, JobKind.LIVE_POLL) == []
    reopened = plan_due_jobs(
        T0 + timedelta(seconds=3), [window("c")], SETTINGS, none_left.state, rng
    )
    entry = reopened.state.get(LIVE_KEY)
    assert entry is not None
    assert entry.last_due_at is None  # a fresh key: new phase, no history
    assert T0 + timedelta(seconds=3) <= entry.next_due_at < T0 + timedelta(seconds=23)


def test_a_new_live_key_gets_a_phase_inside_one_interval() -> None:
    class Scripted:
        def random(self) -> float:
            return 0.5

    plan = plan_due_jobs(T0, [window("a")], SETTINGS, ScheduleState(), Scripted())
    entry = plan.state.get(LIVE_KEY)
    assert entry is not None
    assert entry.next_due_at == T0 + timedelta(seconds=10)  # 0.5 * (15 + 5), as before


def test_jitter_bounds_are_unchanged_and_the_job_does_not_fire_once_per_match() -> None:
    rng = random.Random(5)
    windows = [window(f"m{i}") for i in range(30)]
    state = ScheduleState()
    fires: list[datetime] = []
    for second in range(0, 3600):
        plan = plan_due_jobs(T0 + timedelta(seconds=second), windows, SETTINGS, state, rng)
        state = plan.state
        fires.extend(due.due_at for due in plan.due if due.key == LIVE_KEY)
    gaps = [(b - a).total_seconds() for a, b in zip(fires, fires[1:], strict=False)]
    assert min(gaps) >= 15
    assert max(gaps) <= 20
    # About 3600 / 17.5 = 206 polls in an hour for 30 matches, not 30 times that.
    assert 170 <= len(fires) <= 240


def test_ratings_poll_is_still_one_job_per_match_with_the_same_interval() -> None:
    rng = random.Random(8)
    state = ScheduleState()
    fires: dict[JobKey, list[datetime]] = {}
    for second in range(0, 3600):
        plan = plan_due_jobs(
            T0 + timedelta(seconds=second), [window("a"), window("b")], SETTINGS, state, rng
        )
        state = plan.state
        for due in plan.due:
            if due.key.kind == JobKind.RATINGS_POLL.value:
                fires.setdefault(due.key, []).append(due.due_at)
    assert sorted(key.match_id for key in fires) == ["a", "b"]
    for moments in fires.values():
        gaps = [(b - a).total_seconds() for a, b in zip(moments, moments[1:], strict=False)]
        assert min(gaps) >= 270
        assert max(gaps) <= 330


def test_a_restart_with_the_state_discarded_is_valid_for_the_source_level_job() -> None:
    rng = random.Random(9)
    state = ScheduleState()
    for second in range(0, 300):
        state = plan_due_jobs(
            T0 + timedelta(seconds=second), [window("a")], SETTINGS, state, rng
        ).state
    now = T0 + timedelta(seconds=300)
    restarted = plan_due_jobs(now, [window("a"), window("b")], SETTINGS, ScheduleState(), rng)
    assert kinds(restarted.state, JobKind.LIVE_POLL) == [LIVE_KEY]  # still one key
    entry = restarted.state.get(LIVE_KEY)
    assert entry is not None
    assert now <= entry.next_due_at < now + timedelta(seconds=20)  # a phase, no burst
    assert [due.key.kind for due in restarted.due].count("live_poll") <= 1


def test_the_plan_is_deterministic_for_the_source_level_key() -> None:
    windows = [window(f"m{i}") for i in range(10)]
    first = plan_due_jobs(T0, windows, SETTINGS, ScheduleState(), random.Random(4))
    second = plan_due_jobs(T0, windows, SETTINGS, ScheduleState(), random.Random(4))
    assert first == second


# ---- the runner -------------------------------------------------------------------------------


async def test_the_overlap_guard_blocks_a_second_run_of_the_source_level_key() -> None:
    gate = asyncio.Event()

    async def hold(_context: JobContext) -> JobResult | None:
        await gate.wait()
        return None

    handler = RecordingHandler(hold)
    matches = [made_up_match(f"m{i}") for i in range(4)]  # four live matches, ONE key
    setup = make_runner({JobKind.LIVE_POLL: handler}, matches=matches, rng=FixedRandom(0.0))
    await setup.runner.start()
    await setup.ticks(60)  # 120 made-up seconds while the first run is still going
    data = setup.runner.snapshot()
    assert len(handler.calls) == 1
    assert handler.max_running == 1
    assert handler.calls[0].match_id is None
    assert data["jobs"]["live_poll"]["started"] == 1
    assert data["jobs"]["live_poll"]["skipped_overlap"] >= 5  # counted, never queued
    assert data["jobs_running"] == 1
    assert data["jobs_waiting"] == 0
    assert data["windows_open"] == 4
    gate.set()
    await setup.ticks(10)
    await setup.runner.shutdown()
    assert setup.runner.snapshot()["jobs"]["live_poll"]["ok"] >= 1


async def test_the_runner_starts_one_live_job_per_interval_not_one_per_match() -> None:
    handler = RecordingHandler()
    matches = [made_up_match(f"m{i}") for i in range(6)]
    setup = make_runner({JobKind.LIVE_POLL: handler}, matches=matches, rng=FixedRandom(0.0))
    await setup.runner.start()
    await setup.ticks(90)  # 180 made-up seconds, base interval 15 s
    await setup.runner.shutdown()
    stats = setup.runner.snapshot()["jobs"]["live_poll"]
    assert 11 <= stats["started"] <= 13  # about 180 / 15, whatever the number of matches
    assert stats["ok"] == stats["started"]
    assert all(call.match_id is None for call in handler.calls)
    assert all(call.key == LIVE_KEY for call in handler.calls)


async def test_the_runner_makes_no_live_job_while_no_window_is_open() -> None:
    handler = RecordingHandler()
    far = made_up_match(
        "far", status=MatchStatus.NOT_STARTED, kickoff=START + timedelta(days=2)
    )  # window not open yet
    setup = make_runner({JobKind.LIVE_POLL: handler}, matches=[far], rng=FixedRandom(0.0))
    await setup.runner.start()
    await setup.ticks(30)
    await setup.runner.shutdown()
    assert handler.calls == []
    assert setup.runner.snapshot()["windows_open"] == 0
    assert setup.runner.snapshot()["jobs"]["live_poll"]["started"] == 0


async def test_a_new_runner_with_the_state_lost_polls_again_without_a_burst() -> None:
    first = RecordingHandler()
    one = make_runner(
        {JobKind.LIVE_POLL: first}, matches=[made_up_match("m1")], rng=FixedRandom(0.0)
    )
    await one.runner.start()
    await one.ticks(10)  # 20 made-up seconds
    await one.runner.shutdown()
    again = RecordingHandler()
    two = make_runner(
        {JobKind.LIVE_POLL: again},
        matches=[made_up_match("m1"), made_up_match("m2")],
        rng=FixedRandom(0.0),
    )
    await two.runner.start()
    await two.ticks(5)  # 10 made-up seconds: one poll at once, the next one 15 s later
    await two.runner.shutdown()
    assert len(first.calls) == 2
    assert len(again.calls) == 1
