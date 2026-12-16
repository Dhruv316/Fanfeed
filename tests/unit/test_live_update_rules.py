"""A11 step 1: the per-record rules of `decide_live_update`. Offline, pure, MADE UP data.

Every stored state and record here is MADE UP (labeled by this module); the record shape is the
real `LiveStateRecord`. A real Flashscore record never carries a minute, so the minute tests build
records that DO carry one on purpose (made up).
"""

import copy
import re
import socket
import time
from datetime import timedelta
from pathlib import Path
from typing import cast
from unittest.mock import patch

import pytest

from fanfeed.config.live_update import LiveUpdateSettings
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.sources.records import LiveStateRecord
from fanfeed.validate.fixture_flags import FlagSeverity
from fanfeed.validate.live_status_order import (
    STATUS_FORWARD,
    TERMINAL_STATUSES,
    StatusMove,
    classify_status_move,
)
from fanfeed.validate.live_update import decide_live_update
from fanfeed.validate.live_update_flags import LIVE_FLAG_RULES, LiveFlag, LiveFlagCode
from fanfeed.validate.live_update_types import (
    HoldState,
    LiveAction,
    LiveField,
    PendingHold,
    StoredLiveState,
)
from tests.unit.live_update_helpers import (
    INTERNAL,
    KICKOFF,
    NOW,
    SETTINGS,
    SOURCE_ID,
    apply_decision,
    change,
    decide,
    only,
    record,
    stored,
)

S = MatchStatus
F = LiveFlagCode

# ---- the status transition table: one test per cell (7 x 7), written out independently --------

FORWARD_CELLS = {
    (S.NOT_STARTED, S.LIVE),
    (S.NOT_STARTED, S.HALF_TIME),
    (S.NOT_STARTED, S.FINISHED),
    (S.NOT_STARTED, S.POSTPONED),
    (S.NOT_STARTED, S.CANCELLED),
    (S.NOT_STARTED, S.ABANDONED),
    (S.LIVE, S.HALF_TIME),
    (S.LIVE, S.FINISHED),
    (S.LIVE, S.POSTPONED),
    (S.LIVE, S.CANCELLED),
    (S.LIVE, S.ABANDONED),
    (S.HALF_TIME, S.LIVE),
    (S.HALF_TIME, S.FINISHED),
}
ALL_CELLS = [(old, new) for old in MatchStatus for new in MatchStatus]


def _kind(old: MatchStatus, new: MatchStatus) -> str:
    if old == new:
        return "same"
    return "forward" if (old, new) in FORWARD_CELLS else "backward"


@pytest.mark.parametrize(("old", "new"), ALL_CELLS, ids=[f"{o}>{n}" for o, n in ALL_CELLS])
def test_status_table_cell(old: MatchStatus, new: MatchStatus) -> None:
    result = only(decide(stored(status=old), record(status=new)))
    kind = _kind(old, new)
    assert classify_status_move(old, new).value == kind
    if kind == "same":
        assert result.action is LiveAction.NO_CHANGE
        assert result.changes == ()
    elif kind == "forward":
        assert result.action is LiveAction.APPLY
        assert result.changes == (change(LiveField.STATUS, new),)
        assert not any(flag.creates_hold for flag in result.flags)
    else:
        assert classify_status_move(old, new) is StatusMove.BACKWARD
        assert result.action is LiveAction.HOLD
        assert result.changes == ()
        assert F.STATUS_BACKWARDS in result.flag_codes
        assert result.pending == (change(LiveField.STATUS, new),)


