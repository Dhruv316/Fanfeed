"""The runner over time (A09a): cadence for a simulated hour, database trouble, shutdown, logs.

Offline, with a made-up clock. The real waits are tiny (0.05 s) and only where a time limit or a
grace time is the thing being tested.
"""

import asyncio
import json
import random
from datetime import datetime, timedelta

from structlog.testing import capture_logs

from fanfeed.config.runner import load_runner_settings
from fanfeed.config.scheduler import load_scheduler_settings
from fanfeed.scheduler.due_jobs import JobKind
from fanfeed.scheduler.jobs import JobContext, JobHandler, JobResult
from tests.fakes.runner_fakes import (
    START,
    FakeReader,
    FixedRandom,
    RecordingHandler,
    made_up_match,
    make_runner,
)

LIVE = JobKind.LIVE_POLL
FIXTURES = JobKind.FIXTURES_REFRESH
KNOWN_EVENTS = frozenset(
    {
        "job_kind_ignored",
        "resuming: 1 windows open, 1 live matches",
        "resuming: 0 windows open, 0 live matches",
        "job_finished",
        "job_skipped_overlap",
        "scheduler_summary",
        "database_unreachable",
        "database_recovered",
        "shutdown_started",
        "shutdown_complete",
    }
)


def seconds_after_start(moments: list[datetime]) -> list[float]:
    return [(moment - START).total_seconds() for moment in moments]


def gaps(values: list[float]) -> list[float]:
    return [later - earlier for earlier, later in zip(values, values[1:], strict=False)]


# ---- cadence over a simulated hour --------------------------------------------------------------


async def test_cadence_over_a_simulated_hour() -> None:
    fixtures = RecordingHandler()
    live = RecordingHandler()
    every_15_minutes = load_scheduler_settings({"FANFEED_FIXTURES_REFRESH_INTERVAL_SECONDS": "900"})
    setup = make_runner(
        {FIXTURES: fixtures, LIVE: live},
        matches=[made_up_match("m1")],
        scheduler=every_15_minutes,
        rng=random.Random(3),
    )
    await setup.runner.start()
    await setup.ticks(1800)  # 3600 made-up seconds, one tick every 2 s
    await setup.runner.shutdown()

    # The fixtures refresh: once at the start, then by its interval.
    assert seconds_after_start(fixtures.times()) == [0.0, 900.0, 1800.0, 2700.0]

    # Live polls: one per 15 to 20 s for the one live match (2 s of tick rounding on top).
    starts = seconds_after_start(live.times())
    steps = gaps(starts)
    assert 170 <= len(starts) <= 245
    assert all(13.0 <= step <= 22.0 for step in steps)
    assert 15.0 <= sum(steps) / len(steps) <= 20.0

    # The match list: read at the start, every 60 s, and right after each fixtures refresh.
    reads = seconds_after_start(setup.reader.calls)
    assert reads[0] == 0.0
    assert 60 <= len(reads) <= 66
    assert all(step <= 62.0 for step in gaps(reads))
    for refresh in seconds_after_start(fixtures.times()):
        assert any(0 < read - refresh <= 4 for read in reads), refresh
    assert len([step for step in gaps(reads) if step < 58.0]) <= 4


async def test_idle_ticks_make_no_query_and_no_log_line() -> None:
    setup = make_runner({FIXTURES: RecordingHandler()}, rng=FixedRandom(0.0))
    await setup.runner.start()
    with capture_logs() as logs:
        await setup.ticks(20)  # 40 s, inside the 60 s re-read interval
    assert len(setup.reader.calls) == 1 + 1  # the start and the one after the fixtures refresh
    assert [entry["event"] for entry in logs] == ["job_finished"]  # one job run, no tick lines
    await setup.runner.shutdown()


