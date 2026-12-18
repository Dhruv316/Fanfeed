"""A14 step 2: the decision rules of `decide_event_updates` on MADE UP polls.

Every sequence here is MADE UP (no real sample holds a disallowed goal or an event list that
changes over time) and is built from records shaped like the real ones. The `Sim` helper plays
the caller across polls.
"""

import copy
from datetime import timedelta

import pytest

from fanfeed.config.event_update import EventUpdateSettings
from fanfeed.domain.enums import CardColour, EventStatus, EventType, Source
from fanfeed.sources.records import EventRecord
from fanfeed.validate.event_update_flags import EventFlagCode as F
from fanfeed.validate.event_update_types import (
    EmptyListCount,
    EventAction,
    EventField,
    EventHoldState,
    EventUpdateResult,
    PendingEventHold,
    StoredEvent,
)
from tests.unit.event_update_helpers import (
    AWAY,
    CONTEXT,
    NOW,
    Sim,
    actions,
    card,
    goal,
    stored_from,
    substitution,
)

A = EventAction
G1 = goal(minute=10, player="Alpha One")
G2 = goal(minute=33, team=AWAY, player="Bravo Two")
G3 = goal(minute=55, player="Charlie Three")
G4 = goal(minute=70, team=AWAY, player="Delta Four")
C1 = card(minute=40, player="Echo Five")
S1 = substitution(minute=60, player_on="Foxtrot Six", player_off="Golf Seven")
FULL: list[EventRecord] = [G1, G2, C1, S1]


def _codes(result: EventUpdateResult, index: int = 0) -> list[F]:
    return [flag.code for flag in result.decisions[index].flags]


def _sim(
    *records: EventRecord,
    settings: EventUpdateSettings | None = None,
    source: Source = Source.SCORES365,
) -> Sim:
    sim = Sim(source=source, settings=settings or EventUpdateSettings())
    sim.store = stored_from(sim.context, list(records)) if records else []
    return sim


# ------------------------------------------------------------------ new and same


def test_new_events_are_inserted_valid_in_source_order() -> None:
    sim = Sim()
    result = sim.poll(FULL)
    assert actions(result) == [A.INSERT] * 4
    assert result.counts.inserted == 4
    assert [e.dedupe_key for e in sim.store] == [d.dedupe_key for d in result.decisions]
    assert {e.status for e in sim.store} == {EventStatus.VALID}
    assert {e.source for e in sim.store} == {Source.SCORES365}
    goal_fields = [c.field for c in result.decisions[0].changes]
    assert goal_fields == [
        EventField.TYPE,
        EventField.MINUTE,
        EventField.ADDED_TIME,
        EventField.TEAM_ID,
        EventField.PLAYER_NAME,
        EventField.ASSIST_PLAYER_NAME,
    ]
    assert result.hold_state == EventHoldState()


def test_the_same_list_again_changes_nothing_and_adds_no_duplicate() -> None:
    sim = Sim()
    sim.poll(FULL)
    before = list(sim.store)
    again = sim.poll(FULL)
    assert actions(again) == [A.NO_CHANGE] * 4
    assert again.counts.no_change == 4
    assert sim.store == before
    assert len({e.dedupe_key for e in sim.store}) == 4


def test_a_goal_appears_and_the_next_poll_still_has_it() -> None:
    sim = _sim(G1)
    first = sim.poll([G1, G2])
    assert actions(first) == [A.NO_CHANGE, A.INSERT]
    second = sim.poll([G1, G2])
    assert actions(second) == [A.NO_CHANGE, A.NO_CHANGE]
    assert len(sim.store) == 2


# ------------------------------------------------------------------ changed fields


def test_an_assist_after_the_goal_is_an_update_of_exactly_that_field() -> None:
    # Flashscore keys by incident id, so the assist does not change the key.
    fsid = "g-1"
    sim = Sim(source=Source.FLASHSCORE)
    sim.poll([goal(player="Alpha One", source=Source.FLASHSCORE, incident_id=fsid)])
    key = sim.store[0].dedupe_key
    result = sim.poll(
        [goal(player="Alpha One", assist="Bravo Two", source=Source.FLASHSCORE, incident_id=fsid)]
    )
    (decision,) = result.decisions
    assert decision.action is A.UPDATE
    assert decision.dedupe_key == key
    assert [(c.field, c.value) for c in decision.changes] == [
        (EventField.ASSIST_PLAYER_NAME, "Bravo Two")
    ]
    assert _codes(result) == [F.EVENT_CORRECTED]
    assert sim.store[0].assist_player_name == "Bravo Two"
    assert sim.store[0].source is Source.FLASHSCORE
    assert actions(
        sim.poll(
            [
                goal(
                    player="Alpha One",
                    assist="Bravo Two",
                    source=Source.FLASHSCORE,
                    incident_id=fsid,
                )
            ]
        )
    ) == [A.NO_CHANGE]


