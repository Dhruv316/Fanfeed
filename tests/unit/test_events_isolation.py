"""Events poll, A14d step 3: ERROR ISOLATION. Offline, on made-up fakes.

ALL DATA IS MADE UP except the record shapes: the events are the 22 real events of Atletico Madrid
v Betis read from the real sample. The errors, the ids, the times and every changing sequence are
MADE UP. The SQL is not run here (step 4). Nothing touches the network or a database.
"""

import asyncio
import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    DatabaseQueryError,
    DatabaseUnavailableError,
    SourceBlockedError,
    SourceCoolDownError,
    SourceEmptyResultError,
    SourceError,
    SourceFormatError,
    SourceHttpStatusError,
    SourceTimeoutError,
)
from fanfeed.scheduler.jobs import JobOutcome
from fanfeed.sources.records import EventRecord
from tests.fakes.events_poll_fakes import MadeUpMatch
from tests.fakes.events_rig import (
    Rig,
    goal_indexes,
    load_real_events,
    made_up_goal,
    number,
)
from tests.unit.conftest import FIXTURES

SECRET = "SECRETTOKEN-8f3a"
URL = "https://made-up.invalid/pq_graphql?eventId=fs-02"
ERROR_WORDS = ("blocked", "timeout", "changed_format", "empty", "cooldown", "other")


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


def three() -> list[MadeUpMatch]:
    return [MadeUpMatch(1), MadeUpMatch(2), MadeUpMatch(3)]


def errors_of(summary: Any) -> dict[str, int]:
    return {word: number(summary, f"errors_{word}") for word in ERROR_WORDS}


def made_up_error(code: str) -> Exception:
    now = datetime(2026, 12, 19, 12, 5, tzinfo=UTC)
    made = {
        "blocked": SourceBlockedError(Source.FLASHSCORE, f"made up block {SECRET} {URL}", 403),
        "timeout": SourceTimeoutError(Source.FLASHSCORE, f"made up timeout {SECRET}"),
        "changed_format": SourceFormatError(Source.FLASHSCORE, f"made up format {URL}"),
        "empty": SourceEmptyResultError(Source.FLASHSCORE, "made up nothing"),
        "cooldown": SourceCoolDownError(Source.FLASHSCORE, f"made up {SECRET}", now, 30.0),
        "other": RuntimeError(f"made up bug {SECRET} Atl. Madrid"),
    }
    return made[code]


# --- one match fails, the others are served and saved in ONE transaction ------------------------


async def test_an_error_for_one_match_leaves_the_others_served_and_saved_in_one_transaction(
    real_events: list[EventRecord],
) -> None:
    rig = Rig(three(), real_events)
    await rig.run()  # first poll: every match gets its 22 events
    stored_before = dict(rig.stores.events.rows)
    batches_before = len(rig.stores.write_batches)
    rig.adapter.answers("fs-02", made_up_error("timeout"))
    rig.adapter.answers("fs-03", [*real_events, made_up_goal(real_events)])  # MADE UP new goal
    result = await rig.run()
    assert result.outcome is JobOutcome.OK
    assert (number(result, "polled"), number(result, "requests")) == (2, 3)
    assert errors_of(result)["timeout"] == 1 and sum(errors_of(result).values()) == 1
    assert number(result, "inserted") == 1 and number(result, "write_transactions") == 1
    assert len(rig.stores.write_batches) == batches_before + 1, "one transaction for the run"
    (batch,) = rig.stores.write_batches[batches_before:]
    assert {write.match_id for write in batch} == {"made-up-m03"}
    failed = {key: row for key, row in rig.stores.events.rows.items() if key[0] == "made-up-m02"}
    assert failed == {k: v for k, v in stored_before.items() if k[0] == "made-up-m02"}