def test_table_covers_every_status_of_the_a02_enum() -> None:
    assert set(STATUS_FORWARD) == set(MatchStatus)
    assert set(TERMINAL_STATUSES) == {S.FINISHED, S.POSTPONED, S.CANCELLED, S.ABANDONED}
    forward = {(old, new) for old, targets in STATUS_FORWARD.items() for new in targets}
    assert forward == FORWARD_CELLS


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (S.FINISHED, S.LIVE),
        (S.LIVE, S.NOT_STARTED),
        (S.POSTPONED, S.NOT_STARTED),
        (S.FINISHED, S.NOT_STARTED),
        (S.CANCELLED, S.LIVE),
        (S.ABANDONED, S.LIVE),
        (S.HALF_TIME, S.NOT_STARTED),
        (S.FINISHED, S.POSTPONED),
    ],
)
def test_the_named_forbidden_moves_are_held(old: MatchStatus, new: MatchStatus) -> None:
    result = only(decide(stored(status=old), record(status=new)))
    assert result.action is LiveAction.HOLD
    assert result.flag_codes[0] is F.STATUS_BACKWARDS


def test_unknown_new_status_is_held_and_never_written() -> None:
    # MADE UP: a status the table does not know (model_construct skips the enum check).
    mystery = LiveStateRecord.model_construct(
        source=Source.FLASHSCORE,
        fetched_at=NOW,
        match_id=SOURCE_ID,
        status=cast(MatchStatus, "mystery"),
        raw_status=None,
        minute=None,
        added_time=None,
        home_score=None,
        away_score=None,
    )
    result = decide(stored(), mystery)
    decision = only(result)
    assert decision.action is LiveAction.HOLD
    assert F.STATUS_UNKNOWN in decision.flag_codes
    assert decision.changes == ()
    assert len(result.hold_state.holds) == 1


def test_unknown_stored_status_is_held() -> None:
    odd = stored(status=cast(MatchStatus, "mystery"))
    decision = only(decide(odd, record(status=S.LIVE)))
    assert decision.action is LiveAction.HOLD
    assert F.STATUS_UNKNOWN in decision.flag_codes
    assert classify_status_move(cast(MatchStatus, "mystery"), S.LIVE) is StatusMove.UNKNOWN


# ---- scores -------------------------------------------------------------------------------------


@pytest.mark.parametrize(("home", "away"), [(2, 0), (1, 1), (3, 0), (2, 2), (1, 2)])
def test_score_increase_up_to_the_jump_is_accepted(home: int, away: int) -> None:
    state = stored(home_score=1, away_score=0)
    decision = only(decide(state, record(home_score=home, away_score=away)))
    assert decision.action is LiveAction.APPLY
    assert F.SCORE_JUMP not in decision.flag_codes


def test_score_jump_of_exactly_the_setting_is_accepted_one_more_is_held() -> None:
    state = stored(home_score=1, away_score=0)
    accepted = only(decide(state, record(home_score=3, away_score=0)))
    assert accepted.action is LiveAction.APPLY
    held = only(decide(state, record(home_score=4, away_score=0)))
    assert held.action is LiveAction.HOLD
    assert [f for f in held.flag_codes if f.value.startswith("score")] == [F.SCORE_JUMP]


def test_score_jump_follows_the_setting() -> None:
    state = stored(home_score=0, away_score=0)
    tight = LiveUpdateSettings(max_score_jump=1)
    assert only(decide(state, record(home_score=2, away_score=0), settings=tight)).action is (
        LiveAction.HOLD
    )
    assert only(decide(state, record(home_score=2, away_score=0))).action is LiveAction.APPLY


def test_score_decrease_is_held() -> None:
    # MADE UP: a goal disallowed by VAR really lowers the score; it is held, not written.
    state = stored(home_score=2, away_score=1)
    result = decide(state, record(home_score=1, away_score=1))
    decision = only(result)
    assert decision.action is LiveAction.HOLD
    assert F.SCORE_DECREASE in decision.flag_codes
    assert decision.changes == ()
    assert decision.pending == (change(LiveField.HOME_SCORE, 1),)
    assert result.hold_state.holds[0].flags == (F.SCORE_DECREASE,)


def test_score_before_start_is_held() -> None:
    decision = only(
        decide(
            stored(status=S.NOT_STARTED), record(status=S.NOT_STARTED, home_score=0, away_score=0)
        )
    )
    assert decision.action is LiveAction.HOLD
    assert decision.flag_codes == (F.SCORE_BEFORE_START,)


