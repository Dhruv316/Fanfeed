"""A11 step 2: the life of a hold, step by step across simulated polls.

EVERYTHING HERE IS MADE UP (no real feed holds a time series). The record shape is the real
`LiveStateRecord` (no minute, as Flashscore gives it, unless a test says otherwise). `Sim` keeps
the stored states and the `HoldState` the way the real caller will, and logs every write.
"""

from datetime import timedelta

import pytest

from fanfeed.config.live_update import LiveUpdateSettings
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.validate.live_update_flags import LiveFlagCode
from fanfeed.validate.live_update_types import LiveAction, LiveField
from tests.unit.live_update_helpers import INTERNAL, NOW, SOURCE_ID, change, record, stored
from tests.unit.live_update_sim import OTHER_ID, Sim, mystery_record, other

S = MatchStatus
F = LiveFlagCode


def _sim(**state: object) -> Sim:
    """A match stored as live, 4-1 (the score of the real Arsenal v Bournemouth record)."""
    values: dict[str, object] = {"home_score": 4, "away_score": 1}
    values.update(state)
    return Sim({INTERNAL: stored(**values)})


# ---- confirmation by the same source --------------------------------------------------------


def test_var_correction_is_held_then_applied_with_the_score_decrease() -> None:
    sim = _sim()
    first = sim.poll([record(home_score=3, away_score=1)])
    decision = first.decisions[0]
    assert decision.action is LiveAction.HOLD
    assert decision.flag_codes[0] is F.SCORE_DECREASE
    assert decision.pending == (change(LiveField.HOME_SCORE, 3),)
    assert sim.writes == [] and (sim.state.home_score, sim.state.away_score) == (4, 1)
    hold = first.hold_state.holds[0]
    assert (hold.agreeing_polls, hold.since, hold.source) == (1, NOW, Source.FLASHSCORE)

    second = sim.poll([record(home_score=3, away_score=1)])
    decision = second.decisions[0]
    assert decision.action is LiveAction.APPLY
    assert decision.changes == (change(LiveField.HOME_SCORE, 3),)  # against the STORED state
    assert F.SCORE_DECREASE in decision.flag_codes  # what was confirmed
    assert second.hold_state.holds == ()
    assert (sim.state.home_score, sim.state.away_score) == (3, 1)
    assert len(sim.writes) == 1
    assert (second.counts.applied, second.counts.confirmed, second.counts.held) == (1, 1, 0)

    third = sim.poll([record(home_score=3, away_score=1)])
    assert third.decisions[0].action is LiveAction.NO_CHANGE
    assert third.counts.confirmed == 0


def test_glitch_is_held_then_cleared_and_nothing_is_written() -> None:
    sim = _sim()
    glitch = sim.poll([record(home_score=0, away_score=0)])
    assert glitch.decisions[0].action is LiveAction.HOLD
    back = sim.poll([record(home_score=4, away_score=1)])
    decision = back.decisions[0]
    assert decision.action is LiveAction.NO_CHANGE
    assert decision.flag_codes == (F.HOLD_CLEARED, F.MINUTE_UNAVAILABLE)
    assert back.hold_state.holds == ()
    assert back.counts.cleared == 1
    assert sim.writes == []
    # After the clearing, the same glitch starts a NEW hold at one, it is not half confirmed.
    again = sim.poll([record(home_score=0, away_score=0)])
    assert again.decisions[0].action is LiveAction.HOLD
    assert again.hold_state.holds[0].agreeing_polls == 1


def test_a_clean_change_after_a_hold_drops_the_hold_and_is_applied() -> None:
    sim = _sim()
    sim.poll([record(home_score=0, away_score=0)])  # held
    result = sim.poll([record(home_score=5, away_score=1)])  # fine on its own
    decision = result.decisions[0]
    assert decision.action is LiveAction.APPLY
    assert decision.changes == (change(LiveField.HOME_SCORE, 5),)
    assert F.HOLD_CLEARED in decision.flag_codes
    assert result.hold_state.holds == ()
    assert not any(flag.creates_hold for flag in decision.flags)  # not a confirmation
    assert result.counts.confirmed == 0


