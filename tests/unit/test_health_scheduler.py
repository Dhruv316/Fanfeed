"""The `scheduler` object of `/health` (A12a step 2). Every value here is MADE UP."""

import asyncio
import json
import time
from typing import Any

import pytest

from fanfeed.api import create_app
from fanfeed.config.runner import load_runner_settings
from fanfeed.config.service import load_wiring_config
from fanfeed.config.settings import Settings
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceCoolDownError,
    SourceEmptyResultError,
    SourceFormatError,
    SourceTimeoutError,
)
from fanfeed.monitoring.scheduler_report import SchedulerReport
from fanfeed.scheduler.due_jobs import JobKind
from fanfeed.scheduler.health_report import (
    RecordingFixturesAccess,
    RecordingLiveSource,
    SourceTelemetry,
    build_scheduler_report,
)
from fanfeed.scheduler.jobs import JobContext, JobOutcome, JobResult
from fanfeed.scheduler.service_status import SchedulerState, SchedulerStatusHolder
from fanfeed.service import build_app
from fanfeed.sources.fetch.health import SourceHealth
from tests.fakes.runner_fakes import START, RecordingHandler, made_up_match, make_runner
from tests.fakes.service_fakes import asgi_get

TOP = {
    "enabled",
    "state",
    "restarts",
    "last_tick_at",
    "windows_open",
    "live_matches",
    "jobs",
    "sources",
}
JOB = {
    "started",
    "ok",
    "failed",
    "skipped_overlap",
    "timed_out",
    "last_outcome",
    "last_run_at",
    "summary",
}
SOURCE = {
    "ok",
    "blocked",
    "failed",
    "retried",
    "consecutive_failures",
    "last_success_at",
    "breaker",
    "cooldown_ends_at",
    "last_error",
}
SECRETS = (
    "made-up-password",
    "https://made-up.invalid/feed",
    "postgresql://",
    "Made Up United",
    "<html>body",
)
LEAK = " ".join(SECRETS)
MAX_BYTES = 3000


def job_data(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "started": 0,
        "ok": 0,
        "failed": 0,
        "skipped_overlap": 0,
        "timed_out": 0,
        "last_outcome": None,
        "last_finished_at": None,
        "last_summary": None,
        "last_errors": [],
    }
    return data | changes


class SnapshotRunner:
    def __init__(self) -> None:
        self.fail = False
        self.live: dict[str, Any] = job_data()
        self.refresh: dict[str, Any] = job_data()

    def snapshot(self) -> dict[str, Any]:
        if self.fail:
            raise RuntimeError(LEAK)
        return {
            "windows_open": 2,
            "live_matches": 1,
            "jobs": {"fixtures_refresh": self.refresh, "live_poll": self.live},
        }


class HealthFetcher:
    def __init__(self, source: Source) -> None:
        self.health = SourceHealth(source, utc_now=lambda: START)

    def snapshot(self) -> Any:
        return self.health.snapshot()


def make(
    state: SchedulerState = SchedulerState.RUNNING,
) -> tuple[SchedulerStatusHolder, SourceTelemetry, SnapshotRunner]:
    status = SchedulerStatusHolder(state)
    runner = SnapshotRunner()
    status.watch_runner(runner)
    return status, SourceTelemetry(), runner


def report(status: SchedulerStatusHolder, telemetry: SourceTelemetry) -> SchedulerReport:
    return build_scheduler_report(enabled=True, status=status, telemetry=telemetry)


def app_for(status: SchedulerStatusHolder, telemetry: SourceTelemetry, **options: Any) -> Any:
    return create_app(Settings(), scheduler_reader=lambda: report(status, telemetry), **options)


def assert_shape(scheduler: dict[str, Any]) -> None:
    assert set(scheduler) == TOP
    assert set(scheduler["jobs"]) == {"fixtures_refresh", "live_poll"}
    for job in scheduler["jobs"].values():
        assert set(job) == JOB
    assert set(scheduler["sources"]) == {source.value for source in Source}
    for source in scheduler["sources"].values():
        assert set(source) == SOURCE