def test_first_score_is_accepted_without_a_jump_check() -> None:
    # The real live feed joins Arsenal v Bournemouth at 4-1: stored score is empty.
    decision = only(decide(stored(status=S.NOT_STARTED), record(home_score=4, away_score=1)))
    assert decision.action is LiveAction.APPLY
    assert decision.changes == (
        change(LiveField.STATUS, S.LIVE),
        change(LiveField.HOME_SCORE, 4),
        change(LiveField.AWAY_SCORE, 1),
    )


def test_score_above_the_parser_bound_is_a_jump_even_from_nothing() -> None:
    decision = only(decide(stored(status=S.NOT_STARTED), record(home_score=26, away_score=0)))
    assert decision.action is LiveAction.HOLD
    assert F.SCORE_JUMP in decision.flag_codes


def test_record_without_a_score_never_erases_the_stored_score() -> None:
    decision = only(decide(stored(home_score=1, away_score=0), record(status=S.POSTPONED)))
    assert decision.changes == (change(LiveField.STATUS, S.POSTPONED),)


# ---- minute (made up records that carry a minute) -----------------------------------------------


def test_minute_forward_is_accepted() -> None:
    decision = only(decide(stored(minute=40), record(minute=41)))
    assert decision.action is LiveAction.APPLY
    assert decision.changes == (change(LiveField.MINUTE, 41),)
    assert F.MINUTE_UNAVAILABLE not in decision.flag_codes


@pytest.mark.parametrize(("new", "held"), [(58, False), (57, True), (60, False), (59, False)])
def test_minute_regress_beyond_the_tolerance_is_held(new: int, held: bool) -> None:
    decision = only(decide(stored(minute=60), record(minute=new)))
    assert (decision.action is LiveAction.HOLD) is held
    if held:
        assert decision.flag_codes == (F.MINUTE_REGRESS,)


def test_minute_regress_counts_added_time() -> None:
    state = stored(minute=45, added_time=3)  # clock 48
    assert only(decide(state, record(minute=46))).action is LiveAction.APPLY  # 46 is not < 46
    assert only(decide(state, record(minute=45))).action is LiveAction.HOLD


def test_minute_regress_is_only_checked_within_the_same_status() -> None:
    state = stored(status=S.HALF_TIME, minute=45)
    decision = only(decide(state, record(status=S.LIVE, minute=40)))
    assert F.MINUTE_REGRESS not in decision.flag_codes


@pytest.mark.parametrize(
    ("minute", "added", "held"),
    [(130, None, False), (131, None, True), (125, 6, True), (90, 5, False)],
)
def test_impossible_minute_is_held(minute: int, added: int | None, held: bool) -> None:
    decision = only(decide(stored(), record(minute=minute, added_time=added)))
    assert (decision.action is LiveAction.HOLD) is held
    if held:
        assert F.MINUTE_IMPOSSIBLE in decision.flag_codes


def test_live_record_without_a_minute_is_accepted_and_flagged_for_information() -> None:
    real_shape = record(home_score=0, away_score=1)
    state = stored(status=S.NOT_STARTED)
    result = decide(state, real_shape)
    decision = only(result)
    assert decision.action is LiveAction.APPLY
    assert F.MINUTE_UNAVAILABLE in decision.flag_codes
    assert all(flag.severity is FlagSeverity.WARNING for flag in decision.flags)
    assert result.hold_state.holds == ()


def test_record_without_minute_leaves_the_stored_minute_alone() -> None:
    decision = only(decide(stored(minute=50, added_time=2), record()))
    assert decision.action is LiveAction.NO_CHANGE
    assert decision.changes == ()
    assert decision.flag_codes == (F.MINUTE_UNAVAILABLE,)


def test_minute_missing_for_half_time_is_not_flagged() -> None:
    decision = only(decide(stored(), record(status=S.HALF_TIME)))
    assert F.MINUTE_UNAVAILABLE not in decision.flag_codes