def test_a_different_suspicious_value_restarts_the_hold_with_the_latest_value() -> None:
    sim = _sim()
    sim.poll([record(home_score=3, away_score=1)])
    second = sim.poll([record(home_score=2, away_score=1)])
    decision = second.decisions[0]
    assert decision.action is LiveAction.HOLD
    assert F.HOLD_RESTARTED in decision.flag_codes
    assert decision.pending == (change(LiveField.HOME_SCORE, 2),)
    hold = second.hold_state.holds[0]
    assert hold.agreeing_polls == 1
    assert hold.since == NOW + timedelta(seconds=15)  # `since` is the poll of the restart
    assert hold.changes == (change(LiveField.HOME_SCORE, 2),)
    assert sim.writes == []
    third = sim.poll([record(home_score=2, away_score=1)])
    assert third.decisions[0].action is LiveAction.APPLY
    assert third.decisions[0].changes == (change(LiveField.HOME_SCORE, 2),)
    assert sim.state.home_score == 2


def test_two_agreeing_polls_do_not_count_across_a_restart_of_the_value() -> None:
    sim = _sim()
    for value in (3, 2, 3, 2):  # the source keeps changing its mind: never confirmed
        result = sim.poll([record(home_score=value, away_score=1)])
        assert result.decisions[0].action is LiveAction.HOLD
    assert sim.writes == []


@pytest.mark.parametrize("polls", [2, 3, 5])
def test_the_configured_agreeing_poll_count_is_used(polls: int) -> None:
    sim = Sim(
        {INTERNAL: stored(home_score=4, away_score=1)},
        settings=LiveUpdateSettings(hold_confirm_polls=polls),
    )
    for number in range(1, polls):
        result = sim.poll([record(home_score=3, away_score=1)])
        decision = result.decisions[0]
        assert decision.action is LiveAction.HOLD, number
        assert result.hold_state.holds[0].agreeing_polls == number
        if number > 1:
            assert F.HOLD_PENDING in decision.flag_codes
        else:
            assert F.HOLD_PENDING not in decision.flag_codes
        assert sim.writes == []
    final = sim.poll([record(home_score=3, away_score=1)])
    assert final.decisions[0].action is LiveAction.APPLY
    assert len(sim.writes) == 1


def test_agreeing_polls_with_three_and_a_clear_in_between_start_again() -> None:
    sim = Sim(
        {INTERNAL: stored(home_score=4, away_score=1)},
        settings=LiveUpdateSettings(hold_confirm_polls=3),
    )
    sim.poll([record(home_score=3, away_score=1)])
    sim.poll([record(home_score=3, away_score=1)])
    sim.poll([record(home_score=4, away_score=1)])  # cleared at agreeing polls 2
    assert sim.poll([record(home_score=3, away_score=1)]).hold_state.holds[0].agreeing_polls == 1
    assert sim.writes == []


def test_several_suspicious_parts_are_one_hold_and_confirmed_as_one_change() -> None:
    # MADE UP: finished 2-1, then twice a live record at 5-0 (backwards, jump, decrease).
    sim = Sim({INTERNAL: stored(status=S.FINISHED, home_score=2, away_score=1)})
    new = record(status=S.LIVE, home_score=5, away_score=0)
    first = sim.poll([new])
    assert first.decisions[0].flag_codes[:3] == (F.STATUS_BACKWARDS, F.SCORE_JUMP, F.SCORE_DECREASE)
    assert len(first.hold_state.holds) == 1
    second = sim.poll([new])
    decision = second.decisions[0]
    assert decision.action is LiveAction.APPLY
    assert {item.field: item.value for item in decision.changes} == {
        LiveField.STATUS: S.LIVE,
        LiveField.HOME_SCORE: 5,
        LiveField.AWAY_SCORE: 0,
    }
    assert {F.STATUS_BACKWARDS, F.SCORE_JUMP, F.SCORE_DECREASE} <= set(decision.flag_codes)
    assert len(sim.writes) == 1  # ONE write for the whole change
    assert (sim.state.status, sim.state.home_score, sim.state.away_score) == (S.LIVE, 5, 0)


def test_a_part_that_changes_between_polls_is_not_an_agreement() -> None:
    sim = Sim({INTERNAL: stored(status=S.FINISHED, home_score=2, away_score=1)})
    sim.poll([record(status=S.LIVE, home_score=5, away_score=0)])
    second = sim.poll([record(status=S.LIVE, home_score=6, away_score=0)])
    assert second.decisions[0].action is LiveAction.HOLD
    assert F.HOLD_RESTARTED in second.decisions[0].flag_codes
    assert sim.writes == []


def test_a_confirmed_backwards_status_move_is_accepted() -> None:
    sim = Sim({INTERNAL: stored(status=S.FINISHED, home_score=2, away_score=1)})
    assert sim.poll([record(status=S.LIVE)]).decisions[0].flag_codes[0] is F.STATUS_BACKWARDS
    assert sim.writes == []
    result = sim.poll([record(status=S.LIVE)])
    assert result.decisions[0].action is LiveAction.APPLY
    assert result.decisions[0].changes == (change(LiveField.STATUS, S.LIVE),)
    assert sim.state.status is S.LIVE