def test_a_player_name_correction_under_an_incident_id_key_keeps_the_key() -> None:
    fsid = "g-1"
    sim = Sim(source=Source.FLASHSCORE)
    sim.poll([goal(player="A. One", source=Source.FLASHSCORE, incident_id=fsid)])
    key = sim.store[0].dedupe_key
    result = sim.poll([goal(player="Alpha One", source=Source.FLASHSCORE, incident_id=fsid)])
    assert actions(result) == [A.UPDATE]
    assert [(c.field, c.value) for c in result.decisions[0].changes] == [
        (EventField.PLAYER_NAME, "Alpha One")
    ]
    assert [e.dedupe_key for e in sim.store] == [key]
    assert sim.hold_state == EventHoldState()


def test_a_minute_change_under_an_incident_id_key_is_an_update_of_the_minute() -> None:
    fsid = "g-1"
    sim = Sim(source=Source.FLASHSCORE)
    sim.poll([goal(minute=10, source=Source.FLASHSCORE, incident_id=fsid)])
    result = sim.poll(
        [goal(minute=11, added_time=None, source=Source.FLASHSCORE, incident_id=fsid)]
    )
    assert actions(result) == [A.UPDATE]
    assert [(c.field, c.value) for c in result.decisions[0].changes] == [(EventField.MINUTE, 11)]
    assert len(sim.store) == 1 and sim.store[0].minute == 11


def test_a_card_colour_change_is_an_update_and_the_added_time_can_go_away() -> None:
    fsid = "c-1"
    sim = Sim(source=Source.FLASHSCORE)
    sim.poll(
        [
            card(
                minute=45,
                added_time=2,
                colour=CardColour.YELLOW,
                source=Source.FLASHSCORE,
                incident_id=fsid,
            )
        ]
    )
    result = sim.poll(
        [
            card(
                minute=45,
                added_time=2,
                colour=CardColour.RED,
                source=Source.FLASHSCORE,
                incident_id=fsid,
            )
        ]
    )
    assert [(c.field, c.value) for c in result.decisions[0].changes] == [
        (EventField.COLOUR, CardColour.RED)
    ]
    result = sim.poll(
        [
            card(
                minute=45,
                added_time=None,
                colour=CardColour.RED,
                source=Source.FLASHSCORE,
                incident_id=fsid,
            )
        ]
    )
    assert [(c.field, c.value) for c in result.decisions[0].changes] == [
        (EventField.ADDED_TIME, None)
    ]


def test_a_natural_key_minute_change_is_a_vanish_and_a_new_event_never_a_rewrite() -> None:
    # The known weakness of the natural key: the old key vanishes, a new one appears.
    sim = Sim()
    sim.poll([G1])
    old_key = sim.store[0].dedupe_key
    moved = goal(minute=11, player="Alpha One")
    first = sim.poll([moved])
    assert actions(first) == [A.INSERT, A.HOLD]
    assert first.decisions[1].dedupe_key == old_key
    second = sim.poll([moved])
    assert actions(second) == [A.NO_CHANGE, A.VOID]
    assert sim.status_of(old_key) is EventStatus.VOIDED
    assert len(sim.store) == 2


def test_a_kind_change_under_the_same_key_is_held_then_written() -> None:
    sim = Sim(source=Source.FLASHSCORE)
    sim.poll(
        [goal(player="Alpha One", assist="Bravo Two", source=Source.FLASHSCORE, incident_id="x")]
    )
    key = sim.store[0].dedupe_key
    as_card = card(minute=6, player="Alpha One", source=Source.FLASHSCORE, incident_id="x")
    first = sim.poll([as_card])
    (decision,) = first.decisions
    assert decision.action is A.HOLD and decision.held_action is A.UPDATE
    assert _codes(first) == [F.KIND_CHANGED]
    assert sim.store[0].type is EventType.GOAL
    (hold,) = first.hold_state.holds
    assert hold.held_action is A.UPDATE and hold.agreeing_polls == 1
    assert {c.field for c in hold.changes} >= {EventField.TYPE, EventField.COLOUR}
    second = sim.poll([as_card])
    assert actions(second) == [A.UPDATE]
    assert _codes(second) == [F.KIND_CHANGED, F.EVENT_CORRECTED]
    written = sim.store[0]
    assert written.type is EventType.CARD
    assert written.assist_player_name is None
    assert written.dedupe_key == key
    assert sim.hold_state == EventHoldState()
    assert actions(sim.poll([as_card])) == [A.NO_CHANGE]