async def test_disabled_service_shows_the_object_with_zeros() -> None:
    app = build_app(Settings(), load_wiring_config("local", {}))
    status, body = await asgi_get(app)
    scheduler = body["scheduler"]
    assert status == 200
    assert_shape(scheduler)
    assert (scheduler["enabled"], scheduler["state"]) == (False, "disabled")
    assert scheduler["jobs"]["live_poll"]["started"] == 0
    assert scheduler["sources"]["flashscore"]["ok"] == 0


async def test_enabled_without_database_is_not_configured() -> None:
    config = load_wiring_config("local", {"FANFEED_SCHEDULER_ENABLED": "true"})
    _status, body = await asgi_get(build_app(Settings(database_url=None), config))
    assert body["scheduler"]["enabled"] is True
    assert body["scheduler"]["state"] == "not_configured"


@pytest.mark.parametrize("state", list(SchedulerState))
async def test_each_state_is_shown(state: SchedulerState) -> None:
    status, telemetry, _runner = make(state)
    status.count_restart()
    status.watch_ticks(lambda: START)
    _code, body = await asgi_get(app_for(status, telemetry))
    scheduler = body["scheduler"]
    assert scheduler["state"] == state.value
    assert scheduler["restarts"] == 1
    assert scheduler["last_tick_at"].startswith("2026-12-12T14:00")


def test_job_counts_and_safe_summary() -> None:
    status, telemetry, runner = make()
    runner.live = job_data(
        started=5,
        ok=2,
        failed=2,
        skipped_overlap=3,
        timed_out=1,
        last_outcome="timed_out",
        last_finished_at=START.isoformat(),
        last_summary={
            "updated": 4,
            "flag_unmapped_match": 1,
            "flag_minute_unavailable": 9,
            "Made_Up_United": 1,
            "league_x": "ok",
        },
    )
    job = report(status, telemetry).model_dump()["jobs"]["live_poll"]
    assert (job["started"], job["ok"], job["failed"]) == (5, 2, 2)
    assert (job["skipped_overlap"], job["timed_out"]) == (3, 1)
    assert job["summary"] == {"updated": 4, "flag_unmapped_match": 1}


def test_source_counts_follow_the_health_snapshot() -> None:
    status, telemetry, _runner = make()
    fetcher = HealthFetcher(Source.FLASHSCORE)
    telemetry.attach({Source.FLASHSCORE: fetcher})
    fetcher.health.record_ok()
    fetcher.health.record_retry()
    fetcher.health.record_blocked()
    fetcher.health.record_failed()
    found = report(status, telemetry).sources
    assert found is not None and found.flashscore is not None
    assert (found.flashscore.ok, found.flashscore.blocked, found.flashscore.failed) == (1, 1, 1)
    assert (found.flashscore.retried, found.flashscore.consecutive_failures) == (1, 2)
    assert found.flashscore.last_success_at == START


ERRORS = [
    (SourceBlockedError(Source.FLASHSCORE, LEAK), "blocked"),
    (SourceTimeoutError(Source.FLASHSCORE, LEAK), "timeout"),
    (SourceFormatError(Source.FLASHSCORE, LEAK), "changed_format"),
    (SourceEmptyResultError(Source.FLASHSCORE, LEAK), "empty"),
    (SourceCoolDownError(Source.FLASHSCORE, LEAK, START, 5.0), "cooldown"),
    (RuntimeError(LEAK), "other"),
]


@pytest.mark.parametrize(("error", "code"), ERRORS)
async def test_error_is_a_code_and_nothing_leaks(error: Exception, code: str) -> None:
    status, telemetry, runner = make()

    class Failing:
        source = Source.FLASHSCORE

        async def fetch_live_state(self, day_offset: int | str = 0) -> Any:
            raise error

    with pytest.raises(type(error)):
        await RecordingLiveSource(Failing(), telemetry).fetch_live_state()
    runner.live = job_data(last_errors=[LEAK], last_summary={"updated": 0, "note": LEAK})
    app = create_app(
        Settings(database_url=f"postgresql://u:{SECRETS[0]}@made-up.invalid/db"),
        scheduler_reader=lambda: report(status, telemetry),
    )
    _status, body = await asgi_get(app)
    assert body["scheduler"]["sources"]["flashscore"]["last_error"] == code
    text = json.dumps(body)
    for secret in (*SECRETS, "made-up.invalid"):
        assert secret not in text

    def keys(value: Any) -> list[str]:
        if not isinstance(value, dict):
            return []
        return [*value, *(key for item in value.values() for key in keys(item))]

    assert not [key for key in keys(body) if "minute" in key]