async def test_the_stored_events_and_the_hold_state_of_a_failed_match_stay_as_they_were(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2)], real_events)
    await rig.run()
    goal = goal_indexes(real_events)[3]
    without_goal = [r for i, r in enumerate(real_events) if i != goal]
    rig.adapter.answer_all(without_goal)  # MADE UP: a goal vanishes from both lists -> two holds
    held = await rig.run()
    assert number(held, "held") > 0
    holds = rig.handler.hold_state
    assert {hold.match_id for hold in holds.holds} == {"made-up-m01", "made-up-m02"}
    rows_before = {k: v for k, v in rig.stores.events.rows.items() if k[0] == "made-up-m02"}
    rig.adapter.answers("fs-02", made_up_error("changed_format"))
    result = await rig.run()
    assert errors_of(result)["changed_format"] == 1
    after = {hold for hold in rig.handler.hold_state.holds if hold.match_id == "made-up-m02"}
    before = {hold for hold in holds.holds if hold.match_id == "made-up-m02"}
    assert after == before, "no decision for the failed match: its hold is not even aged"
    rows_after = {k: v for k, v in rig.stores.events.rows.items() if k[0] == "made-up-m02"}
    assert rows_after == rows_before, "nothing of the failed match was voided or changed"
    assert number(result, "voided") == 1, "while the other match went on and its hold came due"


@pytest.mark.parametrize("code", ERROR_WORDS)
async def test_each_error_type_is_counted_under_its_own_code_only(
    real_events: list[EventRecord], code: str
) -> None:
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2)], real_events)
    rig.adapter.answers("fs-01", made_up_error(code))
    result = await rig.run()
    counts = errors_of(result)
    assert counts == {word: int(word == code) for word in ERROR_WORDS}
    assert number(result, "polled") == 1 or code in {"blocked", "cooldown"}


async def test_a_source_error_that_is_not_one_of_the_six_is_counted_as_other(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1)], real_events)
    rig.adapter.answers("fs-01", SourceHttpStatusError(Source.FLASHSCORE, "made up 500", 500))
    assert issubclass(SourceHttpStatusError, SourceError)
    result = await rig.run()
    assert errors_of(result)["other"] == 1


# --- blocked and cool-down stop the rest of the run ----------------------------------------------


@pytest.mark.parametrize("code", ["blocked", "cooldown"])
async def test_blocked_and_cooldown_stop_the_rest_and_the_rest_is_served_first_next_run(
    real_events: list[EventRecord], code: str
) -> None:
    matches = [MadeUpMatch(i) for i in range(1, 6)]
    rig = Rig(matches, real_events)
    rig.adapter.answers("fs-03", made_up_error(code), real_events)  # blocked once, then fine
    result = await rig.run()
    assert [call.source_match_id for call in rig.adapter.calls] == ["fs-01", "fs-02", "fs-03"]
    assert number(result, "requests") == 3 and number(result, "polled") == 2
    assert number(result, "skipped_error") == 2 and number(result, "skipped_budget") == 0
    assert errors_of(result)[code] == 1
    assert number(result, "write_transactions") == 1, "the two that succeeded are saved"
    assert {k[0] for k in rig.stores.events.rows} == {"made-up-m01", "made-up-m02"}
    assert rig.handler.position.live == "made-up-m02", "the cursor stops before the blocked match"
    rig.adapter.calls.clear()
    second = await rig.run()
    order = [call.source_match_id for call in rig.adapter.calls]
    assert order == ["fs-03", "fs-04", "fs-05", "fs-01", "fs-02"]
    assert number(second, "polled") == 5 and sum(errors_of(second).values()) == 0


async def test_a_blocked_first_match_serves_nobody_and_keeps_the_position(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2)], real_events)
    await rig.run()
    position = rig.handler.position
    rig.adapter.answer_all(made_up_error("cooldown"))
    result = await rig.run()
    assert number(result, "requests") == 1 and number(result, "skipped_error") == 1
    assert result.outcome is JobOutcome.FAILED, "every request of the run failed"
    assert rig.handler.position == position


