"""Health inputs of the source fallback (A19 step 1): the tables and the pure adapter.

Every snapshot, job result, id and time here is MADE UP. The field names and error lines are the
ones the live, events, lineups and fixtures jobs and the runner write.
"""

import ast
import copy
import hashlib
import inspect
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from fanfeed.domain import errors
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceError
from fanfeed.scheduler import capability_health as module
from fanfeed.scheduler.capability_health import (
    CAPABILITY_PLANS,
    ERROR_NAME_CODES,
    SUMMARY_SHAPES,
    CapabilityHealth,
    CapabilityName,
    HealthErrorCode,
    HealthUpdate,
    JobRun,
    SourceName,
    build_capability_health,
)
from fanfeed.scheduler.due_jobs import JOB_SOURCE, JobKind
from fanfeed.scheduler.health_report import (
    EVENTS_SUMMARY_KEYS,
    LINEUPS_SUMMARY_KEYS,
    SUMMARY_KEYS,
)
from fanfeed.scheduler.jobs import JobOutcome, JobResult
from fanfeed.scheduler.source_error_codes import ERROR_CODES, error_code
from fanfeed.sources.default_adapters import register_default_adapters
from fanfeed.sources.fetch.health import HealthSnapshot
from fanfeed.sources.parsing import Capability
from fanfeed.sources.registry import AdapterRegistry
from tests.unit.conftest import FIXTURES

NOW = datetime(2026, 12, 20, 15, 0, tzinfo=UTC)
ENDS = NOW + timedelta(minutes=5)
FLASH = Source.FLASHSCORE
LIVE = CapabilityName.LIVE_STATE
EVENTS = CapabilityName.EVENTS
LINEUPS = CapabilityName.LINEUPS
CODE = HealthErrorCode


def snapshot(
    source: Source = FLASH, state: Any = "closed", ends: datetime | None = None
) -> HealthSnapshot:
    return HealthSnapshot(source, NOW, 0, 0, 0, 0, 0, None, state, ends)


def counted(requests: int, polled: int, **errors_by_code: int) -> dict[str, int]:
    """The request fields of an events or lineups summary."""
    summary = {"requests": requests, "polled": polled}
    summary.update({f"errors_{code}": errors_by_code.get(code, 0) for code in ERROR_CODES})
    return summary


def ok(summary: dict[str, int]) -> JobRun:
    return JobRun("ok", summary)


def live_ok(extra_failed: int = 0) -> JobRun:
    return ok({"requests": 1 + extra_failed, "updated": 0, "extra_failed": extra_failed})


def live_failed(error_name: str) -> JobRun:
    line = f"live poll failed: blocked ({error_name})"
    return JobRun("failed", {"requests": 1, "updated": 0}, (line,))


def build(
    run: JobRun | None,
    previous: CapabilityHealth | None = None,
    *,
    capability: CapabilityName = EVENTS,
    source: Source = FLASH,
    health_snapshot: HealthSnapshot | None = None,
    work_open: bool = True,
    now: datetime = NOW,
) -> HealthUpdate:
    return build_capability_health(
        capability=capability,
        source=source,
        previous=previous,
        snapshot=snapshot(source) if health_snapshot is None else health_snapshot,
        run=run,
        work_open=work_open,
        now=now,
    )


def earlier(**changes: Any) -> CapabilityHealth:
    """A MADE UP previous value with something in every counter field."""
    values: dict[str, Any] = {
        "consecutive_failures": 2,
        "consecutive_successes": 0,
        "last_success_at": NOW - timedelta(minutes=3),
        "last_run_at": NOW - timedelta(seconds=15),
        "last_error": CODE.TIMEOUT,
        "previous_error": CODE.EMPTY,
    }
    values.update(changes)
    return CapabilityHealth(EVENTS, FLASH, **values)


@pytest.fixture(scope="module", autouse=True)
def samples_unchanged() -> Iterator[None]:
    def hashes() -> dict[Path, str]:
        files = (path for path in FIXTURES.rglob("*") if path.is_file())
        return {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in files}

    before = hashes()
    assert before
    yield
    assert hashes() == before


# ---- the tables -------------------------------------------------------------------------------


