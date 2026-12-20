"""Tests for the pure due-job planner (A09 part 2). All data is MADE UP; no clock, no database.

The random source is a fake: a seeded `random.Random` or a scripted list of values.
"""

import hashlib
import random
import time
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from fanfeed.config.scheduler import SchedulerSettings
from fanfeed.domain.enums import Source
from fanfeed.scheduler.due_jobs import (
    DuePlan,
    JobKey,
    JobKind,
    JobState,
    ScheduleState,
    plan_due_jobs,
)
from fanfeed.scheduler.windows import WatchWindow, WindowReason

SETTINGS = SchedulerSettings()
T0 = datetime(2026, 12, 6, 12, 0, 0, tzinfo=UTC)  # made up


class ScriptedRandom:
    """Fake random source: returns the given values in a loop."""

    def __init__(self, *values: float) -> None:
        self._values = values
        self._index = 0

    def random(self) -> float:
        value = self._values[self._index % len(self._values)]
        self._index += 1
        return value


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


def key(kind: JobKind, match_id: str | None, source: Source) -> JobKey:
    return JobKey.of(kind, match_id, source)


LIVE_A = key(JobKind.LIVE_POLL, None, Source.FLASHSCORE)  # A12: one live job per source
RATINGS_A = key(JobKind.RATINGS_POLL, "a", Source.RUBISCORE)
FIXTURES = key(JobKind.FIXTURES_REFRESH, None, Source.FLASHSCORE)


def run(
    now: datetime,
    windows: list[WatchWindow],
    state: ScheduleState,
    rng: random.Random | ScriptedRandom,
) -> DuePlan:
    return plan_due_jobs(now, windows, SETTINGS, state, rng)


def job_state(plan: DuePlan, job_key: JobKey) -> JobState:
    found = plan.state.get(job_key)
    assert found is not None
    return found


def test_empty_state_is_valid_and_fixtures_refresh_is_due_at_once() -> None:
    plan = run(T0, [], ScheduleState(), random.Random(1))
    assert [d.key for d in plan.due] == [FIXTURES]
    assert plan.due[0].due_at == T0
    assert job_state(plan, FIXTURES).next_due_at == T0 + timedelta(hours=8)


def test_fixtures_refresh_is_due_again_only_after_its_interval() -> None:
    rng = random.Random(1)
    state = run(T0, [], ScheduleState(), rng).state
    before = run(T0 + timedelta(hours=8) - timedelta(seconds=1), [], state, rng)
    assert before.due == ()
    exactly = run(T0 + timedelta(hours=8), [], state, rng)
    assert [d.key for d in exactly.due] == [FIXTURES]


def test_new_poll_keys_get_a_phase_inside_their_interval() -> None:
    plan = run(T0, [window("a")], ScheduleState(), ScriptedRandom(0.5))
    assert job_state(plan, LIVE_A).next_due_at == T0 + timedelta(seconds=10)  # 0.5 * 20
    assert job_state(plan, RATINGS_A).next_due_at == T0 + timedelta(seconds=165)  # 0.5 * 330
    assert plan.due[0].key == FIXTURES  # the new polls are not due in the same call


def test_phases_differ_between_keys() -> None:
    windows = [window(f"m{i}") for i in range(50)]
    plan = run(T0, windows, ScheduleState(), random.Random(7))
    # A12: the live poll is ONE source-level key, so the per-match phases are the ratings ones.
    ratings_times = {
        s.next_due_at for s in plan.state.jobs if s.key.kind == JobKind.RATINGS_POLL.value
    }
    assert len(ratings_times) > 40
    for s in plan.state.jobs:
        if s.key.kind == JobKind.RATINGS_POLL.value:
            assert T0 <= s.next_due_at < T0 + timedelta(seconds=330)
    live_states = [s for s in plan.state.jobs if s.key.kind == JobKind.LIVE_POLL.value]
    assert [s.key for s in live_states] == [LIVE_A]
    assert T0 <= live_states[0].next_due_at < T0 + timedelta(seconds=20)


def test_zero_phase_poll_is_due_at_once() -> None:
    plan = run(T0, [window("a")], ScheduleState(), ScriptedRandom(0.0))
    assert LIVE_A in [d.key for d in plan.due]


def test_live_and_ratings_intervals_hold_over_many_draws() -> None:
    rng = random.Random(3)
    state = ScheduleState()
    fires: dict[JobKey, list[datetime]] = {}
    for second in range(0, 6 * 3600, 1):
        plan = run(T0 + timedelta(seconds=second), [window("a")], state, rng)
        state = plan.state
        for due in plan.due:
            fires.setdefault(due.key, []).append(due.due_at)
    live = fires[LIVE_A]
    ratings = fires[RATINGS_A]
    assert len(live) > 1000
    assert len(ratings) > 50
    live_gaps = [(b - a).total_seconds() for a, b in zip(live, live[1:], strict=False)]
    ratings_gaps = [(b - a).total_seconds() for a, b in zip(ratings, ratings[1:], strict=False)]
    assert min(live_gaps) >= 15
    assert max(live_gaps) <= 20
    assert min(ratings_gaps) >= 270
    assert max(ratings_gaps) <= 330


