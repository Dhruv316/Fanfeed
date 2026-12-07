"""Measurements of the idle runner (A09a). Run with `-s` to see the numbers.

They assert only loose bounds, so a slow machine does not fail them; the numbers go to
docs/BUILD_LOG.md. Everything is offline and uses a made-up clock.
"""

import time
import tracemalloc
from datetime import timedelta

from fanfeed.db.planning_matches import PlanningMatch
from fanfeed.domain.enums import MatchStatus
from fanfeed.scheduler.due_jobs import JobKind
from tests.fakes.runner_fakes import START, RecordingHandler, made_up_match, make_runner

LIVE = JobKind.LIVE_POLL
FIXTURES = JobKind.FIXTURES_REFRESH


def many_matches(count: int) -> list[PlanningMatch]:
    """Mostly not started (inside the next 48 hours) and finished, a few live."""
    matches: list[PlanningMatch] = []
    for number in range(count):
        if number % 50 == 0:
            status, kickoff = MatchStatus.LIVE, START - timedelta(minutes=30)
        elif number % 3 == 0:
            status, kickoff = MatchStatus.FINISHED, START - timedelta(hours=5)
        else:
            status, kickoff = MatchStatus.NOT_STARTED, START + timedelta(minutes=10 * number)
        matches.append(made_up_match(f"m{number}", status=status, kickoff=kickoff))
    return matches


async def idle_tick_milliseconds(count: int) -> float:
    # A live handler is registered but a long first phase keeps every poll away: the tick is idle.
    setup = make_runner({FIXTURES: RecordingHandler()}, matches=many_matches(count))
    await setup.runner.start()
    await setup.runner.tick()  # the fixtures refresh runs once
    await setup.clock.sleep(0)
    rounds = 200
    started = time.process_time()
    for _ in range(rounds):
        await setup.runner.tick()
    spent = time.process_time() - started
    await setup.runner.shutdown()
    return spent / rounds * 1000.0


async def test_cpu_time_of_one_idle_tick_with_100_and_1000_matches() -> None:
    small = await idle_tick_milliseconds(100)
    large = await idle_tick_milliseconds(1000)
    print(f"\nMEASURED idle tick: 100 matches {small:.3f} ms, 1000 matches {large:.3f} ms")
    # One tick every 2 s: 0.15 CPU would allow 300 ms per tick. 50 ms is a very loose bound.
    assert large < 50.0
    assert small < large * 2 + 1.0


async def test_memory_and_queries_over_a_simulated_hour_with_1000_matches() -> None:
    handler = RecordingHandler()
    setup = make_runner({FIXTURES: handler, LIVE: RecordingHandler()}, matches=many_matches(1000))
    await setup.runner.start()
    await setup.ticks(50)
    tracemalloc.start()
    before = tracemalloc.get_traced_memory()[0]
    reads_before = len(setup.reader.calls)
    await setup.ticks(1800)  # one hour of 2 s ticks
    after, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    reads = len(setup.reader.calls) - reads_before
    await setup.runner.shutdown()
    grown = (after - before) / 1024
    print(f"\nMEASURED one hour, 1000 matches: growth {grown:.0f} KiB, peak {peak / 1024:.0f} KiB")
    print(f"MEASURED one hour: {reads} match list reads, {len(handler.calls)} fixtures runs")
    assert grown < 5 * 1024  # no growth with time (the schedule state and counters are bounded)
    assert 55 <= reads <= 62  # the 60 s interval, and nothing else (no fixtures run in this hour)