def test_the_capability_table_uses_the_real_job_kinds_and_sources() -> None:
    assert set(CAPABILITY_PLANS) == set(CapabilityName)
    jobs = {name: plan.primary_job for name, plan in CAPABILITY_PLANS.items()}
    assert jobs == {
        LIVE: JobKind.LIVE_POLL,
        EVENTS: JobKind.EVENTS_POLL,
        LINEUPS: JobKind.LINEUPS_POLL,
        CapabilityName.RATINGS: JobKind.RATINGS_POLL,
        CapabilityName.FIXTURES: JobKind.FIXTURES_REFRESH,
    }
    for plan in CAPABILITY_PLANS.values():
        assert plan.primary_source is JOB_SOURCE.get(plan.primary_job, Source.FLASHSCORE)
        assert plan.fallback_job is None  # A19a and A19b fill it
    fallbacks = {name for name, plan in CAPABILITY_PLANS.items() if plan.fallback_source}
    assert fallbacks == {LIVE, EVENTS, LINEUPS}
    assert {CAPABILITY_PLANS[name].fallback_source for name in fallbacks} == {Source.SCORES365}
    assert SourceName is Source


class _Fetchers(AdapterRegistry):
    """Registration needs a fetcher per source; nothing is ever fetched."""

    def fetcher(self, source: Source) -> Any:
        return None


def test_the_sources_of_the_table_have_a_registered_adapter() -> None:
    registry = _Fetchers()
    register_default_adapters(registry)
    names = {EVENTS: Capability.MATCH_DETAIL}
    for name, plan in CAPABILITY_PLANS.items():
        capability = names.get(name) or Capability(name.value)
        assert plan.primary_source in registry.sources_with(capability)
        if plan.fallback_source is not None:
            assert plan.fallback_source in registry.sources_with(capability)


SOURCE_ERRORS = {
    name: value
    for name, value in vars(errors).items()
    if isinstance(value, type) and issubclass(value, SourceError) and value is not SourceError
}


def made_error(cls: type[SourceError]) -> SourceError:
    if cls is errors.SourceCoolDownError:
        return errors.SourceCoolDownError(FLASH, "made up", ENDS, 1.0)
    if cls is errors.SourceHttpStatusError:
        return errors.SourceHttpStatusError(FLASH, "made up", 404)
    return cls(FLASH, "made up")


@pytest.mark.parametrize("name", sorted(SOURCE_ERRORS))
def test_every_typed_source_error_has_the_code_the_jobs_use(name: str) -> None:
    assert ERROR_NAME_CODES[name].value == error_code(made_error(SOURCE_ERRORS[name]))
    update = build(live_failed(name), capability=LIVE)
    assert update.health.last_error == ERROR_NAME_CODES[name]
    assert update.warnings == ()


@pytest.mark.parametrize("code", ERROR_CODES)
def test_every_summary_error_count_has_its_code(code: str) -> None:
    assert ERROR_NAME_CODES[f"errors_{code}"].value == code
    assert f"errors_{code}" in EVENTS_SUMMARY_KEYS & LINEUPS_SUMMARY_KEYS


def test_the_table_names_nothing_else_and_the_codes_are_the_health_words() -> None:
    assert set(ERROR_NAME_CODES) == set(SOURCE_ERRORS) | {f"errors_{c}" for c in ERROR_CODES}
    assert {code.value for code in CODE} == {*ERROR_CODES, "none"}


def test_the_summary_fields_are_the_ones_the_jobs_write() -> None:
    public = {
        JobKind.LIVE_POLL: SUMMARY_KEYS,
        JobKind.EVENTS_POLL: EVENTS_SUMMARY_KEYS,
        JobKind.LINEUPS_POLL: LINEUPS_SUMMARY_KEYS,
        JobKind.FIXTURES_REFRESH: SUMMARY_KEYS,
    }
    for kind, shape in SUMMARY_SHAPES.items():
        for name in (shape.requests, shape.served, shape.partial):
            assert name is None or name in public[kind]


@pytest.mark.parametrize("name", ["SourceMadeUpError", "KeyError", "DatabaseUnavailableError"])
def test_an_unknown_error_name_is_other(name: str) -> None:
    update = build(live_failed(name), capability=LIVE)
    assert update.health.last_error is CODE.OTHER
    assert update.health.consecutive_failures == 1