# --- the other typed errors only skip their match ---


async def test_a_changed_format_error_is_counted_never_retried_and_the_run_goes_on(
    real_events: list[EventRecord],
) -> None:
    rig = Rig(three(), real_events)
    rig.adapter.answers("fs-02", made_up_error("changed_format"))
    result = await rig.run()
    assert [c.source_match_id for c in rig.adapter.calls].count("fs-02") == 1
    assert number(result, "polled") == 2 and errors_of(result)["changed_format"] == 1
    assert number(result, "skipped_error") == 0


async def test_a_match_with_a_timeout_has_had_its_turn_so_it_cannot_hold_the_queue(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2), MadeUpMatch(3)], real_events, cap=2)
    rig.adapter.answers("fs-02", made_up_error("timeout"))
    await rig.run()  # serves m01, m02 (error)
    assert rig.handler.position.live == "made-up-m02"
    rig.adapter.calls.clear()
    await rig.run()
    assert rig.adapter.calls[0].source_match_id == "fs-03"


async def test_an_empty_result_error_writes_nothing_and_is_not_an_empty_list(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2)], real_events)
    await rig.run()
    rows = dict(rig.stores.events.rows)
    writes = len(rig.stores.write_batches)
    rig.adapter.answers("fs-01", made_up_error("empty"))
    rig.adapter.answers("fs-02", [])  # a valid EMPTY LIST: the A14 rules decide (a hold, no void)
    result = await rig.run()
    assert errors_of(result)["empty"] == 1
    assert number(result, "polled") == 1, "only the empty LIST was decided"
    assert len(rig.stores.write_batches) == writes and rig.stores.events.rows == rows
    assert not any(hold.match_id == "made-up-m01" for hold in rig.handler.hold_state.holds)


# --- the run as a whole ---


async def test_a_run_where_every_request_failed_is_failed_and_one_good_request_makes_it_ok(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2)], real_events)
    rig.adapter.answer_all(made_up_error("timeout"))
    failed = await rig.run()
    assert failed.outcome is JobOutcome.FAILED
    assert failed.errors == ("events poll: every request failed (timeout 2)",)
    rig.adapter.answers("fs-01", real_events)
    ok = await rig.run()
    assert ok.outcome is JobOutcome.OK and number(ok, "polled") == 1


async def test_an_unexpected_exception_in_one_match_is_other_and_the_run_continues(
    real_events: list[EventRecord],
) -> None:
    rig = Rig(three(), real_events)
    rig.adapter.answers("fs-01", ZeroDivisionError("made up bug"))
    result = await rig.run()
    assert errors_of(result)["other"] == 1 and number(result, "polled") == 2
    assert result.outcome is JobOutcome.OK and number(result, "inserted") == 44


async def test_a_bug_in_the_decision_of_one_match_is_also_other_and_changes_nothing(
    real_events: list[EventRecord], monkeypatch: pytest.MonkeyPatch
) -> None:
    from fanfeed.scheduler import events_job

    real = getattr(events_job, "decide_event_updates")  # noqa: B009

    def sometimes_broken(context: Any, *args: Any, **kwargs: Any) -> Any:
        if context.match_id == "made-up-m02":
            raise ValueError("made up bug in the rules")
        return real(context, *args, **kwargs)

    monkeypatch.setattr("fanfeed.scheduler.events_job.decide_event_updates", sometimes_broken)
    rig = Rig(three(), real_events)
    result = await rig.run()
    assert errors_of(result)["other"] == 1 and number(result, "polled") == 2
    assert {k[0] for k in rig.stores.events.rows} == {"made-up-m01", "made-up-m03"}