@pytest.mark.parametrize(
    ("draw", "live_step", "ratings_step"), [(0.0, 15, 270), (0.5, 17.5, 300), (0.999999, 20, 330)]
)
def test_jitter_bounds_at_the_edges(draw: float, live_step: float, ratings_step: float) -> None:
    state = ScheduleState(
        jobs=(
            JobState(key=LIVE_A, last_due_at=None, next_due_at=T0),
            JobState(key=RATINGS_A, last_due_at=None, next_due_at=T0),
        )
    )
    plan = run(T0, [window("a")], state, ScriptedRandom(draw))
    assert (job_state(plan, LIVE_A).next_due_at - T0).total_seconds() == pytest.approx(
        live_step, abs=0.001
    )
    assert (job_state(plan, RATINGS_A).next_due_at - T0).total_seconds() == pytest.approx(
        ratings_step, abs=0.001
    )


def test_long_gap_fires_once_and_next_due_is_in_the_future() -> None:
    state = ScheduleState(
        jobs=(
            JobState(key=LIVE_A, last_due_at=T0, next_due_at=T0 + timedelta(seconds=17)),
            JobState(key=RATINGS_A, last_due_at=T0, next_due_at=T0 + timedelta(seconds=300)),
            JobState(key=FIXTURES, last_due_at=T0, next_due_at=T0 + timedelta(hours=8)),
        )
    )
    later = T0 + timedelta(hours=2)
    plan = run(later, [window("a")], state, random.Random(2))
    keys = [d.key for d in plan.due]
    assert sorted(keys) == sorted([LIVE_A, RATINGS_A])  # once each, no burst
    assert plan.due[0].due_at < later  # reported with the time it was scheduled for
    for s in plan.state.jobs:
        assert s.next_due_at > later
    again = run(later, [window("a")], plan.state, random.Random(2))
    assert again.due == ()


def test_closed_window_jobs_are_dropped() -> None:
    rng = random.Random(4)
    state = run(T0, [window("a"), window("b")], ScheduleState(), rng).state
    plan = run(T0 + timedelta(seconds=1), [window("a"), window("b", is_open=False)], state, rng)
    match_ids = {s.key.match_id for s in plan.state.jobs}
    assert match_ids == {"a", ""}
    plan2 = run(T0 + timedelta(seconds=2), [], plan.state, rng)
    assert [s.key for s in plan2.state.jobs] == [FIXTURES]


def test_simulated_restart_gives_a_valid_plan() -> None:
    rng = random.Random(5)
    state = ScheduleState()
    for second in range(0, 600):
        state = run(T0 + timedelta(seconds=second), [window("a")], state, rng).state
    restarted = run(T0 + timedelta(seconds=600), [window("a")], ScheduleState(), rng)
    assert FIXTURES in [d.key for d in restarted.due]
    assert len(restarted.state.jobs) == 3
    assert all(s.next_due_at >= T0 + timedelta(seconds=600) for s in restarted.state.jobs)


def test_naive_now_is_rejected() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        run(datetime(2026, 12, 6, 12, 0, 0), [], ScheduleState(), random.Random(1))


def test_other_time_zone_gives_the_same_result() -> None:
    plus_two = timezone(timedelta(hours=2))
    a = run(T0, [window("a")], ScheduleState(), random.Random(9))
    b = run(T0.astimezone(plus_two), [window("a")], ScheduleState(), random.Random(9))
    assert [d.key for d in a.due] == [d.key for d in b.due]
    assert [(s.key, s.next_due_at) for s in a.state.jobs] == [
        (s.key, s.next_due_at) for s in b.state.jobs
    ]


def test_deterministic_and_input_not_mutated() -> None:
    windows = [window(f"m{i}") for i in range(20)]
    state = run(T0, windows, ScheduleState(), random.Random(11)).state
    snapshot = state.jobs
    later = T0 + timedelta(seconds=40)
    first = run(later, windows, state, random.Random(12))
    second = run(later, windows, state, random.Random(12))
    assert first == second
    assert state.jobs == snapshot
    assert len(windows) == 20