def test_a_kind_change_that_goes_back_is_cleared_and_another_value_restarts() -> None:
    fsid = "x"
    sim = Sim(source=Source.FLASHSCORE)
    original = goal(player="Alpha One", source=Source.FLASHSCORE, incident_id=fsid)
    sim.poll([original])
    sim.poll(
        [
            card(
                player="Alpha One",
                colour=CardColour.YELLOW,
                source=Source.FLASHSCORE,
                incident_id=fsid,
            )
        ]
    )
    back = sim.poll([original])
    assert actions(back) == [A.NO_CHANGE] and _codes(back) == [F.HOLD_CLEARED]
    assert back.counts.cleared == 1
    sim.poll(
        [
            card(
                player="Alpha One",
                colour=CardColour.YELLOW,
                source=Source.FLASHSCORE,
                incident_id=fsid,
            )
        ]
    )
    other = sim.poll(
        [
            card(
                player="Alpha One",
                colour=CardColour.RED,
                source=Source.FLASHSCORE,
                incident_id=fsid,
            )
        ]
    )
    assert actions(other) == [A.HOLD] and F.HOLD_RESTARTED in _codes(other)
    assert other.hold_state.holds[0].agreeing_polls == 1
    assert sim.store[0].type is EventType.GOAL


# ------------------------------------------------------------------ disappeared


def test_a_var_correction_is_held_in_the_first_poll_and_voided_in_the_second() -> None:
    sim = _sim(G1, G2)
    key = sim.key_of(G2)
    first = sim.poll([G1])
    assert actions(first) == [A.NO_CHANGE, A.HOLD]
    held = first.decisions[1]
    assert held.dedupe_key == key and held.held_action is A.VOID
    assert [f.code for f in held.flags] == [F.EVENT_VANISHED]
    assert held.changes == ()
    assert sim.status_of(key) is EventStatus.VALID
    assert first.counts.held == 1 and first.counts.voided == 0
    (hold,) = first.hold_state.holds
    assert (hold.dedupe_key, hold.agreeing_polls, hold.since) == (key, 1, sim.now)
    second = sim.poll([G1])
    assert actions(second) == [A.NO_CHANGE, A.VOID]
    assert second.counts.voided == 1 and second.hold_state == EventHoldState()
    assert sim.status_of(key) is EventStatus.VOIDED
    assert len(sim.store) == 2, "an event is never deleted"
    third = sim.poll([G1])
    assert actions(third) == [A.NO_CHANGE]


def test_a_one_poll_glitch_is_held_then_cleared_and_never_voided() -> None:
    sim = _sim(G1, G2)
    key = sim.key_of(G2)
    assert actions(sim.poll([G1])) == [A.NO_CHANGE, A.HOLD]
    back = sim.poll([G1, G2])
    assert actions(back) == [A.NO_CHANGE, A.NO_CHANGE]
    assert _codes(back, 1) == [F.HOLD_CLEARED]
    assert back.counts.cleared == 1
    assert back.hold_state == EventHoldState()
    again = sim.poll([G1])
    assert actions(again) == [A.NO_CHANGE, A.HOLD], "a new vanishing starts at 1 again"
    assert again.hold_state.holds[0].agreeing_polls == 1
    assert sim.status_of(key) is EventStatus.VALID


def test_three_agreeing_polls_are_needed_when_so_configured() -> None:
    sim = _sim(G1, G2, settings=EventUpdateSettings(event_vanish_confirm_polls=3))
    assert actions(sim.poll([G1])) == [A.NO_CHANGE, A.HOLD]
    second = sim.poll([G1])
    assert actions(second) == [A.NO_CHANGE, A.HOLD]
    assert _codes(second, 1) == [F.EVENT_VANISHED, F.HOLD_PENDING]
    assert second.hold_state.holds[0].agreeing_polls == 2
    assert actions(sim.poll([G1])) == [A.NO_CHANGE, A.VOID]


def test_the_hold_expires_and_the_same_poll_starts_a_fresh_round() -> None:
    sim = _sim(G1, G2)
    key = sim.key_of(G2)
    sim.poll([G1])
    late = sim.poll([G1], wait=timedelta(seconds=301))
    assert actions(late) == [A.NO_CHANGE, A.HOLD], "not voided: expiry restarts the count"
    assert _codes(late, 1) == [F.EVENT_VANISHED, F.HOLD_EXPIRED]
    assert late.counts.expired == 1 and late.counts.voided == 0
    (hold,) = late.hold_state.holds
    assert hold.agreeing_polls == 1 and hold.since == sim.now
    assert sim.status_of(key) is EventStatus.VALID
    assert actions(sim.poll([G1])) == [A.NO_CHANGE, A.VOID]


def test_a_hold_exactly_at_the_expiry_is_still_alive() -> None:
    sim = _sim(G1, G2)
    sim.poll([G1])
    edge = sim.poll([G1], wait=timedelta(seconds=300))
    assert actions(edge) == [A.NO_CHANGE, A.VOID]


