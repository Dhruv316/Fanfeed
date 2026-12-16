"""The `enabled_kinds` parameter of `plan_due_jobs` (added in A09a). All data is MADE UP.

The A09 tests in test_due_jobs.py are untouched: without the parameter nothing changes.
"""

import random

from fanfeed.config.scheduler import load_scheduler_settings
from fanfeed.scheduler.due_jobs import JobKind, ScheduleState, plan_due_jobs
from fanfeed.scheduler.windows import WatchWindow, plan_watch_windows
from tests.fakes.runner_fakes import START, made_up_match

SETTINGS = load_scheduler_settings({})


def windows() -> list[WatchWindow]:
    matches = [made_up_match("a").match, made_up_match("b").match]
    return plan_watch_windows(matches, SETTINGS, now=START)


class CountingRandom:
    def __init__(self, seed: int) -> None:
        self._inner = random.Random(seed)
        self.draws = 0

    def random(self) -> float:
        self.draws += 1
        return self._inner.random()


def test_the_default_plans_every_kind_as_in_a09() -> None:
    plain = plan_due_jobs(START, windows(), SETTINGS, ScheduleState(), random.Random(1))
    everything = plan_due_jobs(
        START, windows(), SETTINGS, ScheduleState(), random.Random(1), set(JobKind)
    )
    assert plain == everything
    kinds = {job.key.kind for job in plain.state.jobs}
    assert kinds == {"fixtures_refresh", "live_poll", "ratings_poll"}


def test_a_kind_that_is_not_enabled_gets_no_key_and_no_random_draw() -> None:
    rng = CountingRandom(1)
    plan = plan_due_jobs(
        START, windows(), SETTINGS, ScheduleState(), rng, {JobKind.FIXTURES_REFRESH}
    )
    assert {job.key.kind for job in plan.state.jobs} == {"fixtures_refresh"}
    assert [job.key.kind for job in plan.due] == ["fixtures_refresh"]
    assert rng.draws == 0  # the fixtures refresh draws nothing and the others do not exist


def test_only_the_live_kind_enabled_gives_live_keys_only() -> None:
    only_live = {JobKind.LIVE_POLL}
    plan = plan_due_jobs(START, windows(), SETTINGS, ScheduleState(), random.Random(1), only_live)
    assert {job.key.kind for job in plan.state.jobs} == {"live_poll"}
    assert len(plan.state.jobs) == 1  # A12: one source-level live key, whatever the matches


def test_no_enabled_kind_means_no_job_at_all() -> None:
    plan = plan_due_jobs(START, windows(), SETTINGS, ScheduleState(), random.Random(1), set())
    assert plan.state.jobs == ()
    assert plan.due == ()


def test_a_key_of_a_kind_that_is_switched_off_is_dropped_from_the_state() -> None:
    first = plan_due_jobs(START, windows(), SETTINGS, ScheduleState(), random.Random(1))
    second = plan_due_jobs(
        START, windows(), SETTINGS, first.state, random.Random(1), {JobKind.FIXTURES_REFRESH}
    )
    assert {job.key.kind for job in second.state.jobs} == {"fixtures_refresh"}