# ---- an unknown status (and an impossible minute) is never written --------------------------


def test_an_unknown_status_is_never_applied_even_after_many_repeats() -> None:
    sim = _sim()
    for number in range(1, 12):
        result = sim.poll([mystery_record()], [mystery_record(OTHER_ID, Source.SCORES365)])
        decision = result.decisions[0]
        assert decision.action is LiveAction.HOLD, number
        assert F.STATUS_UNKNOWN in decision.flag_codes
        assert decision.changes == ()
        assert result.hold_state.holds[0].agreeing_polls == number
        if number > 1:
            assert F.HOLD_PENDING in decision.flag_codes
    assert sim.writes == [] and sim.state.status is S.LIVE


def test_an_unknown_status_hold_expires_and_starts_again_never_applied() -> None:
    sim = _sim()
    sim.poll([mystery_record()])
    sim.poll([mystery_record()], advance=400)
    result = sim.poll([mystery_record()])
    decision = result.decisions[0]
    assert decision.action is LiveAction.HOLD
    assert {F.STATUS_UNKNOWN, F.HOLD_EXPIRED} <= set(decision.flag_codes)
    assert result.hold_state.holds[0].agreeing_polls == 1
    assert sim.writes == []


def test_an_impossible_minute_is_never_applied_either() -> None:
    sim = _sim(minute=60)
    new = record(home_score=4, away_score=1, minute=200)
    for _ in range(6):
        assert sim.poll([new]).decisions[0].action is LiveAction.HOLD
    assert sim.poll([new], [other(home_score=4, away_score=1, minute=200)]).decisions[0].action is (
        LiveAction.HOLD
    )
    assert sim.writes == [] and sim.state.minute == 60


def test_a_status_unknown_next_to_other_parts_blocks_the_whole_change() -> None:
    sim = _sim()
    bad = mystery_record().model_copy(update={"home_score": 9, "away_score": 9})
    for _ in range(4):
        assert sim.poll([bad]).decisions[0].action is LiveAction.HOLD
    assert sim.writes == []


# ---- expiry ---------------------------------------------------------------------------------


def test_a_hold_is_confirmed_exactly_at_the_expiry_and_expires_one_second_later() -> None:
    expiry = 300.0
    on_time = _sim()
    on_time.poll([record(home_score=3, away_score=1)], advance=expiry)
    assert (
        on_time.poll([record(home_score=3, away_score=1)]).decisions[0].action is LiveAction.APPLY
    )
    late = _sim()
    late.poll([record(home_score=3, away_score=1)], advance=expiry + 1)
    assert late.poll([record(home_score=3, away_score=1)]).decisions[0].action is LiveAction.HOLD


def test_an_expired_hold_is_dropped_and_the_same_record_starts_a_new_hold() -> None:
    sim = _sim()
    sim.poll([record(home_score=3, away_score=1)], advance=301)
    result = sim.poll([record(home_score=3, away_score=1)])
    decision = result.decisions[0]
    # NOT confirmed by the old hold: the record is judged fresh against the stored state.
    assert decision.action is LiveAction.HOLD
    assert F.HOLD_EXPIRED in decision.flag_codes and F.SCORE_DECREASE in decision.flag_codes
    hold = result.hold_state.holds[0]
    assert (hold.agreeing_polls, hold.since) == (1, NOW + timedelta(seconds=301))
    assert result.counts.expired == 1
    assert sim.writes == []
    # and that new hold can be confirmed by the next poll.
    assert sim.poll([record(home_score=3, away_score=1)]).decisions[0].action is LiveAction.APPLY


def test_an_expired_hold_with_a_clean_record_is_just_dropped() -> None:
    sim = _sim()
    sim.poll([record(home_score=0, away_score=0)], advance=301)
    result = sim.poll([record(home_score=4, away_score=1)])
    decision = result.decisions[0]
    assert decision.action is LiveAction.NO_CHANGE
    assert F.HOLD_EXPIRED in decision.flag_codes and F.HOLD_CLEARED not in decision.flag_codes
    assert result.hold_state.holds == () and result.counts.expired == 1


def test_an_expired_hold_with_a_clean_forward_record_applies_it() -> None:
    sim = _sim()
    sim.poll([record(home_score=0, away_score=0)], advance=301)
    result = sim.poll([record(home_score=5, away_score=1)])
    assert result.decisions[0].action is LiveAction.APPLY
    assert F.HOLD_EXPIRED in result.decisions[0].flag_codes
    assert sim.state.home_score == 5


