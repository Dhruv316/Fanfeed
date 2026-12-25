"""The `scheduler` object of `/health` (A12a step 2): the typed shape, and nothing else.

THE ENDPOINT IS PUBLIC. Only counts, times, fixed words and flag codes belong here: never a
name, a URL, a message, a secret or a minute. Every model forbids extra fields.
`null` means "this part could not be read"; `/health` still answers 200.
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, SerializerFunctionWrapHandler, model_serializer


class _Part(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class JobReport(_Part):
    """One job kind, counted since the current (or last) runner started."""

    started: int = 0
    ok: int = 0
    failed: int = 0  # includes timed_out
    skipped_overlap: int = 0
    timed_out: int = 0
    last_outcome: str | None = None
    last_run_at: datetime | None = None  # when the last run finished
    summary: dict[str, int] = {}  # counts and flag codes of the last run


class JobsReport(_Part):
    """The job kinds that have a handler. `events_poll` (A14d step 3), `lineups_poll` (A14b) and
    `links_refresh` (A18b) are listed only while registered, else left out of the JSON."""

    fixtures_refresh: JobReport = JobReport()
    live_poll: JobReport = JobReport()
    events_poll: JobReport | None = None
    lineups_poll: JobReport | None = None
    links_refresh: JobReport | None = None

    @model_serializer(mode="wrap")
    def _leave_out_a_missing_job(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        for name in ("events_poll", "lineups_poll", "links_refresh"):
            if getattr(self, name) is None:
                data.pop(name, None)
        return data


class SourceReport(_Part):
    """One source: the A06a health snapshot plus the code of the last error."""

    ok: int = 0
    blocked: int = 0
    failed: int = 0
    retried: int = 0
    consecutive_failures: int = 0
    last_success_at: datetime | None = None
    breaker: str = "closed"
    cooldown_ends_at: datetime | None = None
    last_error: str | None = None  # blocked, timeout, changed_format, empty, cooldown, other


class SourcesReport(_Part):
    flashscore: SourceReport | None = SourceReport()
    rubiscore: SourceReport | None = SourceReport()
    scores365: SourceReport | None = SourceReport()


class SchedulerReport(_Part):
    enabled: bool | None = False
    state: str | None = "disabled"
    restarts: int | None = 0
    last_tick_at: datetime | None = None
    windows_open: int | None = 0
    live_matches: int | None = 0
    jobs: JobsReport | None = JobsReport()
    sources: SourcesReport | None = SourcesReport()


UNAVAILABLE = SchedulerReport(
    enabled=None,
    state=None,
    restarts=None,
    windows_open=None,
    live_matches=None,
    jobs=None,
    sources=None,
)
