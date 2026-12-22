"""The lineups save step (A14a). Offline: an in-memory store, no database.

REAL lineup records, MADE UP internal ids and sequences (labeled). The real SQL is tested in
`tests/integration/test_match_lineups_integration.py`.
"""

from dataclasses import replace

import pytest

from fanfeed.db.match_lineups import LineupColumn, LineupInsert, LineupRemoval, LineupUpdate
from fanfeed.domain.enums import LineupRole, MatchStatus, Source
from fanfeed.pipeline.save_lineups import (
    LineupSaveError,
    LineupSaveReport,
    plan_lineup_writes,
    read_stored_lineups,
    save_lineup_decisions,
)
from fanfeed.sources.parsing import LineupAvailability
from fanfeed.sources.records import LineupEntryRecord
from fanfeed.validate.lineup_update_flags import LineupFlag, LineupFlagCode
from fanfeed.validate.lineup_update_types import (
    LineupAction,
    LineupDecision,
    LineupHoldState,
    LineupUpdateCounts,
    LineupUpdateResult,
)
from tests.fakes.lineup_store import InMemoryLineupStore, ShirtClash
from tests.unit.lineup_update_helpers import (
    HOME,
    at,
    context,
    decide,
    edited,
    find,
    official,
    replace_one,
    result_of,
    without,
)

SRC = Source.FLASHSCORE
CTX = context()


async def poll(
    store: InMemoryLineupStore,
    records: tuple[LineupEntryRecord, ...],
    state: LineupHoldState,
    n: int,
) -> tuple[LineupUpdateResult, LineupSaveReport]:
    stored = await read_stored_lineups(store, SRC, CTX)
    result = decide(result_of(records), list(stored), state=state, when=at(n))
    report = await save_lineup_decisions(store, result, context=CTX, source=SRC, now=at(n))
    return result, report


async def test_the_real_official_lineup_is_saved_once_and_the_repeat_writes_nothing() -> None:
    store = InMemoryLineupStore()
    records = official().records
    result, first = await poll(store, records, LineupHoldState(), 0)
    assert (first.received, first.inserted, first.written) == (40, 40, 40)
    assert first.availability is LineupAvailability.OFFICIAL and first.held == 0
    assert len(store.rows) == 40 and len(store.apply_calls) == 1
    assert len(store.read_calls) == 1
    raya = next(r for r in store.rows.values() if r.shirt_number == 1 and r.team_id == HOME)
    assert (raya.player_name, raya.source_player_id, raya.role, raya.position) == (
        "Raya D.",
        "nkVV0IXb",
        LineupRole.STARTER,
        "Goalkeeper",
    )
    # The repeat: no write call at all.
    _, second = await poll(store, records, result.hold_state, 1)
    assert (second.no_change, second.written, second.inserted) == (40, 0, 0)
    assert len(store.apply_calls) == 1


async def test_made_up_late_replacement_through_the_save_step() -> None:
    store = InMemoryLineupStore()
    records = official().records
    _, _ = await poll(store, records, LineupHoldState(), 0)
    out = find(records, "Arsenal", LineupRole.STARTER, 7)
    new = edited(out, player_name="Replacement R.", source_player_id="madeUp01")
    changed = replace_one(records, out, new)
    state = LineupHoldState()
    result, one = await poll(store, changed, state, 1)
    assert (one.inserted, one.held, one.removed) == (1, 1, 0)
    assert one.held_flags == ((LineupFlagCode.LINEUP_PLAYER_MISSING, 1),)
    assert len(store.rows) == 41  # the held player is still stored
    result, two = await poll(store, changed, result.hold_state, 2)
    assert (two.removed, two.updated, two.held) == (
        1,
        1,
        0,
    )  # removal, then his number to the new one
    assert len(store.rows) == 40
    assert all(r.lineup_key != out.source_player_id for r in store.rows.values())
    _, three = await poll(store, changed, result.hold_state, 3)
    assert three.written == 0 and three.no_change == 40


async def test_a_hold_is_never_written_and_a_removal_after_kickoff_never_reaches_the_store() -> (
    None
):
    store = InMemoryLineupStore()
    records = official().records
    await poll(store, records, LineupHoldState(), 0)
    gone = find(records, "Arsenal", LineupRole.BENCH, 0)
    live = context(status=MatchStatus.LIVE)
    state = LineupHoldState()
    for n in range(1, 6):
        stored = await read_stored_lineups(store, SRC, live)
        result = decide(
            result_of(without(records, gone)), list(stored), ctx=live, state=state, when=at(n)
        )
        report = await save_lineup_decisions(store, result, context=live, source=SRC, now=at(n))
        state = result.hold_state
        assert (report.held, report.removed, report.written) == (1, 0, 0)
        assert (LineupFlagCode.LINEUP_SHRANK_AFTER_KICKOFF, 1) in report.held_flags
    assert len(store.rows) == 40 and len(store.apply_calls) == 1  # only the first save wrote


async def test_the_predicted_response_writes_nothing_and_makes_no_write_call() -> None:
    store = InMemoryLineupStore()
    await poll(store, official().records, LineupHoldState(), 0)
    stored = await read_stored_lineups(store, SRC, CTX)
    result = decide(result_of((), LineupAvailability.PREDICTED), list(stored), when=at(1))
    report = await save_lineup_decisions(store, result, context=CTX, source=SRC, now=at(1))
    assert report.availability is LineupAvailability.PREDICTED
    assert (report.no_change, report.written) == (40, 0) and len(store.apply_calls) == 1