async def test_failed_counter_reads_show_null_and_still_answer_200() -> None:
    status, telemetry, runner = make()
    runner.fail = True

    class Broken:
        def snapshot(self) -> Any:
            raise RuntimeError(LEAK)

    telemetry.attach({Source.FLASHSCORE: Broken()})
    code, body = await asgi_get(app_for(status, telemetry))
    scheduler = body["scheduler"]
    assert code == 200
    assert scheduler["jobs"] is None and scheduler["windows_open"] is None
    assert scheduler["sources"]["flashscore"] is None
    assert scheduler["sources"]["rubiscore"] is not None
    assert scheduler["state"] == "running"


async def test_a_reader_that_raises_and_a_down_database_still_answer_200() -> None:
    def reader() -> SchedulerReport:
        raise RuntimeError(LEAK)

    async def probe() -> None:
        raise RuntimeError("made-up outage")

    app = create_app(Settings(), scheduler_reader=reader, database_probe=probe)
    code, body = await asgi_get(app)
    assert code == 200
    assert body["database"]["status"] == "unavailable"
    assert set(body["scheduler"]) == TOP
    assert body["scheduler"]["state"] is None


async def test_no_extra_query_small_and_quick() -> None:
    calls: list[int] = []

    async def probe() -> None:
        calls.append(1)

    status, telemetry, _runner = make()
    app = app_for(status, telemetry, database_probe=probe)
    started = time.perf_counter()
    bodies = [(await asgi_get(app))[1] for _ in range(20)]
    assert time.perf_counter() - started < 5.0
    assert len(calls) == 1
    assert len(json.dumps(bodies[0], separators=(",", ":"))) < MAX_BYTES


async def test_real_runner_counts_ok_failed_overlap_and_timeout() -> None:
    gate = asyncio.Event()

    async def behave(context: JobContext) -> JobResult:
        await gate.wait()
        return JobResult(JobOutcome.FAILED, {"updated": 0})

    built = make_runner(
        {JobKind.LIVE_POLL: RecordingHandler(behave)},
        matches=[made_up_match("made-up-1")],
        runner_settings=load_runner_settings({}).model_copy(update={"job_timeout_seconds": 0.05}),
    )
    runner = built.runner
    status = SchedulerStatusHolder(SchedulerState.RUNNING)
    status.watch_runner(runner)
    await runner.start()
    for _ in range(10):
        await runner.tick()
        built.clock.advance(10)
    await asyncio.sleep(0.2)  # the first run hits the time limit
    gate.set()
    for _ in range(3):
        await runner.tick()
        built.clock.advance(30)
        await asyncio.sleep(0.01)
    jobs = report(status, SourceTelemetry()).jobs
    await runner.shutdown()
    assert jobs is not None
    assert jobs.live_poll.skipped_overlap >= 1
    assert jobs.live_poll.timed_out == 1
    assert jobs.live_poll.failed >= 2


async def test_a_fixtures_error_is_recorded_for_its_source() -> None:
    class Provider:
        async def fetch_fixtures(self, league_key: str | None = None) -> Any:
            raise SourceFormatError(Source.FLASHSCORE, LEAK)

    class Access:
        def fixtures(self, source: Source) -> Any:
            return Provider()

        async def aclose(self) -> None:
            return None

    telemetry = SourceTelemetry()
    access = RecordingFixturesAccess(Access(), telemetry)
    with pytest.raises(SourceFormatError):
        await access.fixtures(Source.FLASHSCORE).fetch_fixtures("made-up")
    found = telemetry.report(Source.FLASHSCORE)
    assert found is not None and found.last_error == "changed_format"