def test_an_expired_hold_of_an_event_that_is_back_is_dropped_by_age_not_cleared() -> None:
    sim = _sim(G1, G2)
    sim.poll([G1])
    late = sim.poll([G1, G2], wait=timedelta(seconds=400))
    assert actions(late) == [A.NO_CHANGE, A.NO_CHANGE]
    assert _codes(late, 1) == [F.HOLD_EXPIRED]
    assert late.counts.expired == 1 and late.counts.cleared == 0
    assert late.hold_state == EventHoldState()


# ------------------------------------------------------------------ restart safety


def test_a_restart_in_the_middle_of_a_hold_only_delays_the_void() -> None:
    sim = _sim(G1, G2)
    key = sim.key_of(G2)
    sim.poll([G1])
    sim.restart()
    after = sim.poll([G1])
    assert actions(after) == [A.NO_CHANGE, A.HOLD], "held again, not voided early"
    assert sim.status_of(key) is EventStatus.VALID
    assert actions(sim.poll([G1])) == [A.NO_CHANGE, A.VOID]


@pytest.mark.parametrize("confirm", [2, 3, 4])
def test_a_run_that_starts_empty_never_voids_before_the_configured_polls(confirm: int) -> None:
    settings = EventUpdateSettings(event_vanish_confirm_polls=confirm)
    polls = [[G1]] * (2 * confirm + 2)

    def first_void(restart_at: int | None) -> int:
        sim = _sim(G1, G2, settings=settings)
        for number, records in enumerate(polls):
            if number == restart_at:
                sim.restart()
            if A.VOID in actions(sim.poll(records)):
                return number
        raise AssertionError("never voided")

    plain = first_void(None)
    assert plain == confirm - 1
    for restart_at in range(len(polls)):
        late = first_void(restart_at)
        if restart_at > plain:
            assert late == plain, "a restart after the void changes nothing"
        else:
            # The poll after the restart counts as poll 1 again: only a delay, never earlier.
            assert late == max(plain, restart_at + confirm - 1)


def test_a_restart_never_writes_a_wrong_value_with_an_empty_hold_state() -> None:
    sim = _sim(G1, G2)
    sim.restart()
    result = sim.poll([G1])
    assert [d.action for d in result.decisions] == [A.NO_CHANGE, A.HOLD]
    assert not [d for d in result.decisions if d.action in (A.VOID, A.REINSTATE, A.UPDATE)]


# ------------------------------------------------------------------ reappeared


def _voided_goal_sim(settings: EventUpdateSettings | None = None) -> Sim:
    sim = _sim(G1, G2, settings=settings)
    sim.poll([G1])
    sim.poll([G1])
    assert sim.status_of(sim.key_of(G2)) is EventStatus.VOIDED
    return sim


def test_a_voided_goal_that_reappears_is_held_then_reinstated() -> None:
    sim = _voided_goal_sim()
    key = sim.key_of(G2)
    first = sim.poll([G1, G2])
    assert actions(first) == [A.NO_CHANGE, A.HOLD]
    assert first.decisions[1].held_action is A.REINSTATE
    assert _codes(first, 1) == [F.EVENT_REINSTATED_PENDING]
    assert sim.status_of(key) is EventStatus.VOIDED
    second = sim.poll([G1, G2])
    assert actions(second) == [A.NO_CHANGE, A.REINSTATE]
    assert second.counts.reinstated == 1
    assert sim.status_of(key) is EventStatus.VALID
    assert actions(sim.poll([G1, G2])) == [A.NO_CHANGE, A.NO_CHANGE]


def test_a_reappearing_glitch_is_cleared_when_it_goes_away_again() -> None:
    sim = _voided_goal_sim()
    sim.poll([G1, G2])
    gone = sim.poll([G1])
    assert actions(gone) == [A.NO_CHANGE, A.NO_CHANGE]
    assert _codes(gone, 1) == [F.HOLD_CLEARED]
    assert sim.hold_state == EventHoldState()
    assert sim.status_of(sim.key_of(G2)) is EventStatus.VOIDED
    assert actions(sim.poll([G1])) == [A.NO_CHANGE], "a voided missing event has no decision"


def test_a_reinstate_hold_expires_and_the_poll_starts_a_fresh_one() -> None:
    sim = _voided_goal_sim()
    sim.poll([G1, G2])
    late = sim.poll([G1, G2], wait=timedelta(seconds=500))
    assert actions(late) == [A.NO_CHANGE, A.HOLD]
    assert _codes(late, 1) == [F.EVENT_REINSTATED_PENDING, F.HOLD_EXPIRED]
    assert late.counts.expired == 1


def test_a_restart_during_a_reinstate_hold_only_delays_it() -> None:
    sim = _voided_goal_sim()
    sim.poll([G1, G2])
    sim.restart()
    assert actions(sim.poll([G1, G2])) == [A.NO_CHANGE, A.HOLD]
    assert actions(sim.poll([G1, G2])) == [A.NO_CHANGE, A.REINSTATE]