# ---- the rules --------------------------------------------------------------------------------


def test_the_first_run_starts_from_zero() -> None:
    health = build(None).health
    assert health == CapabilityHealth(EVENTS, FLASH, work_open=True)
    assert (health.consecutive_failures, health.consecutive_successes) == (0, 0)
    assert (health.last_success_at, health.last_run_at) == (None, None)
    assert health.last_error is health.previous_error is CODE.NONE


def test_a_success() -> None:
    health = build(ok(counted(3, 3)), earlier()).health
    assert (health.consecutive_successes, health.consecutive_failures) == (1, 0)
    assert health.last_success_at == health.last_run_at == NOW
    assert (health.last_error, health.previous_error) == (CODE.NONE, CODE.TIMEOUT)


@pytest.mark.parametrize("code", ["blocked", "timeout", "changed_format", "empty", "cooldown"])
def test_an_ok_run_in_which_every_request_failed_counts_as_failed(code: str) -> None:
    before = earlier(consecutive_failures=0, consecutive_successes=4)
    health = build(ok(counted(2, 0, **{code: 2})), before).health
    assert (health.consecutive_failures, health.consecutive_successes) == (1, 0)
    assert health.last_error.value == code
    assert health.last_success_at == before.last_success_at


def test_the_dominant_type_wins_and_a_tie_takes_the_earlier_code() -> None:
    assert build(ok(counted(3, 0, blocked=1, timeout=2))).health.last_error is CODE.TIMEOUT
    assert build(ok(counted(2, 0, blocked=1, timeout=1))).health.last_error is CODE.BLOCKED


def test_a_failed_run_of_the_events_job_takes_its_counts() -> None:
    line = "events poll: every request failed (changed_format 2)"
    run = JobRun("failed", counted(2, 0, changed_format=2), (line,))
    health = build(run, earlier()).health
    assert (health.consecutive_failures, health.consecutive_successes) == (3, 0)
    assert health.last_error is CODE.CHANGED_FORMAT


def test_a_database_failure_is_a_failed_run_with_the_code_other() -> None:
    line = "events poll failed: database error (DatabaseUnavailableError)"
    update = build(JobRun("failed", counted(0, 0), (line,)), earlier())
    assert update.health.consecutive_failures == 3
    assert update.health.last_error is CODE.OTHER


@pytest.mark.parametrize(
    ("run", "code"),
    [
        (JobRun("failed", None, ("SourceTimeoutError: made up",)), CODE.TIMEOUT),
        (JobRun("failed", None, ("RuntimeError: made up",)), CODE.OTHER),
        (JobRun("timed_out", None, ("the job ran longer than the time limit",)), CODE.TIMEOUT),
    ],
)
def test_an_exception_or_time_limit_in_the_runner_is_a_failed_run(run: JobRun, code: CODE) -> None:
    update = build(run)
    assert update.health.consecutive_failures == 1
    assert update.health.last_error is code
    assert update.warnings == ()


def test_a_failed_run_without_any_detail_is_other_and_warns() -> None:
    update = build(JobRun("failed"))
    assert update.health.consecutive_failures == 1
    assert update.health.last_error is CODE.OTHER
    assert update.warnings == ("no_error_detail",)


@pytest.mark.parametrize(
    "run",
    [None, ok(counted(0, 0)), JobRun("skipped"), JobRun("cancelled")],
    ids=["no run", "no request needed", "skipped", "cancelled"],
)
@pytest.mark.parametrize("work_open", [True, False])
def test_a_run_with_no_request_changes_only_work_and_breaker(
    run: JobRun | None, work_open: bool
) -> None:
    before = earlier()
    opened = snapshot(state="open", ends=ENDS)
    update = build(run, before, health_snapshot=opened, work_open=work_open)
    expected = earlier(work_open=work_open, breaker_open=True, cooldown_ends_at=ENDS)
    assert update.health == expected
    assert update.warnings == ()


def test_a_partial_run_is_a_success_that_keeps_the_error_code() -> None:
    health = build(ok(counted(3, 1, blocked=1)), earlier()).health
    assert (health.consecutive_successes, health.consecutive_failures) == (1, 0)
    assert health.last_success_at == NOW
    assert (health.last_error, health.previous_error) == (CODE.BLOCKED, CODE.TIMEOUT)