def test_added_time_is_a_real_change_when_the_record_has_a_minute() -> None:
    cleared = only(decide(stored(minute=45, added_time=2), record(minute=46)))
    assert cleared.changes == (
        change(LiveField.MINUTE, 46),
        change(LiveField.ADDED_TIME, None),
    )
    added = only(decide(stored(minute=45), record(minute=45, added_time=2)))
    assert added.changes == (change(LiveField.ADDED_TIME, 2),)


# ---- kickoff sanity -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kickoff_offset", "flagged"),
    [
        (timedelta(hours=-4), False),
        (timedelta(hours=-4, seconds=-1), True),
        (timedelta(hours=-10), True),
        (timedelta(hours=1), False),
        (timedelta(hours=1, seconds=1), True),
        (timedelta(hours=5), True),
    ],
)
@pytest.mark.parametrize("status", [S.LIVE, S.HALF_TIME])
def test_kickoff_sanity_flag(kickoff_offset: timedelta, flagged: bool, status: MatchStatus) -> None:
    state = stored(status=status, kickoff_utc=NOW + kickoff_offset)
    decision = only(decide(state, record(status=status, minute=30)))
    assert (F.KICKOFF_SUSPECT in decision.flag_codes) is flagged
    assert decision.action is LiveAction.NO_CHANGE or decision.action is LiveAction.APPLY
    assert not any(flag.creates_hold for flag in decision.flags)


def test_kickoff_sanity_is_not_checked_for_other_statuses() -> None:
    long_ago = stored(status=S.LIVE, kickoff_utc=NOW - timedelta(days=2))
    assert F.KICKOFF_SUSPECT not in only(decide(long_ago, record(status=S.FINISHED))).flag_codes
    future = stored(status=S.NOT_STARTED, kickoff_utc=NOW + timedelta(days=2))
    assert only(decide(future, record(status=S.NOT_STARTED))).flag_codes == ()


def test_kickoff_age_follows_the_setting() -> None:
    state = stored(kickoff_utc=NOW - timedelta(hours=5))
    wide = LiveUpdateSettings(live_kickoff_max_age_hours=6)
    assert F.KICKOFF_SUSPECT not in only(decide(state, record(minute=30), settings=wide)).flag_codes
    assert F.KICKOFF_SUSPECT in only(decide(state, record(minute=30))).flag_codes


# ---- one hold with all flags; information never holds -------------------------------------------


def test_several_suspicious_parts_make_one_hold_with_all_flags() -> None:
    # MADE UP: finished 2-1, then a live record at 5-0 with minute 200.
    state = stored(status=S.FINISHED, home_score=2, away_score=1)
    result = decide(state, record(status=S.LIVE, home_score=5, away_score=0, minute=200))
    decision = only(result)
    assert decision.action is LiveAction.HOLD
    assert decision.flag_codes == (
        F.STATUS_BACKWARDS,
        F.SCORE_JUMP,
        F.SCORE_DECREASE,
        F.MINUTE_IMPOSSIBLE,
    )
    assert decision.changes == ()
    assert len(result.hold_state.holds) == 1
    hold = result.hold_state.holds[0]
    assert hold.flags == decision.flag_codes
    assert hold.match_id == INTERNAL
    assert hold.since == NOW
    assert hold.agreeing_polls == 1
    assert hold.source is Source.FLASHSCORE
    assert hold.changes == decision.pending
    assert {item.field for item in hold.changes} == set(LiveField) - {LiveField.ADDED_TIME}


def test_information_flags_stay_information_next_to_a_hold() -> None:
    state = stored(status=S.FINISHED, kickoff_utc=NOW - timedelta(days=1))
    decision = only(decide(state, record(status=S.LIVE)))
    assert decision.action is LiveAction.HOLD
    held_on = [flag.code for flag in decision.flags if flag.creates_hold]
    assert held_on == [F.STATUS_BACKWARDS]
    assert {F.MINUTE_UNAVAILABLE, F.KICKOFF_SUSPECT} <= set(decision.flag_codes)