def test_an_expired_hold_of_a_match_that_is_not_in_the_poll_is_dropped_and_counted() -> None:
    sim = Sim(
        {"a": stored(match_id="a", home_score=4, away_score=1), "b": stored(match_id="b")},
        id_map={"sa": "a", "sb": "b"},
    )
    sim.poll([record(match_id="sa", home_score=3, away_score=1)], advance=301)
    result = sim.poll([record(match_id="sb")])
    assert result.hold_state.holds == () and result.counts.expired == 1


def test_expiry_follows_the_setting() -> None:
    settings = LiveUpdateSettings(hold_expiry_seconds=60)
    sim = Sim({INTERNAL: stored(home_score=4, away_score=1)}, settings=settings)
    sim.poll([record(home_score=3, away_score=1)], advance=61)
    assert F.HOLD_EXPIRED in sim.poll([record(home_score=3, away_score=1)]).decisions[0].flag_codes


# ---- the other source -----------------------------------------------------------------------


def test_one_agreeing_record_of_the_other_source_confirms_at_once() -> None:
    sim = Sim(settings=LiveUpdateSettings(hold_confirm_polls=5))
    sim.states[INTERNAL] = stored(home_score=4, away_score=1)
    sim.poll([record(home_score=3, away_score=1)])
    result = sim.poll(
        [record(home_score=3, away_score=1)], [other(home_score=3, away_score=1, minute=70)]
    )
    decision = result.decisions[0]
    assert decision.action is LiveAction.APPLY
    assert F.CONFIRMED_BY_OTHER_SOURCE in decision.flag_codes
    assert decision.changes == (change(LiveField.HOME_SCORE, 3),)
    assert result.hold_state.holds == () and result.counts.confirmed == 1
    assert sim.state.home_score == 3


def test_the_other_source_confirms_when_the_feed_has_no_record_of_the_match() -> None:
    sim = _sim()
    sim.poll([record(home_score=3, away_score=1)])
    seen = other(home_score=3, away_score=1)
    result = sim.poll([], [seen])  # the primary feed is empty this poll
    assert len(result.decisions) == 1
    decision = result.decisions[0]
    assert (decision.source_match_id, decision.match_id) == (OTHER_ID, INTERNAL)
    assert decision.action is LiveAction.APPLY
    assert decision.flag_codes == (
        F.SCORE_DECREASE,
        F.CONFIRMED_BY_OTHER_SOURCE,
        F.MINUTE_UNAVAILABLE,
    )
    assert (sim.state.home_score, sim.state.source) == (3, Source.SCORES365)
    assert result.hold_state.holds == () and result.counts.confirmed == 1
    assert F.EMPTY_FEED in [flag.code for flag in result.flags]


def test_the_agreement_with_the_other_source_ignores_its_minute() -> None:
    # The fallback has a minute and Flashscore has none: the values that count are the same.
    sim = _sim()
    sim.poll([record(home_score=3, away_score=1)])
    result = sim.poll([], [other(home_score=3, away_score=1, minute=71)])
    assert result.decisions[0].action is LiveAction.APPLY
    assert {item.field for item in result.decisions[0].changes} == {
        LiveField.HOME_SCORE,
        LiveField.MINUTE,
    }


@pytest.mark.parametrize(
    "confirming",
    [
        other(home_score=9, away_score=9),  # another value
        other(home_score=4, away_score=1),  # the stored value: does NOT clear the hold
        other(home_score=2, away_score=1),  # another decrease
        other(status=S.FINISHED, home_score=3, away_score=1),  # another status too
    ],
)
def test_a_confirming_record_that_does_not_agree_changes_nothing(confirming: object) -> None:
    sim = _sim()
    first = sim.poll([record(home_score=3, away_score=1)])
    result = sim.poll([], [confirming])  # type: ignore[list-item]
    assert result.decisions == ()
    assert result.hold_state.holds == first.hold_state.holds
    assert sim.writes == []


def test_a_confirming_record_without_a_hold_does_nothing() -> None:
    sim = _sim()
    result = sim.poll([record(home_score=4, away_score=1)], [other(home_score=3, away_score=1)])
    assert result.decisions[0].action is LiveAction.NO_CHANGE
    assert sim.writes == [] and result.hold_state.holds == ()


def test_an_unmapped_confirming_record_is_ignored() -> None:
    sim = _sim()
    sim.poll([record(home_score=3, away_score=1)])
    result = sim.poll([], [other(match_id="nobody", home_score=3, away_score=1)])
    assert result.decisions == () and len(result.hold_state.holds) == 1


