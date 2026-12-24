"""The lineups poll handler (A14b), offline on fakes.

Every sequence here is MADE UP (no real sample shows a lineup that changed before kickoff); it is
built from the real records of the official Arsenal v Manchester Utd sample.
"""

import asyncio

import pytest
from structlog.testing import capture_logs

from fanfeed.domain.enums import LineupRole, MatchStatus, Source
from fanfeed.domain.errors import (
    DatabaseQueryError,
    SourceBlockedError,
    SourceCoolDownError,
    SourceFormatError,
    SourceTimeoutError,
)
from fanfeed.scheduler.jobs import MAX_SUMMARY_ITEMS, JobOutcome
from fanfeed.scheduler.lineups_job import LineupsPoll
from fanfeed.sources.parsing import LineupAvailability
from tests.fakes.lineups_fakes import (
    KICKOFF,
    Rig,
    made_up,
    number,
    official_answer,
    predicted_answer,
    real_records,
)
from tests.unit.lineup_update_helpers import edited, find, replace_one, result_of

TO_KICKOFF = 3600.0  # KICKOFF is one hour after NOW


def swapped_bench_player() -> tuple[str, str, object]:
    """MADE UP late change: the first Arsenal bench player is replaced by a made-up one."""
    records = real_records()
    old = find(records, "Arsenal", LineupRole.BENCH)
    new = edited(old, player_name="Made Up Player", source_player_id="madeupid")
    return old.player_name, "Made Up Player", official_answer(replace_one(records, old, new))


async def test_predicted_writes_nothing_then_official_inserts_then_watch_interval_throttles() -> (
    None
):
    rig = Rig([made_up(1)])
    first = await rig.run()
    assert first.outcome is JobOutcome.OK
    assert number(first, "availability_predicted") == 1
    assert number(first, "inserted") == 0 and rig.stores.write_calls == 0
    assert rig.stores.rows == {}

    rig.adapter.default = official_answer()
    second = await rig.run(120)  # the search interval: no throttling without stored entries
    assert number(second, "inserted") == len(real_records()) == 40
    assert rig.stores.starters("m-01") == 22
    assert len(rig.adapter.requests) == 2

    third = await rig.run(240)  # inside the watch interval: no request at all
    assert number(third, "requests") == 0 and number(third, "skipped_throttled") == 1
    assert len(rig.adapter.requests) == 2 and rig.stores.write_calls == 1

    fourth = await rig.run(720)  # 600 s after the poll at 120 s
    assert number(fourth, "requests") == 1 and number(fourth, "unchanged") == 40
    assert number(fourth, "write_transactions") == 0 and rig.stores.write_calls == 1


async def test_a_late_replacement_inserts_at_once_and_removes_after_the_confirming_poll() -> None:
    rig = Rig([made_up(1)], default=official_answer())
    await rig.run()
    old, new, changed = swapped_bench_player()
    rig.adapter.default = changed  # type: ignore[assignment]

    second = await rig.run(600)
    assert number(second, "inserted") == 1 and number(second, "removed") == 0
    assert number(second, "held") == 1
    assert {old, new} <= rig.stores.names("m-01")

    third = await rig.run(720)  # a pending hold is polled again without waiting 600 s
    assert number(third, "requests") == 1 and number(third, "removed") == 1
    assert old not in rig.stores.names("m-01") and new in rig.stores.names("m-01")

    fourth = await rig.run(840)  # hold gone: the watch interval applies again
    assert number(fourth, "requests") == 0


async def test_a_new_handler_in_the_middle_of_a_hold_applies_nothing_early() -> None:
    rig = Rig([made_up(1)], default=official_answer())
    await rig.run()
    old, _, changed = swapped_bench_player()
    rig.adapter.default = changed  # type: ignore[assignment]
    await rig.run(600)  # holds
    rig.handler = rig.new_handler()  # MADE UP restart
    again = await rig.run(720)
    assert number(again, "requests") == 1  # polled again after the restart
    assert number(again, "removed") == 0 and number(again, "held") == 1
    assert old in rig.stores.names("m-01")
    confirmed = await rig.run(840)
    assert number(confirmed, "removed") == 1