def test_reinstate_needs_its_own_configured_count() -> None:
    sim = _voided_goal_sim(settings=EventUpdateSettings(event_reinstate_confirm_polls=3))
    assert actions(sim.poll([G1, G2])) == [A.NO_CHANGE, A.HOLD]
    assert actions(sim.poll([G1, G2])) == [A.NO_CHANGE, A.HOLD]
    assert actions(sim.poll([G1, G2])) == [A.NO_CHANGE, A.REINSTATE]


# ------------------------------------------------------------------ bulk and empty list


def test_two_goals_vanishing_at_once_are_the_bound_and_voided_after_the_polls() -> None:
    sim = _sim(G1, G2, G3)
    assert sim.settings.event_max_voided_per_round == 2
    first = sim.poll([G1])
    assert actions(first) == [A.NO_CHANGE, A.HOLD, A.HOLD]
    assert [F.MASS_VANISH not in _codes(first, i) for i in (1, 2)] == [True, True]
    assert F.MASS_VANISH not in [f.code for f in first.flags]
    second = sim.poll([G1])
    assert actions(second) == [A.NO_CHANGE, A.VOID, A.VOID]


def test_three_goals_vanishing_at_once_are_one_mass_hold_and_voided_only_after_confirming() -> None:
    sim = _sim(G1, G2, G3, G4)
    first = sim.poll([G1])
    assert actions(first) == [A.NO_CHANGE, A.HOLD, A.HOLD, A.HOLD]
    for index in (1, 2, 3):
        assert _codes(first, index) == [F.EVENT_VANISHED, F.MASS_VANISH]
    assert [f.code for f in first.flags] == [F.MASS_VANISH]
    assert len({hold.since for hold in first.hold_state.holds}) == 1
    assert {e.status for e in sim.store} == {EventStatus.VALID}
    second = sim.poll([G1])
    assert actions(second) == [A.NO_CHANGE, A.VOID, A.VOID, A.VOID]
    assert second.counts.voided == 3
    assert sim.hold_state == EventHoldState()


def test_a_mass_group_whose_set_changes_starts_again() -> None:
    sim = _sim(G1, G2, G3, G4)
    sim.poll([G1])
    changed = sim.poll([G1, G2])
    assert actions(changed) == [A.NO_CHANGE, A.NO_CHANGE, A.HOLD, A.HOLD]
    assert _codes(changed, 1) == [F.HOLD_CLEARED]
    assert F.MASS_VANISH not in _codes(changed, 2), "two are within the bound: not a mass round"
    assert F.HOLD_RESTARTED in _codes(changed, 2)
    assert all(hold.agreeing_polls == 1 for hold in changed.hold_state.holds)
    assert {e.status for e in sim.store} == {EventStatus.VALID}


def test_a_mass_group_that_shrinks_or_grows_but_stays_over_the_bound_starts_again() -> None:
    sim = _sim(G1, G2, G3, G4, C1, S1)
    first = sim.poll([G1, S1])  # four missing: a mass round
    assert [d.action for d in first.decisions].count(A.HOLD) == 4
    shrunk = sim.poll([G1, S1, G2])  # three missing, one of them came back: still over the bound
    assert A.VOID not in actions(shrunk)
    assert [d.action for d in shrunk.decisions].count(A.HOLD) == 3
    restarted = [d for d in shrunk.decisions if d.action is A.HOLD]
    assert all(
        F.HOLD_RESTARTED in d.flag_codes and F.MASS_VANISH in d.flag_codes for d in restarted
    )
    assert all(hold.agreeing_polls == 1 for hold in shrunk.hold_state.holds)
    grown = sim.poll([G1, S1])  # the set changes again (four missing)
    assert A.VOID not in actions(grown)
    assert all(hold.agreeing_polls == 1 for hold in grown.hold_state.holds)
    assert {e.status for e in sim.store} == {EventStatus.VALID}
    same = sim.poll([G1, S1])  # now the same set twice in a row: confirmed together
    assert [d.action for d in same.decisions].count(A.VOID) == 4
    assert same.counts.voided == 4


def test_an_empty_list_in_the_middle_of_a_match_is_held_and_never_voids() -> None:
    sim = _sim(*FULL)
    first = sim.poll([])
    assert actions(first) == [A.HOLD] * 4
    for index in range(4):
        assert _codes(first, index) == [F.EVENT_VANISHED, F.EMPTY_EVENT_LIST]
    assert [f.code for f in first.flags] == [F.EMPTY_EVENT_LIST]
    assert first.hold_state.empty_lists == (EmptyListCount(CONTEXT.match_id, 1),)
    assert {e.status for e in sim.store} == {EventStatus.VALID}


