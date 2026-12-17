"""Builds the `scheduler` object of `/health` from in-memory counters (A12a step 2).

No query, no I/O, no waiting on a job. Each part is read on its own: one that fails becomes
`null` and the others are still shown.

The source side is watched at the ADAPTER level, so errors of the fetch (blocked, cool-down,
timeout) and of the parser (changed format, empty) are both seen. Only a fixed word is kept.
"""

from collections.abc import Callable, Mapping
from typing import Any

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceCoolDownError,
    SourceEmptyResultError,
    SourceFormatError,
    SourceTimeoutError,
)
from fanfeed.monitoring.scheduler_report import (
    JobReport,
    JobsReport,
    SchedulerReport,
    SourceReport,
    SourcesReport,
)
from fanfeed.pipeline.load_fixtures import FixturesAccess
from fanfeed.scheduler.live_job import LiveStateSource
from fanfeed.scheduler.service_status import SchedulerStatusHolder
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord, LiveStateRecord
from fanfeed.validate.live_update_flags import LiveFlagCode

_JOB_COUNTS = ("started", "ok", "failed", "skipped_overlap", "timed_out")
# Only these summary keys are public. A key with "minute" in it is left out on purpose.
SUMMARY_KEYS = frozenset(
    {
        "inserted",
        "updated",
        "unchanged",
        "held",
        "leagues_failed",
        "requests",
        "records",
        "mapped",
        "unmapped",
        "applied",
        "no_change",
        "skipped",
        "missing_live",
        "confirmed",
        "cleared",
        "expired",
        "extra_failed",
    }
    | {f"flag_{code.value}" for code in LiveFlagCode if "minute" not in code.value}
)


def error_code(error: Exception) -> str:
    """A fixed word for an error. It never holds text of the error."""
    if isinstance(error, SourceCoolDownError):
        return "cooldown"
    if isinstance(error, SourceBlockedError):
        return "blocked"
    if isinstance(error, SourceTimeoutError):
        return "timeout"
    if isinstance(error, SourceFormatError):
        return "changed_format"
    if isinstance(error, SourceEmptyResultError):
        return "empty"
    return "other"


class SourceTelemetry:
    """The fetchers of the current source side and the last error code of each source."""

    def __init__(self) -> None:
        self._fetchers: Mapping[Source, Any] = {}
        self._errors: dict[Source, str] = {}

    def attach(self, fetchers: Mapping[Source, Any]) -> None:
        """A new runner got new fetchers: its counters and errors start from nothing."""
        self._fetchers = fetchers
        self._errors = {}

    def note_error(self, source: Source, error: Exception) -> None:
        self._errors[source] = error_code(error)

    def report(self, source: Source) -> SourceReport | None:
        try:
            last_error = self._errors.get(source)
            fetcher = self._fetchers.get(source)
            if fetcher is None:
                return SourceReport(last_error=last_error)
            health = fetcher.snapshot()
            return SourceReport(
                ok=health.ok_count,
                blocked=health.blocked_count,
                failed=health.failed_count,
                retried=health.retried_count,
                consecutive_failures=health.consecutive_failures,
                last_success_at=health.last_success_at,
                breaker=health.breaker_state,
                cooldown_ends_at=health.cooldown_ends_at,
                last_error=last_error,
            )
        except Exception:  # /health must answer whatever a counter does
            return None


class RecordingLiveSource:
    """The live adapter, noting the code of every error. The error passes unchanged."""

    def __init__(self, inner: LiveStateSource, telemetry: SourceTelemetry) -> None:
        self._inner = inner
        self._telemetry = telemetry

    @property
    def source(self) -> Source:
        return self._inner.source

    async def fetch_live_state(self, day_offset: int | str = 0) -> ParseResult[LiveStateRecord]:
        try:
            return await self._inner.fetch_live_state(day_offset=day_offset)
        except Exception as error:
            self._telemetry.note_error(self.source, error)
            raise


class _RecordingFixtures:
    def __init__(self, inner: Any, source: Source, telemetry: SourceTelemetry) -> None:
        self._inner = inner
        self._source = source
        self._telemetry = telemetry

    @property
    def source(self) -> Source:
        return self._source

    async def fetch_fixtures(self, league_key: str | None = None) -> ParseResult[FixtureRecord]:
        try:
            result: ParseResult[FixtureRecord] = await self._inner.fetch_fixtures(league_key)
        except Exception as error:
            self._telemetry.note_error(self._source, error)
            raise
        return result


class RecordingFixturesAccess:
    """The fixtures access, noting the code of every error of its adapters."""

    def __init__(self, inner: FixturesAccess, telemetry: SourceTelemetry) -> None:
        self._inner = inner
        self._telemetry = telemetry

    def fixtures(self, source: Source) -> _RecordingFixtures:
        return _RecordingFixtures(self._inner.fixtures(source), source, self._telemetry)

    async def aclose(self) -> None:
        await self._inner.aclose()


def _job(data: Mapping[str, Any]) -> JobReport:
    summary = data["last_summary"] or {}
    return JobReport(
        **{name: data[name] for name in _JOB_COUNTS},
        last_outcome=data["last_outcome"],
        last_run_at=data["last_finished_at"],
        summary={
            key: value
            for key, value in summary.items()
            if key in SUMMARY_KEYS and isinstance(value, int)
        },
    )


def _read[T](reader: Callable[[], T]) -> T | None:
    try:
        return reader()
    except Exception:  # an unreadable part is shown as null
        return None


def build_scheduler_report(
    *, enabled: bool, status: SchedulerStatusHolder, telemetry: SourceTelemetry
) -> SchedulerReport:
    """One reading. Never raises for a counter that cannot be read."""
    current = _read(status.read)
    snapshot: Mapping[str, Any] | None
    try:
        snapshot = status.runner_snapshot()
        readable = True
    except Exception:
        snapshot, readable = None, False
    windows: int | None = 0 if readable else None
    live: int | None = 0 if readable else None
    jobs: JobsReport | None = JobsReport() if readable else None
    if snapshot is not None:
        data = snapshot
        windows = _read(lambda: int(data["windows_open"]))
        live = _read(lambda: int(data["live_matches"]))
        jobs = _read(
            lambda: JobsReport(
                fixtures_refresh=_job(data["jobs"]["fixtures_refresh"]),
                live_poll=_job(data["jobs"]["live_poll"]),
            )
        )
    return SchedulerReport(
        enabled=enabled,
        state=None if current is None else current.state.value,
        restarts=None if current is None else current.restarts,
        last_tick_at=None if current is None else _read(lambda: status.read().last_tick_at),
        windows_open=windows,
        live_matches=live,
        jobs=jobs,
        sources=SourcesReport(**{source.value: telemetry.report(source) for source in Source}),
    )