def test_information_flags_never_create_a_hold() -> None:
    state = stored(kickoff_utc=NOW - timedelta(days=1))
    result = decide(state, record(home_score=1, away_score=0))
    decision = only(result)
    assert decision.action is LiveAction.APPLY
    assert set(decision.flag_codes) == {F.MINUTE_UNAVAILABLE, F.KICKOFF_SUSPECT}
    assert result.hold_state.holds == ()


def test_a_hold_is_never_an_apply() -> None:
    for new in (
        record(status=S.NOT_STARTED),
        record(home_score=9, away_score=0),
        record(minute=500),
    ):
        decision = only(decide(stored(home_score=0, away_score=0, minute=10), new))
        assert decision.action is LiveAction.HOLD
        assert decision.changes == ()


# ---- existing hold (step 1 had a TEMPORARY `hold_pending` test here; replaced in step 2) --------


def test_a_clean_record_next_to_a_pending_hold_drops_the_hold_and_applies() -> None:
    # Step 1 returned the pending value unchanged (`hold_pending`). Step 2 judges the record: a
    # clean forward record (3-1 after 2-1) is fine on its own, so the old hold is dropped
    # (`hold_cleared`) and the record is applied. The full hold flow is in test_live_update_holds.
    pending_change = (change(LiveField.HOME_SCORE, 1),)
    pending = PendingHold(
        match_id=INTERNAL,
        changes=pending_change,
        flags=(F.SCORE_DECREASE,),
        since=NOW - timedelta(seconds=15),
        agreeing_polls=1,
        source=Source.FLASHSCORE,
    )
    incoming = HoldState(holds=(pending,))
    result = decide(
        stored(home_score=2, away_score=1), record(home_score=3, away_score=1), incoming
    )
    decision = only(result)
    assert decision.action is LiveAction.APPLY
    assert decision.changes == (change(LiveField.HOME_SCORE, 3),)
    assert F.HOLD_CLEARED in decision.flag_codes
    assert result.hold_state.holds == ()


# ---- change detection ----------------------------------------------------------------------------


def test_apply_lists_exactly_the_changed_fields() -> None:
    state = stored(minute=10, home_score=1, away_score=0)
    decision = only(decide(state, record(minute=11, home_score=1, away_score=1)))
    assert decision.action is LiveAction.APPLY
    assert decision.changes == (
        change(LiveField.MINUTE, 11),
        change(LiveField.AWAY_SCORE, 1),
    )


def test_a_source_only_difference_is_no_change() -> None:
    state = stored(source=Source.SCORES365, home_score=1, away_score=0)
    decision = only(decide(state, record(home_score=1, away_score=0)))
    assert decision.action is LiveAction.NO_CHANGE
    assert decision.changes == ()


def test_feeding_the_same_record_again_gives_no_change() -> None:
    state = stored(status=S.NOT_STARTED)
    new = record(home_score=2, away_score=1)
    first = only(decide(state, new))
    assert first.action is LiveAction.APPLY
    after = apply_decision(state, first, new)
    assert only(decide(after, new)).action is LiveAction.NO_CHANGE


# ---- unmapped ------------------------------------------------------------------------------------


def test_unmapped_record_is_skipped_counted_and_never_applied() -> None:
    state = stored()
    known = record(home_score=1, away_score=0)
    stranger = record(match_id="nobody", home_score=3, away_score=3)
    result = decide_live_update(
        {state.match_id: state},
        [stranger, known],
        {SOURCE_ID: INTERNAL},
        HoldState(),
        [],
        NOW,
        SETTINGS,
    )
    first, second = result.decisions
    assert (first.source_match_id, first.action, first.match_id) == (
        "nobody",
        LiveAction.SKIP,
        None,
    )
    assert first.flag_codes == (F.UNMAPPED_MATCH,)
    assert first.changes == () and first.pending is None
    assert second.action is LiveAction.APPLY
    assert (result.counts.skipped, result.counts.unmapped, result.counts.applied) == (1, 1, 1)
    assert result.hold_state == HoldState()


