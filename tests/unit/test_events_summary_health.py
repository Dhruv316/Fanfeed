"""Events poll, A14d step 3: the SUMMARY, the LOG LINE and `/health`. Offline, on made-up fakes.

The events are the 22 real events of Atletico Madrid v Betis; every error, id, time and changing
sequence is MADE UP. Names, URLs and a secret are planted in errors and must never come out.
"""

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from fanfeed.api import create_app
from fanfeed.config.events_poll import EventsPollSettings
from fanfeed.config.settings import Settings
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    DatabaseQueryError,
    SourceBlockedError,
    SourceFormatError,
    SourceTimeoutError,
)
from fanfeed.scheduler.due_jobs import JobKind
from fanfeed.scheduler.health_report import (
    EVENTS_SUMMARY_KEYS,
    SourceTelemetry,
    build_scheduler_report,
)
from fanfeed.scheduler.jobs import MAX_SUMMARY_ITEMS, JobResult
from fanfeed.scheduler.service_status import SchedulerState, SchedulerStatusHolder
from fanfeed.sources.records import EventRecord
from tests.fakes.events_poll_fakes import MadeUpMatch
from tests.fakes.events_rig import Rig, goal_indexes, load_real_events, made_up_goal, number
from tests.fakes.runner_fakes import made_up_match, make_runner
from tests.fakes.service_fakes import asgi_get
from tests.unit.conftest import FIXTURES

SECRET = "SECRETTOKEN-8f3a"
URL = "https://made-up.invalid/pq_graphql?eventId=fs-02"
FORBIDDEN = (
    SECRET,
    "http",
    "invalid",
    "Atl. Madrid",
    "Betis",
    "Grimaldo",
    "Made Up Player",
    "made-up-m0",
    "fs-0",
    "postgresql",
)
STEP2_FIELDS = [
    "due",
    "polled",
    "requests",
    "skipped_cap",
    "skipped_budget",
    "inserted",
    "updated",
    "voided",
    "reinstated",
    "unchanged",
    "not_found",
    "no_change",
    "held",
    "write_transactions",
]
ERROR_WORDS = ("blocked", "timeout", "changed_format", "empty", "cooldown", "other")
ERROR_FIELDS = [f"errors_{word}" for word in ERROR_WORDS]


def _tree(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture(autouse=True)
def _samples_stay_unchanged():  # type: ignore[no-untyped-def]
    before = _tree(FIXTURES)
    yield
    assert _tree(FIXTURES) == before, "a real sample file changed"


@pytest.fixture(scope="module")
def real_events() -> list[EventRecord]:
    return load_real_events()


def evil(error: Exception) -> Exception:
    return error


def text_of(result: JobResult) -> str:
    return json.dumps(dict(result.summary)) + " ".join(result.errors)


def leaked(text: str) -> list[str]:
    return [word for word in FORBIDDEN if word in text]


# --- the summary ----------------------------------------------------------------------------------


async def test_the_new_summary_fields_are_present_with_the_right_counts(
    real_events: list[EventRecord],
) -> None:
    matches = [MadeUpMatch(i) for i in range(1, 7)]
    rig = Rig(matches, real_events, cap=5)
    rig.adapter.answers("fs-02", SourceTimeoutError(Source.FLASHSCORE, f"{SECRET} {URL}"))
    rig.adapter.answers("fs-04", RuntimeError("made up bug Atl. Madrid"))
    result = await rig.run()
    summary = result.summary
    for name in [*STEP2_FIELDS, *ERROR_FIELDS, "mismatch_counted", "mismatch_in_problem"]:
        assert name in summary, name
    assert (number(result, "due"), number(result, "skipped_cap")) == (6, 1)
    assert (number(result, "requests"), number(result, "polled")) == (5, 3)
    assert number(result, "errors_timeout") == 1 and number(result, "errors_other") == 1
    assert sum(number(result, name) for name in ERROR_FIELDS) == 2
    assert number(result, "skipped_error") == 0 and number(result, "skipped_budget") == 0
    assert number(result, "inserted") == 66 and number(result, "write_transactions") == 1
    assert (number(result, "mismatch_counted"), number(result, "mismatch_in_problem")) == (0, 0)


async def test_every_summary_key_is_public_and_fits_the_size_limit(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2)], real_events)
    await rig.run()
    goal = goal_indexes(real_events)[0]
    rig.adapter.answer_all([r for i, r in enumerate(real_events) if i != goal])  # MADE UP
    result = await rig.run()
    assert set(result.summary) <= EVENTS_SUMMARY_KEYS
    assert number(result, "flag_event_vanished") == 2
    assert len(EVENTS_SUMMARY_KEYS) <= MAX_SUMMARY_ITEMS
    assert all(isinstance(value, int) for value in result.summary.values())