async def test_after_kickoff_only_matches_without_a_lineup_are_polled_until_grace_ends() -> None:
    rig = Rig([made_up(1), made_up(2)])
    rig.adapter.answers["fs01"] = official_answer()
    await rig.run()
    rig.adapter.requests.clear()
    after = await rig.run(TO_KICKOFF + 60)
    assert rig.adapter.requests == ["fs02"] and number(after, "skipped_throttled") == 1
    await rig.run(TO_KICKOFF + 900)  # the last moment of the grace time, both bounds inclusive
    assert rig.adapter.requests == ["fs02", "fs02"]
    gone = await rig.run(TO_KICKOFF + 901)
    assert number(gone, "in_window") == 0 and len(rig.adapter.requests) == 2
    assert rig.stores.lineup_reads == 3  # no lineup read when no match is in the window


async def test_a_match_that_is_live_or_not_yet_in_window_is_not_polled() -> None:
    rig = Rig([made_up(1, status=MatchStatus.LIVE), made_up(2, kickoff=KICKOFF.replace(day=25))])
    result = await rig.run()
    assert number(result, "in_window") == 0 and rig.adapter.requests == []


async def test_a_match_without_a_source_id_is_flagged_and_not_polled_and_logged_once() -> None:
    rig = Rig([made_up(1, mapped=False)])
    with capture_logs() as logs:
        first = await rig.run()
        await rig.run(120)
    assert number(first, "flag_no_source_id") == 1 and rig.adapter.requests == []
    assert [e["event"] for e in logs] == ["lineups_poll_activity"]
    assert logs[0]["match_ids"] == ["m-01"]


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (SourceTimeoutError(Source.FLASHSCORE, "made up"), "timeout"),
        (SourceFormatError(Source.FLASHSCORE, "made up"), "changed_format"),
        (RuntimeError("made up"), "other"),
    ],
)
async def test_an_error_for_one_match_leaves_the_others(error: Exception, code: str) -> None:
    rig = Rig([made_up(1), made_up(2), made_up(3)], default=official_answer())
    rig.adapter.answers["fs02"] = error
    result = await rig.run()
    assert result.outcome is JobOutcome.OK
    assert rig.adapter.requests == ["fs01", "fs02", "fs03"]
    assert number(result, f"errors_{code}") == 1 and number(result, "polled") == 2
    assert rig.stores.of("m-02") == []
    assert len(rig.stores.of("m-01")) == len(rig.stores.of("m-03")) == 40


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (SourceBlockedError(Source.FLASHSCORE, "made up"), "blocked"),
        (SourceCoolDownError(Source.FLASHSCORE, "made up", KICKOFF, 60.0), "cooldown"),
    ],
)
async def test_blocked_stops_the_rest_and_keeps_their_turn(error: Exception, code: str) -> None:
    rig = Rig([made_up(n) for n in range(1, 5)])
    rig.adapter.answers["fs02"] = error
    result = await rig.run()
    assert rig.adapter.requests == ["fs01", "fs02"]
    assert number(result, f"errors_{code}") == 1 and number(result, "skipped_error") == 2
    rig.adapter.answers.clear()
    rig.adapter.requests.clear()
    await rig.run(120)
    assert rig.adapter.requests == ["fs02", "fs03", "fs04", "fs01"]


async def test_every_request_failing_is_a_failed_run() -> None:
    rig = Rig([made_up(1)], default=SourceTimeoutError(Source.FLASHSCORE, "made up"))
    result = await rig.run()
    assert result.outcome is JobOutcome.FAILED
    assert result.errors == ("lineups poll: every request failed (timeout 1)",)


async def test_a_database_error_changes_nothing() -> None:
    rig = Rig([made_up(1)], default=official_answer())
    rig.stores.fail_write = DatabaseQueryError("made up")
    result = await rig.run()
    assert result.outcome is JobOutcome.FAILED and rig.stores.rows == {}
    assert result.errors == ("lineups poll failed: database error (DatabaseQueryError)",)
    rig.stores.fail_write = None
    again = await rig.run(120)
    assert number(again, "inserted") == 40


async def test_cancellation_is_not_swallowed() -> None:
    rig = Rig([made_up(1)], default=official_answer())

    async def cancelled(*_args: object) -> None:
        raise asyncio.CancelledError

    rig.adapter.fetch_lineups = cancelled  # type: ignore[assignment,method-assign]
    with pytest.raises(asyncio.CancelledError):
        await rig.run()


