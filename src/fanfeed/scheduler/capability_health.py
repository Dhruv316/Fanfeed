"""Health inputs of the source fallback (A19 step 1): one value per capability and per source.

`build_capability_health` turns the previous value, the A06a `HealthSnapshot` of the source and one
finished run of the A09a job that serves the capability into a new `CapabilityHealth`. It is PURE:
no I/O, no clock read (`now` is a parameter), no change of an input. It decides nothing about
modes; A19 steps 2 and 3 do that.

THE CALLER (A19a) keeps the returned value and passes it back as `previous`. It must pass each
finished run ONCE: the same run given twice is counted twice. A run of None means "no new run".

THE RULES, by what happened:
- SUCCESS: the run is `ok`, made at least one request and at least one succeeded. Successes plus
  one, failures reset, `last_success_at` set. If some requests of the run failed (a partial run),
  their code becomes `last_error` and no failure is counted; otherwise `last_error` is `none`.
- FAILED: the outcome is `failed` or `timed_out` (the runner's job time limit), or the run is `ok`
  but every request it made failed. Failures plus one, successes reset.
- NEUTRAL: no run, outcome `skipped` or `cancelled`, or an `ok` run that needed no request. Only
  `work_open` and the breaker fields change.
- UNKNOWN SHAPE (an unknown outcome, or a field needed to tell success from failure is missing):
  counters and `last_success_at` stay, `last_error` is `other`, and a warning is returned.

THE ERROR CODE of a run: the error class named in its first error line; without one, the most
frequent `errors_<code>` count (a tie goes to the earlier code of `ERROR_CODES`); else `other`.
`previous_error` takes the old `last_error` whenever `last_error` is written.

A database error of a job is a failed run like any other and has the code `other`.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Final, Self

from fanfeed.domain.enums import Source
from fanfeed.scheduler.due_jobs import JobKind
from fanfeed.scheduler.jobs import JobResult
from fanfeed.scheduler.source_error_codes import ERROR_CODES
from fanfeed.sources.fetch.health import HealthSnapshot

# The source names are the existing ones (A06): no second spelling.
SourceName = Source


class CapabilityName(StrEnum):
    """What the fallback policy speaks about. `events` is the registry's `match_detail`."""

    LIVE_STATE = "live_state"
    EVENTS = "events"
    LINEUPS = "lineups"
    RATINGS = "ratings"
    FIXTURES = "fixtures"


@dataclass(frozen=True, slots=True)
class CapabilityPlan:
    """Who serves one capability. A None fallback source means: always the primary."""

    primary_source: SourceName
    fallback_source: SourceName | None
    primary_job: JobKind
    fallback_job: JobKind | None  # empty until A19a and A19b add the fallback jobs


# THE ONE TABLE: capability to sources and job kinds. The roles are the A19 prompt's policy (the
# registry has no primary or fallback notion).
CAPABILITY_PLANS: Final[Mapping[CapabilityName, CapabilityPlan]] = MappingProxyType(
    {
        CapabilityName.LIVE_STATE: CapabilityPlan(
            Source.FLASHSCORE, Source.SCORES365, JobKind.LIVE_POLL, None
        ),
        CapabilityName.EVENTS: CapabilityPlan(
            Source.FLASHSCORE, Source.SCORES365, JobKind.EVENTS_POLL, None
        ),
        CapabilityName.LINEUPS: CapabilityPlan(
            Source.FLASHSCORE, Source.SCORES365, JobKind.LINEUPS_POLL, None
        ),
        CapabilityName.RATINGS: CapabilityPlan(Source.RUBISCORE, None, JobKind.RATINGS_POLL, None),
        CapabilityName.FIXTURES: CapabilityPlan(
            Source.FLASHSCORE, None, JobKind.FIXTURES_REFRESH, None
        ),
    }
)


class HealthErrorCode(StrEnum):
    """A short code: the words of `source_error_codes.ERROR_CODES` and `none`."""

    BLOCKED = "blocked"
    TIMEOUT = "timeout"
    CHANGED_FORMAT = "changed_format"
    EMPTY = "empty"
    COOLDOWN = "cooldown"
    OTHER = "other"
    NONE = "none"