async def test_a_periodic_summary_is_logged_and_no_line_per_tick() -> None:
    fixtures = RecordingHandler()
    handlers: dict[JobKind, JobHandler] = {FIXTURES: fixtures, LIVE: RecordingHandler()}
    setup = make_runner(handlers, matches=[made_up_match("m1")])
    with capture_logs() as logs:
        await setup.runner.start()
        await setup.ticks(400)  # 800 s: two summaries at the default 300 s
        await setup.runner.shutdown()
    events = [str(entry["event"]) for entry in logs]
    assert events.count("scheduler_summary") == 2
    assert set(events) <= KNOWN_EVENTS
    assert events.count("job_finished") >= len(fixtures.calls)  # one line per job run
    assert len(events) < 400  # far fewer lines than ticks
    summary = [entry for entry in logs if entry["event"] == "scheduler_summary"][0]
    json.dumps(summary, default=str)
    assert summary["state"] == "running"
    assert set(summary["jobs"]) == {"fixtures_refresh", "live_poll"}


# ---- database trouble ---------------------------------------------------------------------------


async def test_database_down_at_start_runs_on_retries_with_backoff_and_recovers_once() -> None:
    fixtures = RecordingHandler()
    reader = FakeReader([made_up_match("m1")])
    reader.fail_calls = 3
    setup = make_runner({FIXTURES: fixtures}, reader=reader, rng=FixedRandom(0.0))
    with capture_logs() as logs:
        await setup.runner.start()
        assert setup.runner.snapshot()["database_reachable"] is False
        await setup.ticks(30)  # 60 s
        await setup.runner.shutdown()
    attempts = seconds_after_start(reader.calls)
    assert attempts[:4] == [0.0, 6.0, 16.0, 36.0]  # 5, 10, 20 s waits, rounded up to a tick
    assert len(fixtures.calls) >= 1  # the loop ran its jobs while the list was unreadable
    assert len([e for e in logs if e["event"] == "database_unreachable"]) == 1
    assert len([e for e in logs if e["event"] == "database_recovered"]) == 1
    data = setup.runner.snapshot()
    assert data["database_reachable"] is True
    assert data["last_database_error_at"] is not None
    assert data["match_list_reads_failed"] == 3
    assert data["matches_cached"] == 1  # after the recovery the list is there


async def test_database_that_stays_down_never_ends_the_loop_and_the_wait_is_capped() -> None:
    reader = FakeReader()
    reader.fail_calls = 10_000
    setup = make_runner({FIXTURES: RecordingHandler()}, reader=reader, rng=FixedRandom(0.0))
    with capture_logs() as logs:
        await setup.runner.start()
        await setup.ticks(250)  # 500 s
    attempts = seconds_after_start(reader.calls)
    waits = gaps(attempts)
    assert waits[:5] == [6.0, 10.0, 20.0, 40.0, 60.0]  # doubles, then stops at the 60 s cap
    assert max(waits) == 60.0
    assert setup.runner.snapshot()["state"] == "running"
    assert setup.database.close_calls == 0  # it never gave up
    assert len([e for e in logs if e["event"] == "database_unreachable"]) == 1  # one line
    await setup.runner.shutdown()


async def test_a_list_read_that_fails_with_another_error_is_logged_and_retried() -> None:
    reader = FakeReader([made_up_match("m1")])
    reader.fail_with = ValueError("made-up bug in the read")
    setup = make_runner({FIXTURES: RecordingHandler()}, reader=reader, rng=FixedRandom(0.0))
    with capture_logs() as logs:
        await setup.runner.start()
        await setup.ticks(10)
        await setup.runner.shutdown()
    failed = [entry for entry in logs if entry["event"] == "match_list_read_failed"]
    assert failed and failed[0]["error_type"] == "ValueError"
    assert setup.runner.snapshot()["database_reachable"] is True  # not a database error


# ---- shutdown -----------------------------------------------------------------------------------


async def test_stop_with_a_running_job_waits_the_grace_then_cancels_and_closes_in_order() -> None:
    async def forever(_context: JobContext) -> JobResult | None:
        await asyncio.Event().wait()
        return None

    handler = RecordingHandler(forever)
    short_grace = load_runner_settings({}).model_copy(update={"shutdown_grace_seconds": 0.05})
    setup = make_runner(
        {LIVE: handler},
        matches=[made_up_match("m1")],
        runner_settings=short_grace,
        rng=FixedRandom(0.0),
    )
    with capture_logs() as logs:
        task = asyncio.create_task(setup.runner.run())
        await asyncio.sleep(0.02)  # a few thousand made-up ticks run in this time
        assert len(handler.calls) == 1 and handler.running == 1
        setup.runner.request_stop()
        await asyncio.wait_for(task, 5)
    assert handler.cancelled == 1
    assert setup.events == ["database.open", "fetcher.close", "database.close"]
    assert setup.runner.snapshot()["state"] == "stopped"
    assert setup.runner.snapshot()["jobs"]["live_poll"]["cancelled"] == 1
    names = [entry["event"] for entry in logs]
    assert names.index("shutdown_started") < names.index("shutdown_complete")