def test_repeated_empty_lists_never_void_however_often() -> None:
    sim = _sim(*FULL)
    for number in range(1, 9):
        result = sim.poll([], wait=timedelta(seconds=10))
        assert set(actions(result)) == {A.HOLD}
        assert result.counts.voided == 0
        assert result.hold_state.empty_polls(CONTEXT.match_id) == number
    assert {e.status for e in sim.store} == {EventStatus.VALID}
    assert sim.hold_state.holds[0].agreeing_polls == 8


def test_an_empty_hold_expires_and_the_next_empty_poll_holds_again() -> None:
    sim = _sim(G1, G2)
    sim.poll([])
    late = sim.poll([], wait=timedelta(seconds=400))
    assert actions(late) == [A.HOLD, A.HOLD]
    assert _codes(late) == [F.EVENT_VANISHED, F.EMPTY_EVENT_LIST, F.HOLD_EXPIRED]
    assert late.counts.expired == 2 and late.counts.voided == 0


def test_after_an_empty_list_a_list_without_one_event_starts_a_normal_vanish_hold() -> None:
    sim = _sim(G1, G2)
    sim.poll([])
    after = sim.poll([G1])
    assert actions(after) == [A.NO_CHANGE, A.HOLD]
    assert _codes(after, 1) == [F.EVENT_VANISHED, F.HOLD_RESTARTED]
    assert after.hold_state.empty_lists == ()
    assert actions(sim.poll([G1])) == [A.NO_CHANGE, A.VOID]


def test_an_empty_list_tolerance_only_delays_the_hold_and_still_never_voids() -> None:
    sim = _sim(G1, G2, settings=EventUpdateSettings(event_empty_polls_tolerated=2))
    for _ in range(2):
        tolerated = sim.poll([])
        assert actions(tolerated) == [A.NO_CHANGE, A.NO_CHANGE]
        assert _codes(tolerated) == [F.EMPTY_LIST_TOLERATED]
        assert [f.code for f in tolerated.flags] == [F.EMPTY_LIST_TOLERATED]
        assert tolerated.hold_state.holds == ()
    third = sim.poll([])
    assert actions(third) == [A.HOLD, A.HOLD]
    for _ in range(5):
        assert A.VOID not in actions(sim.poll([]))
    assert {e.status for e in sim.store} == {EventStatus.VALID}


def test_an_empty_list_for_a_match_without_stored_events_is_nothing() -> None:
    sim = Sim()
    result = sim.poll([])
    assert result.decisions == () and result.hold_state == EventHoldState()
    assert result.flags == ()


def test_an_empty_list_does_not_count_polls_when_only_voided_events_are_stored() -> None:
    sim = _voided_goal_sim()
    sim.poll([G1])
    sim.store = [e for e in sim.store if e.dedupe_key != sim.key_of(G1)]
    result = sim.poll([])
    assert result.decisions == () and result.hold_state.empty_lists == ()


# ------------------------------------------------------------------ partial lists


def test_a_partial_list_never_voids_holds_or_clears_by_absence() -> None:
    sim = _sim(G1, G2)
    for _ in range(4):
        result = sim.poll([G1], complete=False)
        assert actions(result) == [A.NO_CHANGE]
        assert result.hold_state == EventHoldState()
    assert {e.status for e in sim.store} == {EventStatus.VALID}


def test_a_partial_poll_does_not_count_for_or_against_an_existing_hold() -> None:
    sim = _sim(G1, G2)
    sim.poll([G1])
    partial = sim.poll([G1], complete=False)
    assert actions(partial) == [A.NO_CHANGE]
    assert partial.hold_state.holds[0].agreeing_polls == 1
    partial_back = sim.poll([G1, G2], complete=False)
    assert actions(partial_back) == [A.NO_CHANGE, A.NO_CHANGE]
    assert _codes(partial_back, 1) == [F.HOLD_CLEARED], "the event IS in the list: that is evidence"
    assert sim.status_of(sim.key_of(G2)) is EventStatus.VALID


def test_a_partial_empty_list_never_holds_or_voids_and_keeps_the_count() -> None:
    sim = _sim(G1, G2)
    sim.poll([])
    partial = sim.poll([], complete=False)
    assert partial.decisions == ()
    assert partial.hold_state.empty_polls(CONTEXT.match_id) == 1
    assert {e.status for e in sim.store} == {EventStatus.VALID}


def test_a_partial_list_still_inserts_and_updates_what_it_shows() -> None:
    sim = _sim(G1)
    result = sim.poll([G1, G2], complete=False)
    assert actions(result) == [A.NO_CHANGE, A.INSERT]


def test_a_partial_poll_lets_a_hold_age_and_expire() -> None:
    sim = _sim(G1, G2)
    sim.poll([G1])
    late = sim.poll([G1], complete=False, wait=timedelta(seconds=999))
    assert late.counts.expired == 1 and late.hold_state == EventHoldState()
    assert [d.action for d in late.decisions] == [A.NO_CHANGE, A.NO_CHANGE]
    assert F.HOLD_EXPIRED in _codes(late, 1)