# THE ONE TABLE: a typed error class name (A06a) or a job summary count name to its code. A name
# that is not here is `other`.
ERROR_NAME_CODES: Final[Mapping[str, HealthErrorCode]] = MappingProxyType(
    {
        "SourceBlockedError": HealthErrorCode.BLOCKED,
        "SourceCoolDownError": HealthErrorCode.COOLDOWN,
        "SourceTimeoutError": HealthErrorCode.TIMEOUT,
        "SourceDeadlineError": HealthErrorCode.TIMEOUT,
        "SourceFormatError": HealthErrorCode.CHANGED_FORMAT,
        "SourceEmptyResultError": HealthErrorCode.EMPTY,
        "SourceUnavailableError": HealthErrorCode.OTHER,
        "SourceHttpStatusError": HealthErrorCode.OTHER,
        **{f"errors_{code}": HealthErrorCode(code) for code in ERROR_CODES},
    }
)


@dataclass(frozen=True, slots=True)
class SummaryShape:
    """Which fields of a job summary tell how its requests went. None: the job has no such one."""

    requests: str | None = "requests"
    served: str | None = None  # how many requests succeeded
    error_counts: bool = False  # has `errors_<code>` for every code
    partial: str | None = None  # a count of failed parts in an `ok` run, with no code


# A kind that is not listed (`ratings_poll`, which has no handler yet) gets the default shape.
SUMMARY_SHAPES: Final[Mapping[JobKind, SummaryShape]] = MappingProxyType(
    {
        JobKind.LIVE_POLL: SummaryShape(partial="extra_failed"),
        JobKind.EVENTS_POLL: SummaryShape(served="polled", error_counts=True),
        JobKind.LINEUPS_POLL: SummaryShape(served="polled", error_counts=True),
        # Every fixtures run makes requests and its summary does not count them.
        JobKind.FIXTURES_REFRESH: SummaryShape(requests=None, partial="leagues_failed"),
    }
)

_ERROR_NAME = re.compile(r"\b[A-Z][A-Za-z]*(?:Error|Exception)\b")


@dataclass(frozen=True, slots=True)
class JobRun:
    """One finished run, from a handler's `JobResult` or from the runner's `snapshot()`."""

    outcome: str  # ok, failed, skipped, timed_out, cancelled
    summary: Mapping[str, Any] | None = None
    errors: tuple[str, ...] = ()

    @classmethod
    def from_result(cls, result: JobResult) -> Self:
        return cls(result.outcome.value, result.summary, result.errors)

    @classmethod
    def from_runner_entry(cls, entry: Mapping[str, Any]) -> Self | None:
        """From `Runner.snapshot()["jobs"][kind]`. None when the job has not finished a run."""
        outcome = entry.get("last_outcome")
        if outcome is None:
            return None
        summary = entry.get("last_summary")
        errors = entry.get("last_errors")
        return cls(
            str(outcome),
            summary if isinstance(summary, Mapping) else None,
            tuple(str(line) for line in errors) if isinstance(errors, list | tuple) else (),
        )


@dataclass(frozen=True, slots=True)
class CapabilityHealth:
    """The health of one capability at one source. The defaults are those of "never run"."""

    capability: CapabilityName
    source: SourceName
    work_open: bool = False  # a match is in a window that needs this capability now
    consecutive_failures: int = 0
    consecutive_successes: int = 0
    last_success_at: datetime | None = None
    last_run_at: datetime | None = None  # the last run that was not neutral
    last_error: HealthErrorCode = HealthErrorCode.NONE
    previous_error: HealthErrorCode = HealthErrorCode.NONE
    breaker_open: bool = False  # half-open counts as not open
    cooldown_ends_at: datetime | None = None  # as the snapshot says, also when half-open


@dataclass(frozen=True, slots=True)
class HealthUpdate:
    """The new value and the warnings the caller may log (short fixed words, no data)."""

    health: CapabilityHealth
    warnings: tuple[str, ...] = ()