def test_a_live_run_with_a_failed_extra_request_is_a_partial_run() -> None:
    update = build(live_ok(extra_failed=1), capability=LIVE)
    assert update.health.consecutive_successes == 1
    assert update.health.last_error is CODE.OTHER
    assert update.warnings == ()


def test_two_changed_format_failures_in_a_row_are_visible() -> None:
    run = live_failed("SourceFormatError")
    first = build(run, capability=LIVE).health
    second = build(run, first, capability=LIVE).health
    assert second.consecutive_failures == 2
    assert second.last_error is second.previous_error is CODE.CHANGED_FORMAT


@pytest.mark.parametrize(("state", "is_open"), [("open", True), ("half_open", False)])
def test_the_breaker_is_reported_as_the_snapshot_says_with_no_run(
    state: str, is_open: bool
) -> None:
    health = build(None, health_snapshot=snapshot(state=state, ends=ENDS)).health
    assert (health.breaker_open, health.cooldown_ends_at) == (is_open, ENDS)


def test_a_missing_snapshot_gives_the_defaults_and_a_warning() -> None:
    update = build_capability_health(
        capability=EVENTS,
        source=FLASH,
        previous=earlier(breaker_open=True, cooldown_ends_at=ENDS),
        snapshot=None,
        run=None,
        work_open=False,
        now=NOW,
    )
    assert (update.health.breaker_open, update.health.cooldown_ends_at) == (False, None)
    assert update.warnings == ("no_health_snapshot",)


@pytest.mark.parametrize(
    ("summary", "missing"),
    [
        (None, "requests"),
        ({"polled": 1}, "requests"),
        ({"requests": "1"}, "requests"),
        ({"requests": True}, "requests"),
        ({k: v for k, v in counted(1, 1).items() if k != "polled"}, "polled"),
    ],
)
def test_a_field_that_tells_success_from_failure_is_needed(
    summary: dict[str, Any] | None, missing: str
) -> None:
    before = earlier()
    update = build(JobRun("ok", summary), before)
    health = update.health
    assert health.consecutive_failures == before.consecutive_failures
    assert health.consecutive_successes == before.consecutive_successes
    assert health.last_success_at == before.last_success_at
    assert health.last_error is CODE.OTHER
    assert f"missing_field:{missing}" in update.warnings


def test_a_missing_error_count_is_zero_with_the_code_other() -> None:
    summary = counted(1, 1)
    del summary["errors_empty"]
    update = build(ok(summary))
    assert update.health.consecutive_successes == 1
    assert update.health.last_error is CODE.OTHER
    assert update.warnings == ("missing_field:errors_empty",)


@pytest.mark.parametrize("run", [JobRun("made up"), ok(counted(1, 0))])
def test_an_unknown_outcome_or_an_empty_result_counts_nothing(run: JobRun) -> None:
    update = build(run, earlier())
    assert update.health.consecutive_failures == 2
    assert update.health.last_error is CODE.OTHER
    assert update.warnings


def test_a_fixtures_run_needs_no_request_count() -> None:
    good = JobRun("ok", {"leagues_failed": 0})
    part = JobRun("ok", {"leagues_failed": 1}, ("ll: [fetch] SourceBlockedError: made up",))
    for run, code in ((good, CODE.NONE), (part, CODE.BLOCKED)):
        update = build(run, capability=CapabilityName.FIXTURES)
        assert update.health.consecutive_successes == 1
        assert update.health.last_error is code
        assert update.warnings == ()


def test_a_run_from_a_job_result_and_from_the_runner_snapshot_are_equal() -> None:
    result = JobResult(JobOutcome.FAILED, {"requests": 1}, ("made up",))
    entry = {"last_outcome": "failed", "last_summary": {"requests": 1}, "last_errors": ["made up"]}
    assert JobRun.from_result(result) == JobRun.from_runner_entry(entry)
    assert JobRun.from_runner_entry({"last_outcome": None}) is None
    assert JobRun.from_runner_entry({}) is None
    odd = JobRun.from_runner_entry({"last_outcome": "ok", "last_summary": 3, "last_errors": 3})
    assert odd == JobRun("ok")