async def test_round_robin_serves_every_match_under_the_cap() -> None:
    rig = Rig([made_up(n) for n in range(1, 8)], lineups_max_matches_per_run=3)
    for run in range(3):
        result = await rig.run(120 * run)
        assert number(result, "requests") == 3 and number(result, "skipped_cap") == 4
    assert rig.adapter.requests == [f"fs0{n}" for n in (1, 2, 3, 4, 5, 6, 7, 1, 2)]


async def test_round_robin_serves_every_match_under_the_time_budget() -> None:
    rig = Rig([made_up(n) for n in range(1, 6)], lineups_run_budget_seconds=5)
    fetch = rig.adapter.fetch_lineups

    async def slow(*args: object) -> object:
        rig.clock.advance(3)  # MADE UP: each request takes 3 s of the made-up clock
        return await fetch(*args)  # type: ignore[arg-type]

    rig.adapter.fetch_lineups = slow  # type: ignore[assignment,method-assign]
    for run in range(3):
        result = await rig.run(120 * run)
        assert number(result, "requests") == 2 and number(result, "skipped_budget") == 3
    assert rig.adapter.requests == ["fs01", "fs02", "fs03", "fs04", "fs05", "fs01"]


@pytest.mark.parametrize("count", [2, 12])
async def test_one_request_per_match_and_constant_database_calls(count: int) -> None:
    rig = Rig([made_up(n) for n in range(1, count + 1)], default=official_answer())
    result = await rig.run()
    assert rig.adapter.requests == [f"fs{n:02d}" for n in range(1, count + 1)]
    assert (rig.stores.match_reads, rig.stores.lineup_reads, rig.stores.write_calls) == (1, 1, 1)
    assert number(result, "inserted") == 40 * count


async def test_records_with_a_predicted_outcome_are_never_stored() -> None:
    bad = result_of(real_records())
    object.__setattr__(bad, "availability", LineupAvailability.PREDICTED)  # MADE UP bad adapter
    rig = Rig([made_up(1)], default=bad)
    result = await rig.run()
    assert rig.stores.rows == {} and rig.stores.write_calls == 0
    assert number(result, "flag_lineup_outcome_conflict") == 1
    assert number(result, "availability_absent") == 1


async def test_log_line_only_when_something_happened() -> None:
    rig = Rig([made_up(1)])
    with capture_logs() as logs:
        await rig.run()  # predicted: no line
        await rig.run(120)  # predicted again: no line
        assert logs == []
        rig.adapter.default = official_answer()
        await rig.run(240)  # availability changed and entries inserted: one line
        await rig.run(840)  # watched, nothing changed: no line
    assert [e["event"] for e in logs] == ["lineups_poll_activity"]
    assert logs[0]["availability_changed"] == 1 and logs[0]["inserted"] == 40
    assert "Arsenal" not in str(logs)


async def test_the_counts_add_up_and_the_summary_fits_the_job_result() -> None:
    rig = Rig(
        [*(made_up(n) for n in range(1, 8)), made_up(9, mapped=False)],
        default=official_answer(),
        lineups_max_matches_per_run=5,
    )
    rig.adapter.answers["fs01"] = SourceTimeoutError(Source.FLASHSCORE, "made up")
    result = await rig.run()
    parts = ("polled", "skipped_cap", "skipped_budget", "skipped_throttled", "skipped_error")
    errors = sum(v for k, v in result.summary.items() if k.startswith("errors_"))  # type: ignore[misc]
    total = sum(number(result, name) for name in parts) + errors
    assert total + number(result, "flag_no_source_id") == number(result, "in_window") == 8
    assert len(result.summary) <= MAX_SUMMARY_ITEMS


def test_the_handler_refuses_another_source() -> None:
    rig = Rig([])

    class Other:
        source = Source.SCORES365

    with pytest.raises(ValueError, match="Flashscore only"):
        LineupsPoll(
            stores=rig.stores,
            adapter=Other(),  # type: ignore[arg-type]
            poll_settings=rig.settings,
            rules=None,  # type: ignore[arg-type]
            clock=rig.clock,
        )


def test_the_predicted_helper_holds_no_records() -> None:
    answer = predicted_answer()
    assert not isinstance(answer, Exception) and answer.records == ()