class _Verdict(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    NEUTRAL = "neutral"
    UNKNOWN = "unknown"


def _count(summary: Mapping[str, Any], name: str, warnings: list[str]) -> int | None:
    value = summary.get(name)
    if type(value) is int and value >= 0:  # not a bool
        return value
    warnings.append(f"missing_field:{name}")
    return None


def _line_code(errors: tuple[str, ...]) -> HealthErrorCode | None:
    """The code of the first error class named in the error lines, or None when none is."""
    for line in errors:
        found = _ERROR_NAME.search(line)
        if found is not None:
            return ERROR_NAME_CODES.get(found.group(), HealthErrorCode.OTHER)
    return None


def _dominant(counts: Mapping[str, int]) -> HealthErrorCode | None:
    """The most frequent code; a tie goes to the earlier one (`max` keeps the first)."""
    if not any(counts.values()):
        return None
    return ERROR_NAME_CODES[max(counts, key=lambda name: counts[name])]


def _error_counts(summary: Mapping[str, Any], warnings: list[str]) -> dict[str, int]:
    names = [f"errors_{code}" for code in ERROR_CODES]
    return {name: _count(summary, name, warnings) or 0 for name in names}


def _judge(job: JobKind, run: JobRun, warnings: list[str]) -> tuple[_Verdict, HealthErrorCode]:
    """How the run counts, and its error code (`none` when nothing failed)."""
    shape = SUMMARY_SHAPES.get(job, SummaryShape())
    summary = run.summary or {}
    if run.outcome in ("skipped", "cancelled"):
        return _Verdict.NEUTRAL, HealthErrorCode.NONE
    if run.outcome == "timed_out":
        return _Verdict.FAILED, HealthErrorCode.TIMEOUT
    if run.outcome == "failed":
        code = _line_code(run.errors)
        if code is None and shape.error_counts and summary:
            code = _dominant(_error_counts(summary, warnings))
        if code is None:
            warnings.append("no_error_detail")
        return _Verdict.FAILED, code or HealthErrorCode.OTHER
    if run.outcome != "ok":
        warnings.append("unknown_outcome")
        return _Verdict.UNKNOWN, HealthErrorCode.OTHER

    if shape.requests is not None:
        requests = _count(summary, shape.requests, warnings)
        if requests is None:
            return _Verdict.UNKNOWN, HealthErrorCode.OTHER
        if requests == 0:
            return _Verdict.NEUTRAL, HealthErrorCode.NONE
    counts = _error_counts(summary, warnings) if shape.error_counts else {}
    partial = 0 if shape.partial is None else _count(summary, shape.partial, warnings)
    code = _line_code(run.errors) or _dominant(counts)
    if shape.served is not None:
        served = _count(summary, shape.served, warnings)
        if served is None:
            return _Verdict.UNKNOWN, HealthErrorCode.OTHER
        if served == 0:
            if code is None:
                warnings.append("nothing_served_and_no_error")
                return _Verdict.UNKNOWN, HealthErrorCode.OTHER
            return _Verdict.FAILED, code
    if code is None:
        code = HealthErrorCode.OTHER if partial or warnings else HealthErrorCode.NONE
    return _Verdict.SUCCESS, code


def build_capability_health(
    *,
    capability: CapabilityName,
    source: SourceName,
    previous: CapabilityHealth | None,
    snapshot: HealthSnapshot | None,
    run: JobRun | None,
    work_open: bool,
    now: datetime,
) -> HealthUpdate:
    """The new health value. See the module text for the rules.

    Never raises for the shape of a run or a missing snapshot. A wrong call (a naive `now`, or a
    `previous` or `snapshot` of another source or capability) is a ValueError.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware (UTC)")
    old = previous if previous is not None else CapabilityHealth(capability, source)
    if (old.capability, old.source) != (capability, source):
        raise ValueError("previous belongs to another capability or source")
    if snapshot is not None and snapshot.source is not source:
        raise ValueError("the snapshot belongs to another source")

    warnings: list[str] = []
    if snapshot is None:
        warnings.append("no_health_snapshot")
    health = replace(
        old,
        work_open=work_open,
        breaker_open=snapshot is not None and snapshot.breaker_state == "open",
        cooldown_ends_at=None if snapshot is None else snapshot.cooldown_ends_at,
    )
    if run is None:
        return HealthUpdate(health, tuple(warnings))

    plan = CAPABILITY_PLANS[capability]
    job = plan.primary_job
    if source is plan.fallback_source and plan.fallback_job is not None:
        job = plan.fallback_job
    run_warnings: list[str] = []
    verdict, code = _judge(job, run, run_warnings)
    warnings += run_warnings
    if verdict is _Verdict.NEUTRAL:
        return HealthUpdate(health, tuple(warnings))

    health = replace(health, last_run_at=now, last_error=code, previous_error=old.last_error)
    if verdict is _Verdict.SUCCESS:
        health = replace(
            health,
            consecutive_successes=old.consecutive_successes + 1,
            consecutive_failures=0,
            last_success_at=now,
        )
    elif verdict is _Verdict.FAILED:
        health = replace(
            health,
            consecutive_failures=old.consecutive_failures + 1,
            consecutive_successes=0,
        )
    return HealthUpdate(health, tuple(warnings))
