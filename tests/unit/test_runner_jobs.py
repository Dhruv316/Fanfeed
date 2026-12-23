"""The runner and its jobs (A09a): overlap, limit, failures, time limit, handlers, restart.

Offline. A made-up clock, made-up random numbers, a made-up match list and made-up handlers. A
test never waits for the planned seconds; the only real waits are tiny (a job time limit of
0.05 s and a grace time of 0.05 s, set on purpose).
"""

import asyncio
import json
from collections.abc import Mapping, Sequence
from typing import Any

from structlog.testing import capture_logs

from fanfeed.config.runner import load_runner_settings
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceBlockedError, SourceCoolDownError
from fanfeed.scheduler.due_jobs import JobKey, JobKind
from fanfeed.scheduler.jobs import JobContext, JobOutcome, JobResult
from fanfeed.shared.redact import secret_parts
from tests.fakes.runner_fakes import (
    START,
    FixedRandom,
    RecordingHandler,
    made_up_match,
    make_runner,
)

LIVE = JobKind.LIVE_POLL
RATINGS = JobKind.RATINGS_POLL
URL = "postgresql://made-up-user:MADE-UP-PASSWORD@made-up-host.invalid:5432/made_up_db"


def live_key() -> JobKey:
    """The live poll is one job per source (A12 step 1): no match id."""
    return JobKey.of(JobKind.LIVE_POLL, None, Source.FLASHSCORE)


def ratings_key(match_id: str) -> JobKey:
    return JobKey.of(JobKind.RATINGS_POLL, match_id, Source.RUBISCORE)


def log_events(logs: Sequence[Mapping[str, Any]], name: str) -> list[Mapping[str, Any]]:
    return [entry for entry in logs if entry["event"] == name]


# ---- overlap ------------------------------------------------------------------------------------


async def test_a_job_due_while_the_same_key_still_runs_is_skipped_and_not_queued() -> None:
    gate = asyncio.Event()

    async def hold(_context: JobContext) -> JobResult | None:
        await gate.wait()
        return None

    handler = RecordingHandler(hold)
    setup = make_runner({LIVE: handler}, matches=[made_up_match("m1")], rng=FixedRandom(0.0))
    with capture_logs() as logs:
        await setup.runner.start()
        await setup.ticks(60)  # 120 made-up seconds, a poll is due about every 15 s
        held = setup.runner.snapshot()["jobs"]["live_poll"]
        assert len(handler.calls) == 1  # started once, never a second time
        assert handler.max_running == 1  # the concurrency counter
        assert held["started"] == 1
        assert held["skipped_overlap"] >= 5
        assert setup.runner.snapshot()["jobs_waiting"] == 0  # not queued
        assert len(log_events(logs, "job_skipped_overlap")) == 1  # logged once per run
        gate.set()
        await setup.ticks(10)  # 20 more seconds: runs only when due, no backlog
        await setup.runner.shutdown()
    assert 2 <= len(handler.calls) <= 3
    assert handler.max_running == 1


async def test_different_keys_run_in_parallel_up_to_the_limit_and_never_above_it() -> None:
    gate = asyncio.Event()

    async def hold(_context: JobContext) -> JobResult | None:
        await gate.wait()
        return None

    handler = RecordingHandler(hold)
    matches = [made_up_match(f"m{number}") for number in range(5)]
    setup = make_runner({RATINGS: handler}, matches=matches, rng=FixedRandom(0.0))
    await setup.runner.start()
    # A12: the per-match kind is the ratings poll (the live poll is one key per source).
    await setup.ticks(8)  # all five are due, the limit is 2
    data = setup.runner.snapshot()
    assert data["jobs_running"] == 2
    assert data["jobs_waiting"] == 3  # the other three wait for a free slot
    assert handler.max_running == 2
    gate.set()
    await setup.ticks(30)
    await setup.runner.shutdown()
    assert handler.max_running == 2  # never above the limit
    started = {call.match_id for call in handler.calls}
    assert started == {f"m{number}" for number in range(5)}  # nobody was lost


# ---- failures -----------------------------------------------------------------------------------


async def test_a_failing_job_never_stops_the_loop_and_the_counts_are_right() -> None:
    cool_down = SourceCoolDownError(Source.FLASHSCORE, "cooling down", START, 30.0)
    # The live poll is ONE key (A12 step 1), so the runs take turns: fine, boom, blocked, cool.
    turns: list[Exception | None] = [
        None,
        ValueError("made-up bug"),
        SourceBlockedError(Source.FLASHSCORE, "made-up block", status=403),
        cool_down,
    ]
    calls = {"count": 0}

    async def behave(_context: JobContext) -> JobResult | None:
        error = turns[calls["count"] % len(turns)]
        calls["count"] += 1
        if error is not None:
            raise error
        return None

    handler = RecordingHandler(behave)
    setup = make_runner({LIVE: handler}, matches=[made_up_match("m1")], rng=FixedRandom(0.0))
    with capture_logs() as logs:
        await setup.runner.start()
        await setup.ticks(180)
        await setup.runner.shutdown()
    assert len(handler.calls) >= 20  # the key kept running after every kind of failure
    fine = sum(1 for index in range(len(handler.calls)) if index % 4 == 0)
    stats = setup.runner.snapshot()["jobs"]["live_poll"]
    assert stats["started"] == len(handler.calls)
    assert stats["ok"] == fine
    assert stats["failed"] == len(handler.calls) - fine
    assert stats["timed_out"] == 0
    finished = log_events(logs, "job_finished")
    errors_seen = {str(entry["error_type"]) for entry in finished if "error_type" in entry}
    assert {"ValueError", "SourceBlockedError", "SourceCoolDownError"} <= errors_seen
    for entry in finished:
        assert {"kind", "key", "outcome", "duration_seconds"} <= set(entry)