async def test_a_job_that_ends_inside_the_grace_time_is_not_cancelled() -> None:
    gate = asyncio.Event()

    async def hold(_context: JobContext) -> JobResult | None:
        await gate.wait()
        return None

    handler = RecordingHandler(hold)
    setup = make_runner({LIVE: handler}, matches=[made_up_match("m1")], rng=FixedRandom(0.0))
    await setup.runner.start()
    await setup.runner.tick()
    await setup.clock.sleep(0)
    assert handler.running == 1
    setup.runner.request_stop()
    closing = asyncio.create_task(setup.runner.shutdown())
    await asyncio.sleep(0.01)
    assert not closing.done()  # waiting for the job
    gate.set()
    await asyncio.wait_for(closing, 5)
    assert handler.cancelled == 0
    assert setup.runner.snapshot()["jobs"]["live_poll"]["ok"] == 1


async def test_no_job_starts_after_the_stop_request() -> None:
    handler = RecordingHandler()
    matches = [made_up_match("m1"), made_up_match("m2")]
    setup = make_runner({LIVE: handler}, matches=matches, rng=FixedRandom(0.0))
    await setup.runner.start()
    await setup.ticks(5)
    before = len(handler.calls)
    setup.runner.request_stop()
    await setup.ticks(30)
    assert len(handler.calls) == before
    await setup.runner.shutdown()
    assert len(handler.calls) == before


async def test_a_second_stop_ends_the_shutdown_promptly() -> None:
    gate = asyncio.Event()

    async def hold(_context: JobContext) -> JobResult | None:
        await gate.wait()
        return None

    slow_close_started = asyncio.Event()

    async def slow_close() -> None:
        slow_close_started.set()
        await asyncio.sleep(3600)

    handler = RecordingHandler(hold)
    setup = make_runner({LIVE: handler}, matches=[made_up_match("m1")], rng=FixedRandom(0.0))
    setup.runner._fetcher_closers = (slow_close,)  # a closer that would take an hour
    await setup.runner.start()
    await setup.runner.tick()
    await setup.clock.sleep(0)
    setup.runner.request_stop()  # grace time: 10 s
    closing = asyncio.create_task(setup.runner.shutdown())
    await asyncio.sleep(0.01)
    assert not closing.done()
    with capture_logs() as logs:
        setup.runner.request_stop()  # the second one
        await asyncio.wait_for(closing, 3)  # prompt: no 10 s grace and no hour-long close
    assert handler.cancelled == 1
    assert [entry["event"] for entry in logs].count("shutdown_forced") == 1
    assert setup.events[-1] == "database.close"  # the pool was still closed


async def test_run_for_a_duration_stops_by_itself_and_closes_everything() -> None:
    setup = make_runner({FIXTURES: RecordingHandler()}, rng=FixedRandom(0.0))
    await setup.runner.run(duration=timedelta(minutes=3))
    assert setup.runner.snapshot()["state"] == "stopped"
    assert setup.events == ["database.open", "fetcher.close", "database.close"]
    elapsed = (setup.clock.now() - START).total_seconds()
    assert 180.0 <= elapsed <= 184.0


async def test_run_once_runs_every_due_job_once_and_says_whether_one_failed() -> None:
    fine = make_runner({FIXTURES: RecordingHandler()}, rng=FixedRandom(0.0))
    assert await fine.runner.run_once() is True
    assert fine.runner.snapshot()["jobs"]["fixtures_refresh"]["ok"] == 1
    assert fine.events == ["database.open", "fetcher.close", "database.close"]

    async def broken(_context: JobContext) -> JobResult | None:
        raise ValueError("made-up failure")

    bad = make_runner({FIXTURES: RecordingHandler(broken)}, rng=FixedRandom(0.0))
    assert await bad.runner.run_once() is False
    assert bad.runner.snapshot()["jobs"]["fixtures_refresh"]["failed"] == 1
