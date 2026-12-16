"""The live handler through the A09a runner with the source-level key (A12 step 2).

All data is MADE UP (made-up clock, matches and feed answers). The runner and its overlap guard
are the real ones.
"""

import asyncio

from fanfeed.domain.enums import MatchStatus
from fanfeed.scheduler.due_jobs import JobKind
from fanfeed.scheduler.jobs import JobContext, JobResult
from fanfeed.scheduler.runner import key_text
from tests.fakes.runner_fakes import FixedRandom, made_up_match, make_runner
from tests.unit.test_live_handler import FakeAdapter, handler_for, make_store, rec, stored_match

S = MatchStatus


class GatedAdapter(FakeAdapter):
    """A fake adapter whose answer waits for a gate (a slow request)."""

    def __init__(self, gate: asyncio.Event) -> None:
        super().__init__(today=[[rec(0, S.LIVE, 1, 0)]])
        self.gate = gate

    async def fetch_live_state(self, day_offset: int | str = 0):  # type: ignore[no-untyped-def]
        await self.gate.wait()
        return await super().fetch_live_state(day_offset)


async def test_made_up_a_second_tick_during_a_run_is_skipped_and_the_run_is_counted() -> None:
    gate = asyncio.Event()
    store = make_store(stored_match(0))
    adapter = GatedAdapter(gate)
    handler = handler_for(store, adapter)
    matches = [made_up_match(f"m{i}") for i in range(4)]  # four live matches, ONE source-level key
    setup = make_runner({JobKind.LIVE_POLL: handler}, matches=matches, rng=FixedRandom(0.0))
    await setup.runner.start()
    await setup.ticks(40)  # 80 made-up seconds while the first request is still waiting
    data = setup.runner.snapshot()
    assert adapter.offsets == []  # the request has not even been answered yet
    stats = data["jobs"]["live_poll"]
    assert stats["started"] == 1  # one run, not one per tick and not one per match
    assert stats["skipped_overlap"] >= 3  # counted, never queued
    assert data["jobs_running"] == 1 and data["jobs_waiting"] == 0
    gate.set()
    await setup.ticks(4)
    await setup.runner.shutdown()
    final = setup.runner.snapshot()["jobs"]["live_poll"]
    assert final["ok"] >= 1 and final["failed"] == 0
    summary = final["last_summary"]
    assert summary is not None and summary["requests"] == 1 and summary["updated"] in (0, 1)
    assert store.live_view("made-up-m0").home_score == 1  # the goal reached the store


async def test_made_up_the_runner_runs_the_handler_with_the_source_level_key() -> None:
    store = make_store(stored_match(0))
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 0, 0)]])
    inner = handler_for(store, adapter)
    seen: list[JobContext] = []

    async def handler(context: JobContext) -> JobResult:
        seen.append(context)
        return await inner(context)

    matches = [made_up_match(f"m{i}") for i in range(6)]
    setup = make_runner({JobKind.LIVE_POLL: handler}, matches=matches, rng=FixedRandom(0.0))
    await setup.runner.start()
    await setup.ticks(90)  # 180 made-up seconds, interval 15 s
    await setup.runner.shutdown()
    stats = setup.runner.snapshot()["jobs"]["live_poll"]
    assert 11 <= stats["started"] <= 13  # not one run per match
    assert stats["ok"] == stats["started"]
    assert len(adapter.offsets) == stats["started"]  # one request per run, never more here
    assert {key_text(call.key) for call in seen} == {"live_poll|-|flashscore"}
    assert all(call.match_id is None for call in seen)