async def test_a_failing_key_does_not_stop_the_other_keys_of_the_same_kind() -> None:
    # The per-match kind is the ratings poll (A12 step 1): four keys, one of them always fails.
    async def behave(context: JobContext) -> JobResult | None:
        if context.match_id == "boom":
            raise ValueError("made-up bug")
        return None

    handler = RecordingHandler(behave)
    names = ["fine-1", "boom", "fine-2", "fine-3"]
    matches = [made_up_match(name) for name in names]
    setup = make_runner({RATINGS: handler}, matches=matches, rng=FixedRandom(0.0))
    await setup.runner.start()
    await setup.ticks(30)  # every key is due once at the start (phase 0)
    await setup.runner.shutdown()
    stats = setup.runner.snapshot()["jobs"]["ratings_poll"]
    assert sorted(call.match_id or "" for call in handler.calls) == sorted(names)
    assert (stats["started"], stats["ok"], stats["failed"]) == (4, 3, 1)


async def test_a_job_that_runs_too_long_is_cancelled_and_counted_as_failed() -> None:
    async def forever(_context: JobContext) -> JobResult | None:
        await asyncio.Event().wait()
        return None

    handler = RecordingHandler(forever)
    short = load_runner_settings({}).model_copy(update={"job_timeout_seconds": 0.05})
    setup = make_runner(
        {LIVE: handler},
        matches=[made_up_match("m1")],
        runner_settings=short,
        rng=FixedRandom(0.0),
    )
    with capture_logs() as logs:
        await setup.runner.start()
        await setup.runner.tick()
        await asyncio.sleep(0.3)  # the only real wait: the time limit is 0.05 s
        stats = setup.runner.snapshot()["jobs"]["live_poll"]
        assert handler.cancelled == 1
        assert (stats["failed"], stats["timed_out"], stats["ok"]) == (1, 1, 0)
        assert setup.runner.snapshot()["jobs_running"] == 0
        await setup.ticks(3)  # the loop is still alive
        await setup.runner.shutdown()
    finished = log_events(logs, "job_finished")
    assert finished[0]["outcome"] == "timed_out"


async def test_a_result_with_outcome_failed_counts_as_failed_and_skipped_as_skipped() -> None:
    # One live key (A12 step 1): its runs take turns bad, skip.
    turns = [
        JobResult(JobOutcome.FAILED, {"leagues_failed": 1}, ("made-up error line",)),
        JobResult(JobOutcome.SKIPPED),
    ]
    calls = {"count": 0}

    async def behave(_context: JobContext) -> JobResult | None:
        result = turns[calls["count"] % 2]
        calls["count"] += 1
        return result

    setup = make_runner(
        {LIVE: RecordingHandler(behave)}, matches=[made_up_match("m1")], rng=FixedRandom(0.0)
    )
    await setup.runner.start()
    await setup.ticks(40)
    await setup.runner.shutdown()
    stats = setup.runner.snapshot()["jobs"]["live_poll"]
    assert stats["failed"] >= 1
    assert stats["skipped"] >= 1
    assert stats["ok"] == 0


# ---- handlers -----------------------------------------------------------------------------------


async def test_a_kind_without_a_handler_is_ignored_with_one_log_line() -> None:
    handler = RecordingHandler()
    setup = make_runner({LIVE: handler}, matches=[made_up_match("m1")], rng=FixedRandom(0.0))
    with capture_logs() as logs:
        await setup.runner.start()
        await setup.ticks(100)
        await setup.runner.shutdown()
    ignored = log_events(logs, "job_kind_ignored")
    # A14d step 1: the new kind `events_poll` has no handler yet either, so it is ignored too.
    # A14b step 2: the same for `lineups_poll`.
    assert sorted(str(entry["kind"]) for entry in ignored) == [
        "events_poll",
        "fixtures_refresh",
        "lineups_poll",
        "ratings_poll",
    ]
    jobs = setup.runner.snapshot()["jobs"]
    assert jobs["events_poll"]["started"] == 0
    assert jobs["ratings_poll"]["started"] == 0  # never planned, never a failure
    assert jobs["fixtures_refresh"]["started"] == 0
    assert jobs["ratings_poll"]["failed"] == 0
    assert jobs["live_poll"]["started"] > 0