def test_output_is_sorted_by_due_time_then_key() -> None:
    state = ScheduleState(
        jobs=(
            JobState(key=LIVE_A, last_due_at=None, next_due_at=T0 + timedelta(seconds=3)),
            JobState(
                key=key(JobKind.RATINGS_POLL, "b", Source.RUBISCORE),
                last_due_at=None,
                next_due_at=T0 + timedelta(seconds=1),
            ),
            JobState(
                key=key(JobKind.RATINGS_POLL, "c", Source.RUBISCORE),
                last_due_at=None,
                next_due_at=T0 + timedelta(seconds=3),
            ),
            JobState(key=RATINGS_A, last_due_at=None, next_due_at=T0 + timedelta(hours=1)),
            JobState(key=FIXTURES, last_due_at=T0, next_due_at=T0 + timedelta(hours=8)),
        )
    )
    windows = [window("a"), window("b"), window("c")]
    plan = run(T0 + timedelta(seconds=5), windows, state, random.Random(1))
    order = [(d.due_at, d.key) for d in plan.due]
    assert order == sorted(order)
    # Same due time (+3 s): the live key sorts before the ratings key (kind text).
    assert [d.key.match_id for d in plan.due] == ["b", "", "c"]
    assert [s.key for s in plan.state.jobs] == sorted(s.key for s in plan.state.jobs)


def test_max_concurrent_jobs_is_passed_through_not_applied() -> None:
    windows = [window(f"m{i}") for i in range(10)]
    state = ScheduleState(
        jobs=tuple(
            JobState(
                key=key(JobKind.RATINGS_POLL, f"m{i}", Source.RUBISCORE),
                last_due_at=None,
                next_due_at=T0,
            )
            for i in range(10)
        )
    )
    plan = run(T0, windows, state, random.Random(1))
    assert plan.max_concurrent_jobs == SETTINGS.max_concurrent_jobs
    assert len([d for d in plan.due if d.key.kind == JobKind.RATINGS_POLL.value]) == 10


def test_thousands_of_keys_run_fast() -> None:
    windows = [window(f"m{i}") for i in range(5000)]
    started = time.perf_counter()
    plan = run(T0, windows, ScheduleState(), random.Random(1))
    assert time.perf_counter() - started < 5.0
    assert len(plan.state.jobs) == 5002  # 5000 ratings + ONE live + the fixtures refresh


def test_only_now_changes_the_result_no_clock_read() -> None:
    state = run(T0, [window("a")], ScheduleState(), random.Random(1)).state
    one = run(T0 + timedelta(seconds=30), [window("a")], state, random.Random(2))
    two = run(T0 + timedelta(seconds=31), [window("a")], state, random.Random(2))
    assert [d.key for d in one.due] == [d.key for d in two.due]
    source = (Path(__file__).parents[2] / "src/fanfeed/scheduler/due_jobs.py").read_text(
        encoding="utf-8"
    )
    for banned in ("datetime.now", "utcnow", "time.time", "monotonic", "import random"):
        assert banned not in source


def test_duplicate_or_bad_state_is_refused() -> None:
    entry = JobState(key=LIVE_A, last_due_at=None, next_due_at=T0)
    with pytest.raises(ValueError, match="duplicate"):
        ScheduleState(jobs=(entry, entry))
    naive = JobState(key=LIVE_A, last_due_at=None, next_due_at=datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="timezone-aware"):
        ScheduleState(jobs=(naive,))


# Pinned sha256 of the real Flashscore samples (taken from the build_23_1b zip, A09-2).
_PINNED = {
    "fixtures_na_20261129-091451.html": (
        "4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076"
    ),
    "fixtures_na_20261129-091452.json": (
        "08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae"
    ),
    "fixtures_na_20261130-202219.html": (
        "a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74"
    ),
    "fixtures_na_20261130-202221.json": (
        "c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0"
    ),
}


# `_notes.md` only ever grows (the owner appends the notes of new captures). The first 38558 bytes
# are the file as pinned in build 25 and must stay exactly as they were (A13a: the new lineup
# notes were appended after them).
_NOTES_PREFIX_BYTES = 38558
_NOTES_PREFIX_SHA256 = "18e8744b8ddc1c952db7fa940523f3c09aaae2ffbf405b901726090751e9a992"


def test_real_flashscore_notes_only_grew() -> None:
    notes = Path(__file__).parents[1] / "fixtures" / "flashscore" / "_notes.md"
    if not notes.exists():
        pytest.skip("real notes absent")
    head = notes.read_bytes()[:_NOTES_PREFIX_BYTES]
    assert hashlib.sha256(head).hexdigest() == _NOTES_PREFIX_SHA256


def test_real_flashscore_samples_are_unchanged() -> None:
    folder = Path(__file__).parents[1] / "fixtures" / "flashscore"
    missing = [name for name in _PINNED if not (folder / name).exists()]
    if missing:
        pytest.skip(f"real samples absent: {missing}")
    for name, expected in _PINNED.items():
        assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == expected, name