def test_mapped_match_without_a_stored_state_is_skipped_too() -> None:
    result = decide_live_update(
        {}, [record()], {SOURCE_ID: INTERNAL}, HoldState(), [], NOW, SETTINGS
    )
    decision = only(result)
    assert decision.action is LiveAction.SKIP
    assert decision.match_id == INTERNAL
    assert result.counts.unmapped == 1


def test_counts_add_up() -> None:
    states = {
        "a": stored(match_id="a"),
        "b": stored(match_id="b", home_score=2, away_score=0),
        "c": stored(match_id="c", home_score=0, away_score=0),
    }
    records = [
        record(match_id="sa", home_score=1, away_score=0),  # apply
        record(match_id="sb", home_score=1, away_score=0),  # hold (decrease)
        record(match_id="sc", home_score=0, away_score=0),  # no change
        record(match_id="sx"),  # unmapped
    ]
    ids = {"sa": "a", "sb": "b", "sc": "c"}
    result = decide_live_update(states, records, ids, HoldState(), [], NOW, SETTINGS)
    counts = result.counts
    assert (counts.applied, counts.held, counts.no_change, counts.skipped) == (1, 1, 1, 1)
    assert (counts.rejected, counts.unmapped) == (0, 1)
    assert [d.source_match_id for d in result.decisions] == ["sa", "sb", "sc", "sx"]


# ---- wiring mistakes -----------------------------------------------------------------------------


def test_wiring_mistakes_raise() -> None:
    state = stored()
    ids = {SOURCE_ID: INTERNAL}
    args = ({state.match_id: state},)
    naive = NOW.replace(tzinfo=None)
    with pytest.raises(ValueError, match="timezone-aware"):
        decide_live_update(*args, [record()], ids, HoldState(), [], naive, SETTINGS)
    with pytest.raises(ValueError, match="one source"):
        mixed = [record(), record(match_id="s2", source=Source.SCORES365)]
        decide_live_update(*args, mixed, ids, HoldState(), [], NOW, SETTINGS)
    with pytest.raises(ValueError, match="twice"):
        decide_live_update(*args, [record(), record()], ids, HoldState(), [], NOW, SETTINGS)
    with pytest.raises(ValueError, match="one internal match"):
        two = [record(), record(match_id="s2")]
        decide_live_update(*args, two, {**ids, "s2": INTERNAL}, HoldState(), [], NOW, SETTINGS)


def test_confirming_records_are_accepted_and_not_used_in_step_1() -> None:
    state = stored(home_score=1, away_score=0)
    other = record(source=Source.SCORES365, home_score=9, away_score=9)
    plain = decide(state, record(home_score=2, away_score=0))
    with_other = decide_live_update(
        {state.match_id: state},
        [record(home_score=2, away_score=0)],
        {SOURCE_ID: INTERNAL},
        HoldState(),
        [other],
        NOW,
        SETTINGS,
    )
    assert plain == with_other


# ---- determinism, no mutation, no network, no clock ---------------------------------------------


def _busy_call() -> tuple[object, ...]:
    states = {
        "a": stored(match_id="a", home_score=2, away_score=1, minute=60),
        "b": stored(match_id="b", status=S.NOT_STARTED),
    }
    records = [
        record(match_id="sa", home_score=1, away_score=1, minute=61),
        record(match_id="sb", home_score=1, away_score=0),
        record(match_id="sz"),
    ]
    ids = {"sa": "a", "sb": "b"}
    pending = PendingHold(
        match_id="zz",
        changes=(change(LiveField.STATUS, S.LIVE),),
        flags=(F.STATUS_BACKWARDS,),
        since=NOW,
        agreeing_polls=1,
        source=Source.FLASHSCORE,
    )
    return states, records, ids, HoldState(holds=(pending,)), [records[0]], NOW, SETTINGS


def test_same_inputs_same_outputs_and_inputs_are_not_mutated() -> None:
    args = _busy_call()
    before = copy.deepcopy(args)
    first = decide_live_update(*args)  # type: ignore[arg-type]
    second = decide_live_update(*args)  # type: ignore[arg-type]
    assert first == second
    assert args == before