# ------------------------------------------------------------------ one hold, all flags


def test_several_suspicious_parts_of_one_event_are_one_hold_with_all_flags() -> None:
    # A voided goal comes back as a card: reinstated AND of another kind, one hold, both codes.
    fsid = "x"
    sim = Sim(source=Source.FLASHSCORE)
    sim.poll(
        [
            goal(player="Alpha One", source=Source.FLASHSCORE, incident_id=fsid),
            goal(minute=30, player="Zed Zed", incident_id="y", source=Source.FLASHSCORE),
        ]
    )
    sim.poll([goal(minute=30, player="Zed Zed", incident_id="y", source=Source.FLASHSCORE)])
    sim.poll([goal(minute=30, player="Zed Zed", incident_id="y", source=Source.FLASHSCORE)])
    key = next(e.dedupe_key for e in sim.store if e.status is EventStatus.VOIDED)
    back = sim.poll(
        [
            card(player="Alpha One", source=Source.FLASHSCORE, incident_id=fsid),
            goal(minute=30, player="Zed Zed", incident_id="y", source=Source.FLASHSCORE),
        ]
    )
    held = next(d for d in back.decisions if d.dedupe_key == key)
    assert held.action is A.HOLD
    assert [f.code for f in held.flags] == [F.EVENT_REINSTATED_PENDING, F.KIND_CHANGED]
    assert len([h for h in back.hold_state.holds if h.dedupe_key == key]) == 1


def test_a_mass_vanish_and_an_empty_list_each_give_one_hold_per_event_with_both_codes() -> None:
    sim = _sim(G1, G2, G3)
    result = sim.poll([G4])
    held = [d for d in result.decisions if d.action is A.HOLD]
    assert len(held) == 3
    assert len(result.hold_state.holds) == 3
    assert all(d.flag_codes == (F.EVENT_VANISHED, F.MASS_VANISH) for d in held)
    assert all(h.flags == (F.EVENT_VANISHED, F.MASS_VANISH) for h in result.hold_state.holds)


# ------------------------------------------------------------------ sanity flags


def test_too_many_events_is_flagged_and_blocks_nothing() -> None:
    settings = EventUpdateSettings(event_max_per_match=22)
    many = [goal(minute=m, player=f"Player {m}") for m in range(1, 24)]
    sim = Sim(settings=settings)
    result = sim.poll(many)
    assert [f.code for f in result.flags] == [F.TOO_MANY_EVENTS]
    assert actions(result) == [A.INSERT] * 23
    assert len(sim.store) == 23
    exactly = Sim(settings=settings).poll(many[:22])
    assert exactly.flags == ()


def test_an_impossible_minute_is_flagged_on_its_decision_and_still_written() -> None:
    from fanfeed.sources.flashscore.events_checks import MAX_PLAUSIBLE_MINUTE

    sim = Sim()
    wild = goal(minute=MAX_PLAUSIBLE_MINUTE + 1, player="Alpha One")
    fine = goal(minute=MAX_PLAUSIBLE_MINUTE, player="Bravo Two")
    result = sim.poll([wild, fine])
    assert actions(result) == [A.INSERT, A.INSERT]
    assert _codes(result, 0) == [F.MINUTE_IMPOSSIBLE]
    assert _codes(result, 1) == []
    assert sim.store[0].minute == MAX_PLAUSIBLE_MINUTE + 1
    again = sim.poll([wild, fine])
    assert actions(again) == [A.NO_CHANGE, A.NO_CHANGE]
    assert _codes(again, 0) == [F.MINUTE_IMPOSSIBLE]


# ------------------------------------------------------------------ other sources


def _two_source_store() -> tuple[list[EventRecord], list[EventRecord], list[StoredEvent]]:
    mine: list[EventRecord] = [G1, G2]
    theirs: list[EventRecord] = [
        goal(source=Source.FLASHSCORE, incident_id="f1", minute=10, player="Alpha One"),
        goal(source=Source.FLASHSCORE, incident_id="f2", minute=33, team=AWAY, player="Bravo Two"),
    ]
    return mine, theirs, stored_from(CONTEXT, mine) + stored_from(CONTEXT, theirs)


def test_events_of_another_source_are_never_touched_or_compared() -> None:
    mine, theirs, store = _two_source_store()
    sim = Sim(store=store)
    sim.poll([G1])
    result = sim.poll([G1])
    assert actions(result) == [A.NO_CHANGE, A.VOID]
    other = [e for e in sim.store if e.source is Source.FLASHSCORE]
    assert other == stored_from(CONTEXT, theirs)
    assert {e.status for e in other} == {EventStatus.VALID}
    assert len(sim.store) == 4