def test_wrong_calls_are_errors() -> None:
    with pytest.raises(ValueError, match="timezone"):
        build(None, now=datetime(2026, 12, 20))
    with pytest.raises(ValueError, match="previous"):
        build(None, earlier(), capability=LIVE)
    with pytest.raises(ValueError, match="snapshot"):
        build(None, health_snapshot=snapshot(Source.SCORES365))


def test_the_fallback_source_has_its_own_value() -> None:
    health = build(ok(counted(1, 1)), source=Source.SCORES365).health
    assert (health.source, health.consecutive_successes) == (Source.SCORES365, 1)


# ---- a sequence -------------------------------------------------------------------------------


def test_a_sequence_of_ten_runs() -> None:
    def at(step: int) -> datetime:
        return NOW + timedelta(seconds=15 * step)

    closed = snapshot()
    opened = snapshot(state="open", ends=ENDS)
    none, timeout, blocked = CODE.NONE, CODE.TIMEOUT, CODE.BLOCKED
    fmt, cool = CODE.CHANGED_FORMAT, CODE.COOLDOWN
    # run, snapshot, failures, successes, last success step, last error, previous, breaker
    steps: list[tuple[JobRun | None, HealthSnapshot, int, int, int, CODE, CODE, bool]] = [
        (live_ok(), closed, 0, 1, 0, none, none, False),
        (live_ok(), closed, 0, 2, 1, none, none, False),
        (live_failed("SourceTimeoutError"), closed, 1, 0, 1, timeout, none, False),
        (ok({"requests": 0}), closed, 1, 0, 1, timeout, none, False),
        (live_failed("SourceFormatError"), closed, 2, 0, 1, fmt, timeout, False),
        (live_failed("SourceFormatError"), closed, 3, 0, 1, fmt, fmt, False),
        (live_failed("SourceBlockedError"), opened, 4, 0, 1, blocked, fmt, True),
        (None, opened, 4, 0, 1, blocked, fmt, True),
        (live_failed("SourceCoolDownError"), opened, 5, 0, 1, cool, blocked, True),
        (live_ok(), closed, 0, 1, 9, none, cool, False),
    ]
    health = None
    for step, (run, taken, failures, successes, success, last, previous, is_open) in enumerate(
        steps
    ):
        health = build(run, health, capability=LIVE, health_snapshot=taken, now=at(step)).health
        assert (health.consecutive_failures, health.consecutive_successes) == (
            failures,
            successes,
        ), step
        assert health.last_success_at == at(success), step
        assert (health.last_error, health.previous_error) == (last, previous), step
        assert health.breaker_open is is_open, step


# ---- purity and speed -------------------------------------------------------------------------


def test_the_inputs_are_not_changed_and_the_same_inputs_give_the_same_output() -> None:
    inputs = {
        "capability": EVENTS,
        "source": FLASH,
        "previous": earlier(),
        "snapshot": snapshot(state="open", ends=ENDS),
        "run": JobRun("ok", counted(2, 1, blocked=1), ()),
        "work_open": True,
        "now": NOW,
    }
    before = copy.deepcopy(inputs)
    first = build_capability_health(**inputs)  # type: ignore[arg-type]
    assert build_capability_health(**copy.deepcopy(inputs)) == first  # type: ignore[arg-type]
    assert inputs == before


def test_the_module_reads_no_clock_and_touches_no_network_or_file() -> None:
    tree = ast.parse(inspect.getsource(module))
    imported = {
        node.module if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    }
    assert not imported & {"time", "socket", "asyncio", "os", "pathlib", "random", "psycopg"}
    called = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    assert not called & {"utcnow", "today", "monotonic", "perf_counter"}
    assert "datetime.now" not in inspect.getsource(module)


def test_building_all_health_values_is_fast() -> None:
    run = ok(counted(12, 11, timeout=1))
    taken = {source: snapshot(source) for source in (FLASH, Source.SCORES365)}
    best = 1.0
    for _ in range(50):
        start = time.perf_counter()
        for capability in (LIVE, EVENTS, LINEUPS):
            for source, one in taken.items():
                build(run, capability=capability, source=source, health_snapshot=one)
        best = min(best, time.perf_counter() - start)
    print(f"health of 3 capabilities x 2 sources: {best * 1000:.3f} ms (best of 50)")
    assert best < 0.05  # generous on purpose: the measured time is far below 1 ms