async def test_cancellation_propagates_and_nothing_changes(real_events: list[EventRecord]) -> None:
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2)], real_events)
    await rig.run()
    state = (rig.handler.position, rig.handler.hold_state, rig.handler.mismatch_counters)
    writes = len(rig.stores.write_batches)
    inner = rig.adapter.fetch_events

    async def cancelled_for_second(match: Any, *args: Any, **kwargs: Any) -> Any:
        if match.match_id == "fs-02":
            raise asyncio.CancelledError  # a BaseException: the fake script holds Exceptions only
        return await inner(match, *args, **kwargs)

    rig.adapter.fetch_events = cancelled_for_second  # type: ignore[method-assign]
    with pytest.raises(asyncio.CancelledError):
        await rig.run()
    assert (rig.handler.position, rig.handler.hold_state, rig.handler.mismatch_counters) == state
    assert len(rig.stores.write_batches) == writes


async def test_a_real_task_cancel_during_a_request_propagates(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1)], real_events)
    gate = asyncio.Event()
    entered = asyncio.Event()
    inner = rig.adapter.fetch_events

    async def slow(*args: Any, **kwargs: Any) -> Any:
        entered.set()
        await gate.wait()
        return await inner(*args, **kwargs)

    rig.adapter.fetch_events = slow  # type: ignore[method-assign]
    task = asyncio.create_task(rig.run())
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert rig.stores.write_batches == [] and rig.stores.open_now == 0


# --- database errors ---


async def test_a_database_error_on_the_read_fails_the_run_with_a_safe_message(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1)], real_events)
    rig.flaky.fail_read = DatabaseUnavailableError(f"made up: {SECRET} postgresql://{URL}")
    result = await rig.run()
    assert result.outcome is JobOutcome.FAILED
    assert result.errors == ("events poll failed: database error (DatabaseUnavailableError)",)
    assert rig.adapter.calls == [] and rig.stores.write_batches == []
    assert SECRET not in repr(result) and "postgresql" not in repr(result)


async def test_a_database_error_on_the_save_leaves_everything_as_it_was_and_the_next_run_saves(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2)], real_events)
    state = (rig.handler.position, rig.handler.hold_state, rig.handler.mismatch_counters)
    rig.flaky.fail_write = DatabaseQueryError(f"made up: {SECRET}")
    result = await rig.run()
    assert result.outcome is JobOutcome.FAILED
    assert result.errors == ("events poll failed: database error (DatabaseQueryError)",)
    assert rig.stores.events.rows == {}, "nothing is half written"
    assert (rig.handler.position, rig.handler.hold_state, rig.handler.mismatch_counters) == state
    assert number(result, "inserted") == 0 and number(result, "write_transactions") == 0
    assert SECRET not in repr(result)
    rig.flaky.fail_write = None
    again = await rig.run()
    assert again.outcome is JobOutcome.OK and number(again, "inserted") == 44
    assert rig.adapter.calls[0].source_match_id == "fs-01", "the same matches again, none skipped"


async def test_one_failing_match_and_a_database_error_together_still_fail_the_run_safely(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2)], real_events)
    rig.adapter.answers("fs-01", made_up_error("timeout"))
    rig.flaky.fail_write = DatabaseQueryError("made up")
    result = await rig.run()
    assert result.outcome is JobOutcome.FAILED
    assert errors_of(result)["timeout"] == 1 and rig.stores.events.rows == {}


async def test_the_handler_never_deletes_creates_or_writes_a_held_decision_when_errors_happen(
    real_events: list[EventRecord],
) -> None:
    rig = Rig(three(), real_events)
    await rig.run()
    rig.adapter.answers("fs-01", made_up_error("blocked"))
    rig.adapter.answers("fs-02", [*real_events[1:]])
    await rig.run()
    kinds = {type(write).__name__ for batch in rig.stores.write_batches for write in batch}
    assert kinds == {"EventInsert"}, "no delete, no void of a held decision"
    assert {k[0] for k in rig.stores.events.rows} == {f"made-up-m0{i}" for i in (1, 2, 3)}
