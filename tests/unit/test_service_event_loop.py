"""The event loop stays free for `/health` while the scheduler works (A12a step 1).

THE BOUND, written down: the web server and the scheduler share ONE event loop. A job that only
awaits (I/O) never delays `/health`. A job that burns the CPU for T seconds without an await
blocks `/health` for about T seconds. So every CPU-heavy step must be short. The only one in the
live poll is the parse of the 600 KB day feed; it is measured below, and the decision (no worker
thread) holds while the best of five parses stays under 50 ms on the machine running the tests.

Everything here is made up except the real live sample, which is only READ.
"""

import asyncio
import time
from pathlib import Path

import pytest

from fanfeed.api.app import create_app
from fanfeed.config.settings import load_settings
from fanfeed.domain.enums import Source
from fanfeed.scheduler.service_status import SchedulerState, SchedulerStatusHolder
from fanfeed.scheduler.supervisor import RunnerSupervisor
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.live_state_parser import parse_live_states
from fanfeed.sources.sample_listing import parse_sample_name
from tests.fakes.service_fakes import RecordingClock, asgi_get, wait_until
from tests.unit.conftest import FLASHSCORE_SAMPLES

LIVE_SAMPLE = "live_list_live_20261213-153824.txt"
PARSE_DECISION_SECONDS = 0.05
# A made-up awaiting job must not delay the loop by more than this. Real delays are under 5 ms;
# the bound is generous so a busy test machine cannot make the test flaky.
AWAIT_LAG_BOUND_SECONDS = 0.25


class LagMeter:
    """Wakes every 5 ms and records the longest time it was kept waiting beyond that."""

    def __init__(self) -> None:
        self.worst = 0.0
        self._task: asyncio.Task[None] | None = None

    async def _watch(self) -> None:
        while True:
            before = time.perf_counter()
            await asyncio.sleep(0.005)
            self.worst = max(self.worst, time.perf_counter() - before - 0.005)

    async def __aenter__(self) -> "LagMeter":
        self._task = asyncio.create_task(self._watch())
        await asyncio.sleep(0.02)
        self.worst = 0.0
        return self

    async def __aexit__(self, *exc: object) -> None:
        assert self._task is not None
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)


class AwaitingRunner:
    """A made-up runner whose jobs only await, like the real ones (network, database)."""

    last_tick_at = None

    def __init__(self, rounds: int) -> None:
        self.rounds = rounds
        self.finished = False

    def request_stop(self) -> None:
        self.rounds = 0

    async def run(self) -> None:
        while self.rounds > 0:
            self.rounds -= 1
            await asyncio.sleep(0.01)  # a fake slow job: waits for "I/O"
        self.finished = True
        await asyncio.sleep(3600)


class BurningRunner:
    """A made-up runner with a job that burns the CPU without any await."""

    last_tick_at = None

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self.burned = False

    def request_stop(self) -> None:
        pass

    async def run(self) -> None:
        end = time.perf_counter() + self.seconds
        while time.perf_counter() < end:
            pass
        self.burned = True
        await asyncio.sleep(3600)


def supervise(runner: AwaitingRunner | BurningRunner) -> RunnerSupervisor:
    return RunnerSupervisor(
        factory=lambda: runner,
        status=SchedulerStatusHolder(SchedulerState.STARTING),
        clock=RecordingClock(),
        start_delay_seconds=0.0,
        stop_grace_seconds=0.0,
        stop_margin_seconds=0.05,
        force_wait_seconds=0.05,
    )


async def test_a_slow_job_that_awaits_does_not_delay_health() -> None:
    app = create_app(load_settings({}))
    runner = AwaitingRunner(rounds=40)
    supervisor = supervise(runner)
    async with LagMeter() as meter:
        supervisor.start()
        slowest = 0.0
        while not runner.finished:
            started = time.perf_counter()
            status, _ = await asgi_get(app)
            slowest = max(slowest, time.perf_counter() - started)
            assert status == 200
            await asyncio.sleep(0.005)
    await supervisor.stop()
    assert meter.worst < AWAIT_LAG_BOUND_SECONDS
    assert slowest < AWAIT_LAG_BOUND_SECONDS


async def test_a_job_that_burns_the_cpu_is_detected_as_loop_lag() -> None:
    burn = 0.2
    runner = BurningRunner(burn)
    supervisor = supervise(runner)
    async with LagMeter() as meter:
        supervisor.start()
        await wait_until(lambda: runner.burned, turns=100_000)
        await asyncio.sleep(0.02)
    await supervisor.stop()
    # The loop was blocked for about the whole burn: the detector sees most of it.
    assert meter.worst >= burn * 0.8


async def test_health_waits_about_as_long_as_a_cpu_burning_job_runs() -> None:
    burn = 0.2
    app = create_app(load_settings({}))
    runner = BurningRunner(burn)
    supervisor = supervise(runner)
    started = time.perf_counter()
    supervisor.start()
    await asyncio.sleep(0.05)  # due in the middle of the burn, so it is answered only after it
    status, _ = await asgi_get(app)
    waited = time.perf_counter() - started
    await supervisor.stop()
    assert status == 200
    assert runner.burned
    assert waited >= burn * 0.8  # the documented bound: /health waits for the burn


# ---- the one CPU-heavy step: the parse of the 600 KB live feed -------------------------------


def _raw(path: Path) -> RawResponse:
    parsed = parse_sample_name(path.name)
    assert parsed is not None
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/",
        status=200,
        headers={"content-type": "text/plain"},
        body=path.read_bytes(),
        fetched_at=parsed.taken_at,
        elapsed_ms=0,
    )


@pytest.mark.skipif(
    not (FLASHSCORE_SAMPLES / LIVE_SAMPLE).is_file(),
    reason=f"the real sample {LIVE_SAMPLE} is not present",
)
async def test_one_parse_of_the_live_feed_stays_short_so_no_worker_thread_is_needed() -> None:
    raw = _raw(FLASHSCORE_SAMPLES / LIVE_SAMPLE)
    assert len(raw.body) > 500_000
    parse_live_states(raw)  # warm up
    times = []
    for _ in range(5):
        started = time.perf_counter()
        parse_live_states(raw)
        times.append(time.perf_counter() - started)
    print(f"live feed parse ({len(raw.body)} bytes): best {min(times) * 1000:.1f} ms")
    assert min(times) < PARSE_DECISION_SECONDS


@pytest.mark.skipif(
    not (FLASHSCORE_SAMPLES / LIVE_SAMPLE).is_file(),
    reason=f"the real sample {LIVE_SAMPLE} is not present",
)
async def test_a_parse_on_the_loop_delays_it_by_about_one_parse_only() -> None:
    raw = _raw(FLASHSCORE_SAMPLES / LIVE_SAMPLE)
    parse_live_states(raw)
    async with LagMeter() as meter:
        await asyncio.sleep(0.01)
        parse_live_states(raw)
        await asyncio.sleep(0.01)
    assert meter.worst < 0.25