def test_no_network_and_no_clock_are_used() -> None:
    def boom(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("the decision function must not use the network or a clock")

    with (
        patch.object(socket, "socket", boom),
        patch.object(time, "time", boom),
        patch.object(time, "monotonic", boom),
    ):
        result = decide_live_update(*_busy_call())  # type: ignore[arg-type]
    assert len(result.decisions) == 3


def test_the_rule_modules_import_no_io_clock_or_random() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "fanfeed"
    names = [
        "validate/live_update.py",
        "validate/live_update_types.py",
        "validate/live_update_flags.py",
        "validate/live_status_order.py",
    ]
    forbidden = re.compile(
        r"^\s*(import|from)\s+(time|random|socket|asyncio|psycopg|sqlite3|secrets|os|requests)\b"
        r"|\.now\(|\.utcnow\(|\.today\(",
        re.MULTILINE,
    )
    for name in names:
        text = (root / name).read_text(encoding="utf-8")
        assert forbidden.search(text) is None, name


# ---- the flag table and the types ----------------------------------------------------------------


def test_flag_table_is_complete_and_safe() -> None:
    assert set(LIVE_FLAG_RULES) == set(LiveFlagCode)
    holds = {code for code, rule in LIVE_FLAG_RULES.items() if rule.creates_hold}
    assert holds == {
        F.STATUS_BACKWARDS,
        F.STATUS_UNKNOWN,
        F.SCORE_JUMP,
        F.SCORE_DECREASE,
        F.SCORE_BEFORE_START,
        F.MINUTE_REGRESS,
        F.MINUTE_IMPOSSIBLE,
    }
    information = {
        code for code, rule in LIVE_FLAG_RULES.items() if rule.severity is FlagSeverity.WARNING
    }
    assert information == {
        F.MINUTE_UNAVAILABLE,
        F.KICKOFF_SUSPECT,
        F.HOLD_PENDING,
        # step 2 codes: information only, never a hold
        F.HOLD_CLEARED,
        F.HOLD_RESTARTED,
        F.HOLD_EXPIRED,
        F.CONFIRMED_BY_OTHER_SOURCE,
        F.MISSING_FROM_FEED,
        F.EMPTY_FEED,
    }
    for code, rule in LIVE_FLAG_RULES.items():
        assert rule.message and "{" not in rule.message, code
        assert not any(ch.isdigit() for ch in rule.message), code
    flag = LiveFlag(F.SCORE_JUMP)
    assert (flag.severity, flag.creates_hold) == (FlagSeverity.ERROR, True)
    assert flag.message == LIVE_FLAG_RULES[F.SCORE_JUMP].message


def test_stored_state_checks_and_hold_state_helpers() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        StoredLiveState("m", S.LIVE, KICKOFF.replace(tzinfo=None), Source.FLASHSCORE)
    with pytest.raises(ValueError, match="both be set"):
        stored(home_score=1)
    with pytest.raises(ValueError, match="needs a minute"):
        stored(added_time=2)
    pending = PendingHold("m", (), (), NOW, 1, Source.FLASHSCORE)
    state = HoldState(holds=(pending,))
    assert state.pending_for("m") is pending
    assert state.pending_for("x") is None
    assert state.absent_polls("m") == 0


def test_stored_state_from_the_a02_match_model() -> None:
    from fanfeed.domain.models import Match

    match = Match(
        id="m-1",
        league_id="l",
        kickoff=KICKOFF,
        home_team_id="h",
        away_team_id="a",
        status=S.LIVE,
        minute=30,
        home_score=1,
        away_score=0,
        source=Source.SCORES365,
        updated_at=NOW,
    )
    view = StoredLiveState.from_match(match)
    assert view == StoredLiveState(
        "m-1", S.LIVE, KICKOFF, Source.SCORES365, minute=30, home_score=1, away_score=0
    )