async def test_the_summary_and_the_errors_hold_no_name_body_url_or_secret(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(i) for i in range(1, 6)], real_events)
    rig.adapter.answers("fs-01", SourceTimeoutError(Source.FLASHSCORE, f"{SECRET} {URL}"))
    rig.adapter.answers("fs-02", SourceFormatError(Source.FLASHSCORE, f"{URL} Betis Grimaldo"))
    rig.adapter.answers("fs-03", RuntimeError(f"{SECRET} Atl. Madrid postgresql://x"))
    rig.adapter.answers("fs-04", SourceBlockedError(Source.FLASHSCORE, f"{SECRET} {URL}", 403))
    first = await rig.run()
    assert leaked(text_of(first)) == []
    rig.flaky.fail_write = DatabaseQueryError(f"{SECRET} postgresql://user:pw@host/db")
    rig.adapter.answer_all(real_events)
    second = await rig.run()
    assert leaked(text_of(second)) == []


# --- the log line ---------------------------------------------------------------------------------


async def test_nothing_extra_is_logged_for_a_run_that_changed_nothing(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2)], real_events)
    await rig.run()
    with capture_logs() as logs:
        quiet = await rig.run()
        again = await rig.run()
    assert number(quiet, "no_change") > 0 and number(quiet, "inserted") == 0
    assert number(again, "inserted") == 0
    assert logs == []


async def test_one_line_when_events_were_written(real_events: list[EventRecord]) -> None:
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2)], real_events)
    with capture_logs() as logs:
        await rig.run()
    assert len(logs) == 1
    line = logs[0]
    assert (line["event"], line["inserted"], line["match_ids"]) == (
        "events_poll_activity",
        44,
        ["made-up-m01", "made-up-m02"],
    )


async def test_one_line_when_a_change_is_held_a_flag_is_raised_and_a_goal_is_voided(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1)], real_events)
    await rig.run()
    goal = goal_indexes(real_events)[0]
    rig.adapter.answer_all([r for i, r in enumerate(real_events) if i != goal])  # MADE UP
    with capture_logs() as logs:
        held = await rig.run()
        voided = await rig.run()
    assert number(held, "held") == 1 and number(voided, "voided") == 1
    assert len(logs) == 2
    assert logs[0]["held"] == 1 and logs[0]["flags"] == ["event_vanished"]
    assert logs[1]["voided"] == 1


async def test_one_line_on_an_error_with_only_codes_and_ids(real_events: list[EventRecord]) -> None:
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2)], real_events)
    await rig.run()
    rig.adapter.answers("fs-02", SourceBlockedError(Source.FLASHSCORE, f"{SECRET} {URL}", 429))
    with capture_logs() as logs:
        await rig.run()
    assert len(logs) == 1
    assert logs[0]["errors"] == {"blocked": 1} and logs[0]["match_ids"] == ["made-up-m02"]
    assert logs[0]["skipped_error"] == 0


async def test_one_line_when_a_mismatch_is_reported_and_no_line_while_it_goes_on(
    real_events: list[EventRecord],
) -> None:
    match = MadeUpMatch(1)
    rig = Rig([match], real_events)
    await rig.run()
    match.away_score = 7  # MADE UP
    with capture_logs() as logs:
        for _ in range(5):
            await rig.run()
    assert len(logs) == 1 and logs[0]["mismatch_problem_match_ids"] == ["made-up-m01"]


async def test_a_database_error_and_every_line_of_a_busy_run_hold_no_secret(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(i) for i in range(1, 5)], real_events)
    rig.adapter.answers("fs-01", SourceTimeoutError(Source.FLASHSCORE, f"{SECRET} {URL}"))
    rig.adapter.answers("fs-02", RuntimeError(f"{SECRET} Betis Atl. Madrid"))
    rig.adapter.answers("fs-03", [*real_events, made_up_goal(real_events)])
    with capture_logs() as logs:
        await rig.run()
        rig.flaky.fail_write = DatabaseQueryError(f"{SECRET} postgresql://u:p@h/d")
        await rig.run()
    assert logs, "the first run wrote and hit errors"
    assert leaked(json.dumps(logs, default=str).replace('"made-up-m0', '"')) == []