def test_an_empty_list_of_one_source_does_not_hold_the_other_sources_events() -> None:
    _, theirs, store = _two_source_store()
    sim = Sim(store=store)
    result = sim.poll([])
    assert [d.dedupe_key for d in result.decisions] == [e.dedupe_key for e in store[:2]]
    assert all(h.source is Source.SCORES365 for h in result.hold_state.holds)


def test_holds_of_another_source_or_match_are_carried_over_untouched() -> None:
    _, theirs, store = _two_source_store()
    foreign_key = stored_from(CONTEXT, theirs)[0].dedupe_key
    foreign = PendingEventHold(
        CONTEXT.match_id, foreign_key, A.VOID, (F.EVENT_VANISHED,), NOW, 1, Source.FLASHSCORE
    )
    other_match = PendingEventHold(
        "match-other", "k-other", A.VOID, (F.EVENT_VANISHED,), NOW, 1, Source.SCORES365
    )
    state = EventHoldState(
        holds=tuple(sorted([foreign, other_match], key=lambda h: (h.match_id, h.dedupe_key))),
        empty_lists=(EmptyListCount("match-other", 4),),
    )
    sim = Sim(store=store, hold_state=state)
    result = sim.poll([G1, G2], wait=timedelta(hours=5))
    assert foreign in result.hold_state.holds and other_match in result.hold_state.holds
    assert result.counts.expired == 0
    assert result.hold_state.empty_polls("match-other") == 4


def test_a_record_of_another_source_than_the_given_one_is_refused() -> None:
    with pytest.raises(ValueError, match="source"):
        Sim(source=Source.FLASHSCORE).poll([G1])


def test_a_naive_now_and_a_repeated_stored_key_are_refused() -> None:
    from datetime import datetime

    from fanfeed.validate.event_update import decide_event_updates

    store = stored_from(CONTEXT, [G1])
    kwargs = dict(
        source=Source.SCORES365,
        complete=True,
        hold_state=EventHoldState(),
        settings=EventUpdateSettings(),
    )
    with pytest.raises(ValueError, match="timezone"):
        decide_event_updates(CONTEXT, store, [G1], now=datetime(2026, 1, 1), **kwargs)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="twice"):
        decide_event_updates(CONTEXT, store + store, [G1], now=NOW, **kwargs)  # type: ignore[arg-type]


# ------------------------------------------------------------------ purity and idempotence


def test_the_function_never_changes_its_inputs() -> None:
    sim = _sim(*FULL)
    sim.poll([G1, G2])
    records: list[EventRecord] = [G1, C1]
    before = (
        copy.deepcopy(sim.store),
        copy.deepcopy(records),
        copy.deepcopy(sim.hold_state),
        copy.deepcopy(sim.settings),
    )
    from fanfeed.validate.event_update import decide_event_updates

    for _ in range(2):
        decide_event_updates(
            sim.context,
            sim.store,
            records,
            source=sim.source,
            complete=True,
            hold_state=sim.hold_state,
            now=sim.now + timedelta(seconds=60),
            settings=sim.settings,
        )
    assert (sim.store, records, sim.hold_state, sim.settings) == before
    assert sim.hold_state.holds, "the test needs a non-empty hold state"


def test_the_same_inputs_give_the_same_output() -> None:
    sim = _sim(*FULL)
    sim.poll([G1, G2])
    from fanfeed.validate.event_update import decide_event_updates

    def call() -> EventUpdateResult:
        return decide_event_updates(
            sim.context,
            sim.store,
            [G1, C1],
            source=sim.source,
            complete=True,
            hold_state=sim.hold_state,
            now=sim.now,
            settings=sim.settings,
        )

    assert call() == call()


def test_applying_the_decisions_and_feeding_the_same_list_gives_no_change_everywhere() -> None:
    lists: list[list[EventRecord]] = [FULL, [G1], [G1, G3], [], FULL]
    sim = Sim()
    for records in lists:
        for _ in range(4):
            sim.poll(records)
        again = sim.poll(records)
        assert set(actions(again)) <= {A.NO_CHANGE, A.HOLD}, "only an empty list may stay held"
        if records:
            assert set(actions(again)) == {A.NO_CHANGE}


def test_the_function_reads_no_clock_and_no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket
    import time

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("the decision function touched the clock or the network")

    monkeypatch.setattr(time, "time", refuse)
    monkeypatch.setattr(time, "monotonic", refuse)
    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    sim = _sim(G1, G2)
    sim.poll([G1])
    sim.poll([G1])
    assert sim.status_of(sim.key_of(G2)) is EventStatus.VOIDED


def test_counts_add_up_to_the_number_of_decisions() -> None:
    sim = _sim(G1, G2, G3)
    result = sim.poll([G1, G4])
    counts = result.counts
    assert (
        counts.inserted
        + counts.updated
        + counts.no_change
        + counts.voided
        + counts.reinstated
        + counts.held
    ) == len(result.decisions)