# ---- planning ----------------------------------------------------------------------------------


def decision(
    action: LineupAction, key: str = "k", team: str = HOME, **kw: object
) -> LineupDecision:
    return LineupDecision(team, key, action, **kw)  # type: ignore[arg-type]


def test_planning_converts_each_action_and_counts_the_ones_that_write_nothing() -> None:
    records = official().records
    result = decide(records, [])
    inserts = plan_lineup_writes(result.decisions, context=CTX, source=SRC, now=at(0))
    assert len(inserts.writes) == 40 and all(isinstance(w, LineupInsert) for w in inserts.writes)
    first = inserts.writes[0]
    assert isinstance(first, LineupInsert)
    assert (first.match_id, first.source, first.updated_at) == ("m-1", SRC, at(0))
    plan = plan_lineup_writes(
        [
            decision(
                LineupAction.UPDATE,
                changes=(
                    __import__(
                        "fanfeed.validate.lineup_update_types", fromlist=["x"]
                    ).LineupFieldChange(
                        __import__(
                            "fanfeed.validate.lineup_update_types", fromlist=["x"]
                        ).LineupField.POSITION,
                        None,
                    ),
                ),
            ),
            decision(LineupAction.REMOVE, "r"),
            decision(LineupAction.NO_CHANGE, "n"),
            decision(LineupAction.HOLD, "h", flags=_flags(LineupFlagCode.LINEUP_PLAYER_MISSING)),
        ],
        context=CTX,
        source=SRC,
        now=at(0),
    )
    assert [type(w) for w in plan.writes] == [LineupUpdate, LineupRemoval]
    update = plan.writes[0]
    assert isinstance(update, LineupUpdate)
    assert [(c.column, c.value) for c in update.changes] == [(LineupColumn.POSITION, None)]
    assert (plan.no_change, plan.held, plan.skipped_noop) == (1, 1, 0)
    assert plan.held_flags == ((LineupFlagCode.LINEUP_PLAYER_MISSING, 1),)


def _flags(*codes: LineupFlagCode) -> tuple[LineupFlag, ...]:
    return tuple(LineupFlag(c) for c in codes)


def test_a_team_that_is_not_in_the_match_is_refused_before_any_write() -> None:
    with pytest.raises(LineupSaveError, match="neither the home nor the away"):
        plan_lineup_writes(
            [decision(LineupAction.REMOVE, team="t-elsewhere")], context=CTX, source=SRC, now=at(0)
        )


def test_a_naive_clock_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        plan_lineup_writes([], context=CTX, source=SRC, now=at(0).replace(tzinfo=None))


async def test_a_vanished_row_is_reported_as_not_found_and_skipped() -> None:
    store = InMemoryLineupStore()
    records = official().records
    await poll(store, records, LineupHoldState(), 0)
    player = find(records, "Arsenal", LineupRole.STARTER, 3)
    changed = replace_one(records, player, edited(player, shirt_number=77))
    stored = await read_stored_lineups(store, SRC, CTX)
    result = decide(result_of(changed), list(stored), when=at(1))
    # A race: the row disappears between the read and the write.
    store.rows = {k: v for k, v in store.rows.items() if v.lineup_key != player.source_player_id}
    report = await save_lineup_decisions(store, result, context=CTX, source=SRC, now=at(1))
    assert (report.not_found, report.updated, report.written) == (1, 0, 0)


async def test_a_failing_apply_leaves_nothing_and_passes_the_error_on() -> None:
    store = InMemoryLineupStore()
    store.fail_with = ShirtClash()
    stored = await read_stored_lineups(store, SRC, CTX)
    result = decide(result_of(official().records), list(stored), when=at(0))
    with pytest.raises(ShirtClash):
        await save_lineup_decisions(store, result, context=CTX, source=SRC, now=at(0))
    assert store.rows == {}


def test_the_report_counts_every_decision_once_and_holds_no_names() -> None:
    with pytest.raises(ValueError, match="exactly once"):
        LineupSaveReport(5, 1, 0, 0, 0, 0, 0, 0, (), 0, LineupAvailability.OFFICIAL, 0.0)
    report = LineupSaveReport(
        2,
        1,
        0,
        0,
        0,
        0,
        0,
        1,
        ((LineupFlagCode.LINEUP_PLAYER_MISSING, 1),),
        0,
        LineupAvailability.OFFICIAL,
        0.1,
    )
    assert report.written == 1
    text = repr(report)
    assert "Raya" not in text and "nkVV0IXb" not in text


async def test_the_save_step_uses_the_given_timer_and_the_availability_of_the_result() -> None:
    store = InMemoryLineupStore()
    ticks = iter([10.0, 12.5])
    result = LineupUpdateResult(
        (), LineupHoldState(), LineupUpdateCounts(), LineupAvailability.ABSENT
    )
    report = await save_lineup_decisions(
        store, result, context=CTX, source=SRC, now=at(0), timer=lambda: next(ticks)
    )
    assert report.elapsed_seconds == 2.5 and report.availability is LineupAvailability.ABSENT
    assert store.apply_calls == []
    assert replace(report, elapsed_seconds=0.0).received == 0