# --- /health ---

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


def health_app(setup: Any) -> Any:
    status = SchedulerStatusHolder(SchedulerState.RUNNING)
    status.watch_runner(setup.runner)
    telemetry = SourceTelemetry()
    return create_app(
        Settings(),
        scheduler_reader=lambda: build_scheduler_report(
            enabled=True, status=status, telemetry=telemetry
        ),
    )


def events_runner(rig: Rig) -> Any:
    from tests.fakes.runner_fakes import FixedRandom

    return make_runner(
        {JobKind.EVENTS_POLL: rig.handler},
        matches=[made_up_match("m1")],
        rng=FixedRandom(0.0),
        events_settings=EventsPollSettings(),
    )


async def test_events_poll_appears_in_health_after_a_run_with_its_counts_and_outcome(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2)], real_events)
    setup = events_runner(rig)
    await setup.runner.run_once()
    code, body = await asgi_get(health_app(setup))
    assert code == 200
    jobs = body["scheduler"]["jobs"]
    assert set(jobs) == {"fixtures_refresh", "live_poll", "events_poll"}
    for job in jobs.values():
        assert set(job) == JOB
    events = jobs["events_poll"]
    assert (events["started"], events["ok"], events["failed"]) == (1, 1, 0)
    assert events["last_outcome"] == "ok"
    assert events["summary"]["inserted"] == 44 and events["summary"]["polled"] == 2
    assert events["summary"]["errors_timeout"] == 0
    assert (jobs["live_poll"]["started"], jobs["fixtures_refresh"]["started"]) == (0, 0)
    assert leaked(json.dumps(body)) == []


async def test_health_shows_a_failing_events_poll_without_names_messages_or_secrets(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2)], real_events)
    rig.adapter.answer_all(SourceBlockedError(Source.FLASHSCORE, f"{SECRET} {URL} Betis", 403))
    setup = events_runner(rig)
    await setup.runner.run_once()
    code, body = await asgi_get(health_app(setup))
    events = body["scheduler"]["jobs"]["events_poll"]
    assert code == 200 and events["last_outcome"] == "failed" and events["failed"] == 1
    assert events["summary"]["errors_blocked"] == 1 and events["summary"]["skipped_error"] == 1
    assert leaked(json.dumps(body)) == []
    assert SECRET not in json.dumps(body)


async def test_health_adds_no_database_query_and_answers_200_while_the_handler_is_mid_run(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1)], real_events)
    gate, entered = asyncio.Event(), asyncio.Event()
    inner = rig.adapter.fetch_events

    async def slow(*args: Any, **kwargs: Any) -> Any:
        entered.set()
        await gate.wait()
        return await inner(*args, **kwargs)

    rig.adapter.fetch_events = slow  # type: ignore[method-assign]
    setup = events_runner(rig)
    app = health_app(setup)
    task = asyncio.create_task(setup.runner.run_once())
    await entered.wait()
    opened = rig.stores.opened
    for _ in range(3):
        code, body = await asgi_get(app)
        assert code == 200
    assert rig.stores.opened == opened, "reading /health opened no store and ran no query"
    assert body["scheduler"]["jobs"]["events_poll"]["last_outcome"] is None
    gate.set()
    await task
    code, body = await asgi_get(app)
    assert code == 200 and body["scheduler"]["jobs"]["events_poll"]["last_outcome"] == "ok"
    assert rig.stores.opened == opened + 1, "only the run's own save opened a store"
    await asgi_get(app)
    assert rig.stores.opened == opened + 1


async def test_health_without_an_events_handler_lists_the_old_jobs_only() -> None:
    from tests.unit.test_health_scheduler import SnapshotRunner, app_for, make

    status, telemetry, runner = make()
    assert isinstance(runner, SnapshotRunner)
    code, body = await asgi_get(app_for(status, telemetry))
    assert code == 200 and set(body["scheduler"]["jobs"]) == {"fixtures_refresh", "live_poll"}
