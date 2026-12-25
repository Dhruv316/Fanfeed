"""Builds the `scheduler` object of `/health` from in-memory counters (A12a step 2).

No query, no I/O, no waiting on a job. Each part is read on its own: one that fails becomes
`null` and the others are still shown.

The source side is watched at the ADAPTER level, so errors of the fetch (blocked, cool-down,
timeout) and of the parser (changed format, empty) are both seen. Only a fixed word is kept.
"""

from collections.abc import Callable, Mapping
from datetime import date
from typing import Any

from fanfeed.domain.enums import Source
from fanfeed.matching.match_link_flags import LinkFlagCode
from fanfeed.monitoring.scheduler_report import (
    JobReport,
    JobsReport,
    SchedulerReport,
    SourceReport,
    SourcesReport,
)
from fanfeed.pipeline.link_fixtures_command import LEAGUE_KEYS
from fanfeed.pipeline.links_job import LinkSource
from fanfeed.pipeline.load_fixtures import FixturesAccess
from fanfeed.scheduler.events_job import EventsSource
from fanfeed.scheduler.lineups_job import LineupsSource
from fanfeed.scheduler.live_job import LiveStateSource
from fanfeed.scheduler.service_status import SchedulerStatusHolder
from fanfeed.scheduler.source_error_codes import ERROR_CODES, error_code
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import (
    EventRecord,
    FixtureRecord,
    LineupEntryRecord,
    LiveStateRecord,
    SourceMatchRef,
)
from fanfeed.validate.event_update_flags import EventFlagCode
from fanfeed.validate.lineup_update_flags import LineupFlagCode
from fanfeed.validate.live_update_flags import LiveFlagCode

_JOB_COUNTS = ("started", "ok", "failed", "skipped_overlap", "timed_out")
# The public summary keys of the events poll (A14d step 3): counts and flag codes only.
EVENTS_SUMMARY_KEYS = frozenset(
    {
        "due",
        "polled",
        "requests",
        "skipped_cap",
        "skipped_budget",
        "skipped_error",
        "inserted",
        "updated",
        "voided",
        "reinstated",
        "unchanged",
        "not_found",
        "no_change",
        "held",
        "write_transactions",
        "errors_blocked",
        "errors_timeout",
        "errors_changed_format",
        "errors_empty",
        "errors_cooldown",
        "errors_other",
        "mismatch_counted",
        "mismatch_in_problem",
        "flag_goals_vs_score_problem",
    }
    | {f"flag_{code.value}" for code in EventFlagCode}
)
# The public summary keys of the lineups poll (A14b): counts and flag codes only.
LINEUPS_SUMMARY_KEYS = frozenset(
    {
        "in_window",
        "polled",
        "requests",
        "skipped_cap",
        "skipped_budget",
        "skipped_throttled",
        "skipped_error",
        "availability_official",
        "availability_predicted",
        "availability_absent",
        "inserted",
        "updated",
        "removed",
        "unchanged",
        "held",
        "not_found",
        "write_transactions",
        "errors_blocked",
        "errors_timeout",
        "errors_changed_format",
        "errors_empty",
        "errors_cooldown",
        "errors_other",
        "flag_lineup_outcome_conflict",
        "flag_no_source_id",
    }
    | {f"flag_{code.value}" for code in LineupFlagCode}
)
# The public summary keys of the link job (A18b step 3): `<league>.<name>` and the run totals.
_LINK_FLAGS = tuple(code.value for code in LinkFlagCode)
_LINK_TOTALS = ("games_read", "linked_new", "already_linked", "conflicts")
_LINK_LEAGUE_NAMES = (
    *_LINK_TOTALS,
    "skipped",
    "coverage_matches",
    "coverage_linked",
    "coverage_unknown_team",
    "coverage_percent",
    "stored_during_run",
    "write_conflicts",
    "skipped_error",
    *(f"flag_{code}" for code in _LINK_FLAGS),
    *(f"errors_{code}" for code in ERROR_CODES),
)
LINKS_SUMMARY_KEYS = frozenset(
    {f"{league}.{name}" for league in LEAGUE_KEYS for name in _LINK_LEAGUE_NAMES}
    | {f"total.{name}" for name in _LINK_TOTALS}
    | {f"total.skipped_{code}" for code in _LINK_FLAGS}
)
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
    | EVENTS_SUMMARY_KEYS
    | LINEUPS_SUMMARY_KEYS
    | LINKS_SUMMARY_KEYS
)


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


class RecordingEventsSource:
    """The events adapter, noting the code of every error. The error passes unchanged."""

    def __init__(self, inner: EventsSource, telemetry: SourceTelemetry) -> None:
        self._inner = inner
        self._telemetry = telemetry

    @property
    def source(self) -> Source:
        return self._inner.source

    async def fetch_events(
        self,
        match: SourceMatchRef,
        home_team_name: str | None = None,
        away_team_name: str | None = None,
    ) -> ParseResult[EventRecord]:
        try:
            return await self._inner.fetch_events(match, home_team_name, away_team_name)
        except Exception as error:
            self._telemetry.note_error(self.source, error)
            raise


class RecordingLineupsSource:
    """The lineups adapter, noting the code of every error. The error passes unchanged."""

    def __init__(self, inner: LineupsSource, telemetry: SourceTelemetry) -> None:
        self._inner = inner
        self._telemetry = telemetry

    @property
    def source(self) -> Source:
        return self._inner.source

    async def fetch_lineups(
        self,
        match: SourceMatchRef,
        home_team_name: str | None = None,
        away_team_name: str | None = None,
    ) -> ParseResult[LineupEntryRecord]:
        try:
            return await self._inner.fetch_lineups(match, home_team_name, away_team_name)
        except Exception as error:
            self._telemetry.note_error(self.source, error)
            raise


class RecordingLinkSource:
    """The 365Scores day list adapter of the link job, noting the code of every error."""

    def __init__(self, inner: LinkSource, telemetry: SourceTelemetry) -> None:
        self._inner = inner
        self._telemetry = telemetry

    @property
    def source(self) -> Source:
        return self._inner.source

    async def fetch_fixtures(
        self, league_key: str | None = None, day: date | str | None = None
    ) -> ParseResult[FixtureRecord]:
        try:
            return await self._inner.fetch_fixtures(league_key, day)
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


def _events_job(data: Mapping[str, Any]) -> JobReport | None:
    """The events poll, listed only while it has a handler (a kind without one is not listed)."""
    entry = data["jobs"].get("events_poll")
    if entry is None or not entry.get("handler", False):
        return None
    return _job(entry)


def _lineups_job(data: Mapping[str, Any]) -> JobReport | None:
    """The lineups poll, listed only while it has a handler."""
    entry = data["jobs"].get("lineups_poll")
    if entry is None or not entry.get("handler", False):
        return None
    return _job(entry)


def _links_job(data: Mapping[str, Any]) -> JobReport | None:
    """The link job, listed only while it has a handler."""
    entry = data["jobs"].get("links_refresh")
    if entry is None or not entry.get("handler", False):
        return None
    return _job(entry)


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
                events_poll=_events_job(data),
                lineups_poll=_lineups_job(data),
                links_refresh=_links_job(data),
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