def test_the_primary_record_wins_when_it_disagrees_with_the_other_source() -> None:
    sim = _sim()
    sim.poll([record(home_score=3, away_score=1)])
    result = sim.poll([record(home_score=0, away_score=0)], [other(home_score=3, away_score=1)])
    assert result.decisions[0].action is LiveAction.HOLD
    assert F.HOLD_RESTARTED in result.decisions[0].flag_codes
    assert sim.writes == []


def test_the_primary_record_that_went_back_clears_even_if_the_other_source_agrees() -> None:
    sim = _sim()
    sim.poll([record(home_score=3, away_score=1)])
    result = sim.poll([record(home_score=4, away_score=1)], [other(home_score=3, away_score=1)])
    assert result.decisions[0].action is LiveAction.NO_CHANGE
    assert F.HOLD_CLEARED in result.decisions[0].flag_codes and sim.writes == []


def test_a_record_of_another_source_than_the_hold_confirms_like_a_confirming_record() -> None:
    # A19 may switch the polled source: the new source's agreeing record confirms at once.
    sim = _sim()
    sim.poll([record(home_score=3, away_score=1)])
    sim.id_map["f-1"] = INTERNAL
    result = sim.poll([other(match_id="f-1", home_score=3, away_score=1)])
    assert result.decisions[0].action is LiveAction.APPLY
    assert F.CONFIRMED_BY_OTHER_SOURCE in result.decisions[0].flag_codes


def test_the_other_source_cannot_confirm_a_hold_that_has_expired() -> None:
    sim = _sim()
    sim.poll([record(home_score=3, away_score=1)], advance=301)
    result = sim.poll([], [other(home_score=3, away_score=1)])
    assert result.decisions == () and result.counts.expired == 1 and sim.writes == []


def test_the_hold_of_a_match_that_is_not_in_the_poll_is_kept() -> None:
    sim = _sim()
    first = sim.poll([record(home_score=3, away_score=1)])
    second = sim.poll([record(match_id="zz")])  # some other record; this match is absent
    assert second.hold_state.holds == first.hold_state.holds


# ---- restart safety -------------------------------------------------------------------------


@pytest.mark.parametrize("polls", [2, 3, 5])
@pytest.mark.parametrize("restart_after", [1, 2, 3])
def test_a_restart_in_the_middle_of_a_hold_only_delays(polls: int, restart_after: int) -> None:
    settings = LiveUpdateSettings(hold_confirm_polls=polls)
    sim = Sim({INTERNAL: stored(home_score=4, away_score=1)}, settings=settings)
    new = record(home_score=3, away_score=1)
    applied_at = None
    for number in range(1, restart_after + polls + 2):
        result = sim.poll([new])
        if number == restart_after:
            sim.restart()  # the memory is lost right after this poll
        if result.decisions[0].action is LiveAction.APPLY and applied_at is None:
            applied_at = number
        if applied_at is None:
            assert sim.writes == [], number  # nothing wrong is ever written
    if restart_after < polls:
        # the polls before the restart do not count: N polls AFTER the restart are needed
        assert applied_at == restart_after + polls
    else:
        assert applied_at == polls  # confirmed before the restart happened
    assert (sim.state.home_score, sim.state.away_score) == (3, 1)  # only the right value


def test_after_a_restart_the_first_poll_creates_a_fresh_hold() -> None:
    sim = _sim()
    sim.poll([record(home_score=3, away_score=1)])
    sim.restart()
    result = sim.poll([record(home_score=3, away_score=1)])
    assert result.decisions[0].action is LiveAction.HOLD
    assert F.HOLD_PENDING not in result.decisions[0].flag_codes
    assert result.hold_state.holds[0].agreeing_polls == 1
    assert sim.writes == []


def test_a_restart_never_writes_a_value_a_clean_poll_would_not() -> None:
    # The lost hold of a glitch: the next poll is simply judged against the stored state.
    sim = _sim()
    sim.poll([record(home_score=0, away_score=0)])
    sim.restart()
    result = sim.poll([record(home_score=4, away_score=1)])
    assert result.decisions[0].action is LiveAction.NO_CHANGE
    assert sim.writes == []


# ---- the source of the last update ----------------------------------------------------------


def test_the_source_of_a_change_confirmed_by_the_same_source_stays_that_source() -> None:
    sim = _sim()
    sim.states[INTERNAL] = stored(home_score=4, away_score=1, source=Source.SCORES365)
    sim.poll([record(home_score=3, away_score=1)])
    sim.poll([record(home_score=3, away_score=1)])
    assert sim.state.source is Source.FLASHSCORE  # the caller writes the record's source
    assert sim.id_map[SOURCE_ID] == INTERNAL