async def test_a_registered_live_poll_handler_gets_the_expected_context() -> None:
    handler = RecordingHandler()
    setup = make_runner({LIVE: handler}, matches=[made_up_match("m1")], rng=FixedRandom(0.0))
    await setup.runner.start()
    await setup.ticks(3)
    await setup.runner.shutdown()
    context = handler.calls[0]
    assert context.key == live_key()
    assert context.kind is JobKind.LIVE_POLL
    assert context.match_id is None  # A12 step 1: a source-level job has no match
    assert context.source is Source.FLASHSCORE
    assert context.now == START


async def test_a_finished_match_far_in_the_past_gets_no_poll() -> None:
    old = made_up_match(
        "old",
        status=MatchStatus.FINISHED,
        updated_at=START.replace(year=2026, month=11),
    )
    handler = RecordingHandler()
    setup = make_runner({LIVE: handler}, matches=[old], rng=FixedRandom(0.0))
    await setup.runner.start()
    await setup.ticks(30)
    await setup.runner.shutdown()
    assert handler.calls == []
    assert setup.runner.snapshot()["windows_open"] == 0


# ---- restart ------------------------------------------------------------------------------------


async def test_a_new_runner_with_an_empty_state_resumes_from_the_database_without_a_burst() -> None:
    reader_matches = [made_up_match("m1")]
    first = RecordingHandler()
    one = make_runner({LIVE: first}, matches=reader_matches, rng=FixedRandom(0.0))
    await one.runner.start()
    await one.ticks(10)
    await one.runner.shutdown()
    assert len(first.calls) >= 1

    second = RecordingHandler()
    # The same fake database (the same reader), a NEW runner: its schedule state is empty.
    two = make_runner({LIVE: second}, matches=reader_matches, rng=FixedRandom(0.5))
    with capture_logs() as logs:
        await two.runner.start()
    text = "resuming: 1 windows open, 1 live matches"
    assert [entry["event"] for entry in logs if str(entry["event"]).startswith("resuming")] == [
        text
    ]
    assert two.runner.snapshot()["windows_open"] == 1
    assert two.runner.snapshot()["live_matches"] == 1
    await two.runner.tick()
    assert second.calls == []  # the random first phase: nothing fires at once
    await two.ticks(15)  # 30 made-up seconds
    await two.runner.shutdown()
    assert 1 <= len(second.calls) <= 2  # about one per 15 to 20 s: no catch-up burst


async def test_after_a_long_gap_a_job_fires_at_most_once() -> None:
    handler = RecordingHandler()
    setup = make_runner({LIVE: handler}, matches=[made_up_match("m1")], rng=FixedRandom(0.0))
    await setup.runner.start()
    await setup.ticks(5)
    before = len(handler.calls)
    setup.clock.advance(3600)  # the process was frozen for an hour
    await setup.runner.tick()
    await setup.clock.sleep(0)
    assert len(handler.calls) == before + 1  # one run, not 240 catch-up runs
    await setup.runner.tick()
    await setup.clock.sleep(0)
    assert len(handler.calls) == before + 1  # and the next one is a normal step away
    await setup.runner.shutdown()


# ---- snapshot and logging -----------------------------------------------------------------------


async def test_snapshot_is_plain_data_that_json_can_write() -> None:
    setup = make_runner({LIVE: RecordingHandler()}, matches=[made_up_match("m1")])
    before = setup.runner.snapshot()
    assert before["state"] == "new"
    await setup.runner.start()
    await setup.ticks(5)
    data = setup.runner.snapshot()
    json.dumps(data)  # only dict, list, int, float, str, bool and None
    assert data["state"] == "running"
    assert data["last_tick_at"] is not None
    assert data["last_match_list_read_at"] == START.isoformat()
    assert data["matches_cached"] == 1
    assert data["database_reachable"] is True
    assert data["last_database_error_at"] is None
    # A14d step 1: the snapshot lists every job kind, so `events_poll` is there (no handler yet).
    # A14b step 2: and `lineups_poll`.
    assert set(data["jobs"]) == {
        "events_poll",
        "fixtures_refresh",
        "lineups_poll",
        "live_poll",
        "ratings_poll",
    }
    for stats in data["jobs"].values():
        assert {"started", "ok", "failed", "skipped_overlap", "timed_out"} <= set(stats)
        assert {"last_outcome", "last_finished_at"} <= set(stats)
    await setup.runner.shutdown()
    assert setup.runner.snapshot()["state"] == "stopped"


async def test_an_error_text_never_shows_the_url_or_its_parts() -> None:
    async def leak(_context: JobContext) -> JobResult | None:
        raise RuntimeError(f"cannot connect to {URL} (user made-up-user, MADE-UP-PASSWORD)")

    setup = make_runner(
        {LIVE: RecordingHandler(leak)},
        matches=[made_up_match("m1")],
        rng=FixedRandom(0.0),
        secrets=secret_parts(URL),
    )
    with capture_logs() as logs:
        await setup.runner.start()
        await setup.ticks(10)
        await setup.runner.shutdown()
    shown = json.dumps(logs, default=str) + json.dumps(setup.runner.snapshot())
    for secret in ("MADE-UP-PASSWORD", "made-up-user", "made-up-host.invalid", URL):
        assert secret not in shown
    assert "RuntimeError" in shown
