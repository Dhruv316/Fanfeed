"""The lineup update rules `decide_lineup_update` (A14a). Offline, no database, no network.

REAL: the lineup samples of `tests/fixtures`, parsed by the real parsers (only the internal ids
are made up). MADE UP: every late-change sequence below is invented (no real sample shows a
lineup that changed before kickoff) and is built from real records by changing them. Each such
test says so in its name or its comment.
"""

from collections import Counter
from dataclasses import replace
from datetime import timedelta

import pytest

from fanfeed.config.lineup_update import LineupUpdateSettings
from fanfeed.domain.enums import LineupRole, MatchStatus, Source
from fanfeed.sources.parsing import LineupAvailability
from fanfeed.validate.lineup_identity import lineup_key
from fanfeed.validate.lineup_update_flags import LineupFlagCode as Code
from fanfeed.validate.lineup_update_types import (
    LineupAction,
    LineupField,
    LineupHoldState,
    LineupMatchContext,
)
from tests.unit.lineup_update_helpers import (
    AWAY,
    FINISHED_SAMPLE,
    HOME,
    KICKOFF,
    LIVE_SAMPLE,
    PREDICTED_SAMPLE,
    SCORES365_FINISHED,
    SCORES365_LIVE,
    SETTINGS,
    T0,
    actions,
    apply_decisions,
    at,
    context,
    decide,
    edited,
    find,
    official,
    only,
    real_flashscore,
    real_scores365,
    replace_one,
    result_of,
    stored_after,
    without,
)

STARTER, BENCH = LineupRole.STARTER, LineupRole.BENCH
HOLD, REMOVE, INSERT, UPDATE, NO_CHANGE = (
    LineupAction.HOLD,
    LineupAction.REMOVE,
    LineupAction.INSERT,
    LineupAction.UPDATE,
    LineupAction.NO_CHANGE,
)


def codes(decision: object) -> set[Code]:
    return set(decision.flag_codes)  # type: ignore[attr-defined]


# ---- REAL lineups ------------------------------------------------------------------------------


def test_real_official_lineup_into_an_empty_store_is_one_insert_per_player() -> None:
    records = official().records
    assert official().availability is LineupAvailability.OFFICIAL
    result = decide(official(), [])
    assert actions(result) == ["insert"] * 40
    assert result.counts.inserted == 40 and result.counts.held == 0
    assert result.availability is LineupAvailability.OFFICIAL
    assert result.flags == ()
    # Source order: the decision n is for record n.
    for decision, record in zip(result.decisions, records, strict=True):
        assert decision.lineup_key == record.source_player_id
        assert decision.team_id == (HOME if record.team_name == "Arsenal" else AWAY)
    teams = Counter((d.team_id, dict_of(d)["role"]) for d in result.decisions)
    assert teams == {(HOME, STARTER): 11, (AWAY, STARTER): 11, (HOME, BENCH): 9, (AWAY, BENCH): 9}
    keys = [(d.team_id, d.lineup_key) for d in result.decisions]
    assert len(set(keys)) == 40  # keys are unique inside the match
    # Real values: the goalkeeper has its position word, an outfield player has none.
    raya = dict_of(result.decisions[0])
    assert raya == {
        "player_name": "Raya D.",
        "source_player_id": "nkVV0IXb",
        "role": STARTER,
        "shirt_number": 1,
        "position": "Goalkeeper",
    }
    assert [list(dict_of(d)) for d in result.decisions[:1]] == [
        ["player_name", "source_player_id", "role", "shirt_number", "position"]
    ]


def dict_of(decision: object) -> dict[str, object]:
    return {c.field.value: c.value for c in decision.changes}  # type: ignore[attr-defined]


def test_real_official_lineup_a_second_run_gives_only_no_change() -> None:
    first = decide(official(), [])
    stored = apply_decisions([], first.decisions, Source.FLASHSCORE)
    assert len(stored) == 40
    second = decide(official(), stored, when=at(1))
    assert actions(second) == ["no_change"] * 40
    assert second.counts.no_change == 40 and second.hold_state == LineupHoldState()
    assert all(d.flags == () for d in second.decisions)


def test_real_predicted_lineup_writes_nothing_and_says_it_is_not_official() -> None:
    predicted = real_flashscore(PREDICTED_SAMPLE, "Liverpool", "Tottenham")
    assert predicted.availability is LineupAvailability.PREDICTED and predicted.records == ()
    ctx = context(home_name="Liverpool", away_name="Tottenham")
    result = decide(predicted, [], ctx=ctx)
    assert result.decisions == ()
    assert [f.code for f in result.flags] == [Code.LINEUP_NOT_OFFICIAL]
    assert result.availability is LineupAvailability.PREDICTED
    # With a stored lineup: every entry is no_change and flagged.
    stored = stored_after(official().records)
    again = decide(predicted, stored, ctx=ctx)
    assert actions(again) == ["no_change"] * 40
    assert all(codes(d) == {Code.LINEUP_NOT_OFFICIAL} for d in again.decisions)


def test_absent_and_empty_results_change_nothing() -> None:
    stored = stored_after(official().records)
    for availability in (LineupAvailability.ABSENT, LineupAvailability.OFFICIAL, None):
        result = decide(result_of((), availability), stored)
        assert actions(result) == ["no_change"] * 40
        assert [f.code for f in result.flags] == [Code.LINEUP_NOT_OFFICIAL]
        assert result.availability is LineupAvailability.ABSENT


@pytest.mark.parametrize(
    ("sample", "home", "away", "players"),
    [
        (FINISHED_SAMPLE, "Atl. Madrid", "Betis", 46),
        (LIVE_SAMPLE, "Arsenal", "Manchester City", 40),
    ],
)
def test_real_finished_and_live_lineups_insert_and_repeat_as_no_change(
    sample: str, home: str, away: str, players: int
) -> None:
    parsed = real_flashscore(sample, home, away)
    ctx = context(home_name=home, away_name=away)
    first = decide(parsed, [], ctx=ctx)
    assert first.counts.inserted == players
    stored = apply_decisions([], first.decisions, Source.FLASHSCORE)
    assert decide(parsed, stored, ctx=ctx, when=at(1)).counts.no_change == players


@pytest.mark.parametrize(
    ("sample", "home", "away", "players", "bench"),
    [
        (SCORES365_FINISHED, "Atletico Madrid", "Real Betis", 46, 12),
        (SCORES365_LIVE, "Arsenal", "Manchester City", 40, 9),
    ],
)
def test_real_scores365_lineups_go_through_the_same_rules(
    sample: str, home: str, away: str, players: int, bench: int
) -> None:
    """Decision (e): no availability outcome, so records mean official."""
    parsed = real_scores365(sample)
    assert parsed.availability is None
    ctx = context(home_name=home, away_name=away)
    first = decide(parsed, [], ctx=ctx)
    assert first.availability is LineupAvailability.OFFICIAL
    assert first.counts.inserted == players
    starters = Counter(d.team_id for d in first.decisions if dict_of(d)["role"] is STARTER)
    assert starters == {HOME: 11, AWAY: 11}
    assert sum(1 for d in first.decisions if dict_of(d)["role"] is BENCH) == 2 * bench
    stored = apply_decisions([], first.decisions, Source.SCORES365)
    assert decide(parsed, stored, ctx=ctx, when=at(1)).counts.no_change == players


def test_two_sources_coexist_and_never_read_each_other() -> None:
    """The finished Atletico v Betis match from Flashscore and from 365Scores (REAL records)."""
    flash = real_flashscore(FINISHED_SAMPLE, "Atl. Madrid", "Betis")
    scores = real_scores365(SCORES365_FINISHED)
    flash_ctx = context(home_name="Atl. Madrid", away_name="Betis")
    scores_ctx = context(home_name="Atletico Madrid", away_name="Real Betis")
    stored = apply_decisions([], decide(flash, [], ctx=flash_ctx).decisions, Source.FLASHSCORE)
    before = list(stored)
    second = decide(scores, stored, ctx=scores_ctx)
    assert second.counts.inserted == 46 and second.counts.removed == 0 and second.counts.held == 0
    stored = apply_decisions(stored, second.decisions, Source.SCORES365)
    assert [e for e in stored if e.source is Source.FLASHSCORE] == before
    # The Flashscore lineup, judged again with both sources stored, is unchanged.
    assert decide(flash, stored, ctx=flash_ctx).counts.no_change == 46


def test_a_hold_of_another_source_or_another_match_is_carried_over_untouched() -> None:
    stored = stored_after(official().records)
    gone = find(official().records, "Arsenal", STARTER, 3)
    held = decide(without(official().records, gone), stored, when=at(1))
    assert held.counts.held == 1
    other_source = replace(held.hold_state.holds[0], source=Source.SCORES365)
    other_match = replace(held.hold_state.holds[0], match_id="m-other")
    state = LineupHoldState(
        holds=tuple(sorted([other_source, other_match], key=lambda h: h.identity))
    )
    result = decide(official(), stored, state=state, when=at(2))
    assert result.hold_state == state
    assert result.counts.no_change == 40


# ---- late changes (MADE UP sequences built from real records) ----------------------------------


def test_made_up_starter_and_bench_player_swap_roles_is_two_updates_and_nothing_held() -> None:
    records = official().records
    stored = stored_after(records)
    starter = find(records, "Arsenal", STARTER, 5)
    sub = find(records, "Arsenal", BENCH, 2)
    swapped = replace_one(records, starter, edited(starter, role=BENCH))
    swapped = replace_one(swapped, sub, edited(sub, role=STARTER))
    result = decide(swapped, stored, when=at(1))
    updates = only(result, UPDATE)
    assert len(updates) == 2 and result.counts.held == 0 and result.counts.removed == 0
    assert {(d.lineup_key, dict_of(d)["role"]) for d in updates} == {
        (starter.source_player_id, BENCH),
        (sub.source_player_id, STARTER),
    }
    assert all([c.field for c in d.changes] == [LineupField.ROLE] for d in updates)
    assert all(codes(d) == {Code.LINEUP_CORRECTED} for d in updates)
    after = apply_decisions(stored, result.decisions, Source.FLASHSCORE)
    assert decide(swapped, after, when=at(2)).counts.no_change == 40


def test_made_up_shirt_number_correction_is_an_update_of_that_column_only() -> None:
    records = official().records
    stored = stored_after(records)
    player = find(records, "Manchester Utd", BENCH, 1)
    taken = {r.shirt_number for r in records if r.team_name == "Manchester Utd"}
    free = next(n for n in range(30, 99) if n not in taken)
    changed = replace_one(records, player, edited(player, shirt_number=free))
    result = decide(changed, stored, when=at(1))
    (update,) = only(result, UPDATE)
    assert update.lineup_key == player.source_player_id and update.team_id == AWAY
    assert [(c.field, c.value) for c in update.changes] == [(LineupField.SHIRT_NUMBER, free)]
    assert result.counts.no_change == 39 and result.counts.held == 0


def test_made_up_name_position_and_a_cleared_position_are_updates_too() -> None:
    records = official().records
    stored = stored_after(records)
    keeper = find(records, "Arsenal", STARTER, 0)
    assert keeper.position == "Goalkeeper"
    changed = replace_one(records, keeper, edited(keeper, player_name="Raya David", position=None))
    (update,) = only(decide(changed, stored, when=at(1)), UPDATE)
    assert [(c.field, c.value) for c in update.changes] == [
        (LineupField.PLAYER_NAME, "Raya David"),
        (LineupField.POSITION, None),
    ]


def test_made_up_late_replacement_inserts_at_once_holds_the_old_player_then_removes_him() -> None:
    records = official().records
    stored = stored_after(records)
    out = find(records, "Arsenal", STARTER, 7)
    new = edited(out, player_name="Replacement R.", source_player_id="madeUp01", shirt_number=77)
    poll = replace_one(records, out, new)
    # Poll 1: the new player is inserted at once, the old one is HELD (nothing removed).
    one = decide(poll, stored, when=at(1))
    assert one.counts.inserted == 1 and one.counts.held == 1 and one.counts.removed == 0
    (held,) = only(one, HOLD)
    assert held.lineup_key == out.source_player_id
    assert codes(held) == {Code.LINEUP_PLAYER_MISSING}
    assert len(one.hold_state.holds) == 1 and one.hold_state.holds[0].agreeing_polls == 1
    stored = apply_decisions(stored, one.decisions, Source.FLASHSCORE)
    assert len(stored) == 41
    # Poll 2 (the confirming poll), still before kickoff: the old player is removed.
    two = decide(poll, stored, state=one.hold_state, when=at(2))
    (gone,) = only(two, REMOVE)
    assert gone.lineup_key == out.source_player_id and two.counts.held == 0
    assert two.hold_state == LineupHoldState()
    stored = apply_decisions(stored, two.decisions, Source.FLASHSCORE)
    assert len(stored) == 40
    # Poll 3: settled.
    three = decide(poll, stored, state=two.hold_state, when=at(3))
    assert actions(three) == ["no_change"] * 40


def test_made_up_replacement_who_wears_the_number_of_the_held_player_gets_it_later() -> None:
    records = official().records
    stored = stored_after(records)
    out = find(records, "Arsenal", STARTER, 7)
    new = edited(out, player_name="Replacement R.", source_player_id="madeUp01")  # same number
    poll = replace_one(records, out, new)
    one = decide(poll, stored, when=at(1))
    (ins,) = only(one, INSERT)
    assert dict_of(ins)["shirt_number"] is None  # the number is still the old player's
    assert codes(ins) == {Code.LINEUP_SHIRT_NUMBER_DEFERRED}
    stored = apply_decisions(stored, one.decisions, Source.FLASHSCORE)  # the table accepts it
    # The confirmed removal runs first in the batch, so it frees the number in the SAME round.
    two = decide(poll, stored, state=one.hold_state, when=at(2))
    assert len(only(two, REMOVE)) == 1
    (late,) = only(two, UPDATE)
    assert late.lineup_key == "madeUp01"
    assert [(c.field, c.value) for c in late.changes] == [
        (LineupField.SHIRT_NUMBER, out.shirt_number)
    ]
    stored = apply_decisions(stored, two.decisions, Source.FLASHSCORE)  # removal, then update
    three = decide(poll, stored, state=two.hold_state, when=at(3))
    assert actions(three) == ["no_change"] * 40
    stored = apply_decisions(stored, three.decisions, Source.FLASHSCORE)


def test_made_up_one_poll_glitch_is_held_then_cleared_and_nothing_is_removed() -> None:
    records = official().records
    stored = stored_after(records)
    gone = find(records, "Manchester Utd", BENCH, 4)
    one = decide(without(records, gone), stored, when=at(1))
    assert one.counts.held == 1
    two = decide(records, stored, state=one.hold_state, when=at(2))
    assert two.counts.removed == 0 and two.counts.held == 0 and two.counts.cleared == 1
    assert two.hold_state == LineupHoldState()
    back = next(d for d in two.decisions if d.lineup_key == gone.source_player_id)
    assert back.action is NO_CHANGE and codes(back) == {Code.HOLD_CLEARED}


@pytest.mark.parametrize(
    "status", [MatchStatus.LIVE, MatchStatus.HALF_TIME, MatchStatus.FINISHED, MatchStatus.POSTPONED]
)
def test_made_up_removal_after_kickoff_is_held_and_never_applied(status: MatchStatus) -> None:
    records = official().records
    stored = stored_after(records)
    gone = find(records, "Arsenal", STARTER, 2)
    ctx = context(status)
    state = LineupHoldState()
    for n in range(1, 8):  # far more polls than the confirmation needs
        result = decide(without(records, gone), stored, ctx=ctx, state=state, when=at(n))
        assert result.counts.removed == 0 and result.counts.held == 1
        (held,) = only(result, HOLD)
        assert Code.LINEUP_SHRANK_AFTER_KICKOFF in codes(held)
        state = result.hold_state
    assert state.holds[0].agreeing_polls == 7


def test_made_up_removal_after_the_kickoff_time_is_never_applied_even_if_the_status_lags() -> None:
    records = official().records
    stored = stored_after(records)
    gone = find(records, "Arsenal", STARTER, 2)
    state = LineupHoldState()
    for n in range(1, 5):
        when = KICKOFF + timedelta(seconds=30 * n)  # the status still says not_started
        result = decide(without(records, gone), stored, state=state, when=when)
        assert result.counts.removed == 0
        state = result.hold_state


def test_made_up_expiry_drops_a_hold_after_kickoff_and_the_next_poll_starts_a_new_one() -> None:
    records = official().records
    stored = stored_after(records)
    gone = find(records, "Arsenal", STARTER, 2)
    ctx = context(MatchStatus.LIVE)
    one = decide(without(records, gone), stored, ctx=ctx, when=at(1))
    expiry = timedelta(seconds=SETTINGS.lineup_hold_expiry_seconds)
    # Exactly at the limit the hold is still alive; strictly after, it expires.
    on_time = decide(
        without(records, gone), stored, ctx=ctx, state=one.hold_state, when=at(1) + expiry
    )
    assert on_time.counts.expired == 0 and on_time.hold_state.holds[0].agreeing_polls == 2
    late = at(1) + expiry + timedelta(seconds=1)
    result = decide(without(records, gone), stored, ctx=ctx, state=one.hold_state, when=late)
    assert result.counts.expired == 1 and result.counts.removed == 0
    (held,) = only(result, HOLD)
    assert {Code.HOLD_EXPIRED, Code.LINEUP_SHRANK_AFTER_KICKOFF} <= codes(held)
    assert (
        result.hold_state.holds[0].agreeing_polls == 1 and result.hold_state.holds[0].since == late
    )


def test_made_up_expiry_before_kickoff_means_the_confirmation_starts_again() -> None:
    records = official().records
    stored = stored_after(records)
    gone = find(records, "Arsenal", BENCH, 2)
    one = decide(without(records, gone), stored, when=at(1))
    late = at(1) + timedelta(seconds=SETTINGS.lineup_hold_expiry_seconds + 1)
    two = decide(without(records, gone), stored, state=one.hold_state, when=late)
    assert two.counts.removed == 0 and two.counts.expired == 1 and two.counts.held == 1
    three = decide(
        without(records, gone), stored, state=two.hold_state, when=late + timedelta(minutes=1)
    )
    assert three.counts.removed == 1


def test_made_up_a_list_with_only_eight_starters_is_one_mass_removal_hold() -> None:
    records = official().records
    stored = stored_after(records)
    three_out = tuple(r for r in records if r.team_name == "Manchester Utd" and r.role is STARTER)[
        :3
    ]
    poll = without(records, *three_out)
    one = decide(poll, stored, when=at(1))
    assert one.counts.held == 3 and one.counts.removed == 0
    assert all(Code.LINEUP_MASS_REMOVAL in codes(d) for d in only(one, HOLD))
    assert len(one.hold_state.holds) == 1  # ONE hold for the whole removal
    assert len(one.hold_state.holds[0].lineup_keys) == 3
    assert [f.code for f in one.flags] == [Code.LINEUP_INCOMPLETE]
    # The configured two agreeing polls are NOT enough for a mass removal; a third is.
    two = decide(poll, stored, state=one.hold_state, when=at(2))
    assert two.counts.removed == 0 and two.counts.held == 3
    assert all(Code.HOLD_PENDING in codes(d) for d in only(two, HOLD))
    three = decide(poll, stored, state=two.hold_state, when=at(3))
    assert three.counts.removed == 3 and three.counts.held == 0
    assert three.hold_state == LineupHoldState()


def test_made_up_more_than_three_bench_players_gone_at_once_is_a_mass_removal() -> None:
    records = official().records
    stored = stored_after(records)
    bench = tuple(r for r in records if r.team_name == "Arsenal" and r.role is BENCH)
    three = decide(without(records, *bench[:3]), stored, when=at(1))
    assert three.counts.held == 3 and all(
        codes(d) == {Code.LINEUP_PLAYER_MISSING} for d in only(three, HOLD)
    )  # three is still allowed: one hold each
    assert len(three.hold_state.holds) == 3
    four = decide(without(records, *bench[:4]), stored, when=at(1))
    assert four.counts.held == 4 and len(four.hold_state.holds) == 1
    assert all(Code.LINEUP_MASS_REMOVAL in codes(d) for d in only(four, HOLD))
    assert [f.code for f in four.flags] == []  # eleven starters are still there


def test_made_up_a_mass_hold_restarts_when_the_set_of_missing_players_changes() -> None:
    records = official().records
    stored = stored_after(records)
    bench = tuple(r for r in records if r.team_name == "Arsenal" and r.role is BENCH)
    one = decide(without(records, *bench[:4]), stored, when=at(1))
    two = decide(without(records, *bench[1:5]), stored, state=one.hold_state, when=at(2))
    assert two.counts.removed == 0
    assert two.hold_state.holds[0].agreeing_polls == 1
    assert all(Code.HOLD_RESTARTED in codes(d) for d in only(two, HOLD))
    back = next(d for d in two.decisions if d.lineup_key == bench[0].source_player_id)
    # The first player is back in the list: his old group hold is dropped and cleared.
    assert back.action is NO_CHANGE and codes(back) == {Code.HOLD_CLEARED}
    assert two.counts.cleared == 1


def test_made_up_a_restart_in_the_middle_of_a_hold_holds_again_and_never_removes_early() -> None:
    records = official().records
    stored = stored_after(records)
    gone = find(records, "Arsenal", BENCH, 0)
    poll = without(records, gone)
    one = decide(poll, stored, when=at(1))
    assert one.counts.held == 1
    # The process restarts: the hold state is lost. Nothing was written, so this is safe.
    after_restart = decide(poll, stored, state=LineupHoldState(), when=at(2))
    assert after_restart.counts.removed == 0 and after_restart.counts.held == 1
    assert after_restart.hold_state.holds[0].agreeing_polls == 1
    then = decide(poll, stored, state=after_restart.hold_state, when=at(3))
    assert then.counts.removed == 1  # only after the configured polls since the restart


def test_made_up_a_predicted_answer_after_an_official_one_changes_nothing() -> None:
    records = official().records
    stored = stored_after(records)
    gone = find(records, "Arsenal", BENCH, 0)
    one = decide(without(records, gone), stored, when=at(1))
    predicted = decide(
        result_of((), LineupAvailability.PREDICTED), stored, state=one.hold_state, when=at(2)
    )
    assert predicted.hold_state == one.hold_state  # holds only age, they do not count
    assert only(predicted, REMOVE) == [] and only(predicted, INSERT) == []
    assert predicted.counts.no_change == 40
    # The next official poll still confirms the removal (the predicted poll did not count).
    back = decide(without(records, gone), stored, state=predicted.hold_state, when=at(3))
    assert back.counts.removed == 1


# ---- the name form of the key (MADE UP: no real source needs it) -------------------------------


def test_made_up_a_corrected_name_without_a_player_id_looks_like_a_removal_plus_an_addition() -> (
    None
):
    records = tuple(edited(r, source_player_id=None) for r in official().records)
    stored = stored_after(records)
    assert all(e.lineup_key.startswith("name:") for e in stored)
    player = find(records, "Arsenal", STARTER, 4)
    fixed = replace_one(records, player, edited(player, player_name="Gabriel Magalhaes"))
    one = decide(fixed, stored, when=at(1))
    assert one.counts.inserted == 1 and one.counts.held == 1 and one.counts.removed == 0
    stored = apply_decisions(stored, one.decisions, Source.FLASHSCORE)
    two = decide(fixed, stored, state=one.hold_state, when=at(2))
    assert two.counts.removed == 1  # the confirmation rule handles it


def test_made_up_same_name_key_in_a_list_keeps_the_first_entry_and_flags_the_copy() -> None:
    records = tuple(edited(r, source_player_id=None) for r in official().records)
    first = find(records, "Arsenal", BENCH, 0)
    copy = edited(first, player_name=first.player_name.upper())  # same normalized name and number
    result = decide((*records, copy), [])
    assert result.counts.inserted == 40
    inserted = next(
        d
        for d in result.decisions
        if d.lineup_key
        == lineup_key(
            source_player_id=None, player_name=first.player_name, shirt_number=first.shirt_number
        )
    )
    assert Code.LINEUP_DUPLICATE_ENTRY in codes(inserted)


# ---- shirt numbers (MADE UP) -------------------------------------------------------------------


def test_made_up_a_repeated_or_out_of_range_shirt_number_is_stored_as_none_each_time() -> None:
    records = official().records
    a = find(records, "Arsenal", STARTER, 1)
    b = find(records, "Arsenal", STARTER, 2)
    c = find(records, "Arsenal", BENCH, 1)
    odd = replace_one(records, b, edited(b, shirt_number=a.shirt_number))
    odd = replace_one(odd, c, edited(c, shirt_number=100))
    first = decide(odd, [])
    flagged = [d for d in first.decisions if Code.LINEUP_SHIRT_NUMBER_UNUSABLE in codes(d)]
    assert {d.lineup_key for d in flagged} == {b.source_player_id, c.source_player_id}
    assert all(dict_of(d)["shirt_number"] is None for d in flagged)
    stored = apply_decisions([], first.decisions, Source.FLASHSCORE)  # the table accepts them
    assert decide(odd, stored, when=at(1)).counts.no_change == 40  # and the repeat is stable


def test_made_up_two_players_swapping_numbers_is_resolved_without_a_clash() -> None:
    records = official().records
    stored = stored_after(records)
    a = find(records, "Arsenal", STARTER, 1)
    b = find(records, "Arsenal", STARTER, 2)
    swapped = replace_one(records, a, edited(a, shirt_number=b.shirt_number))
    swapped = replace_one(swapped, b, edited(b, shirt_number=a.shirt_number))
    for n in range(1, 6):
        result = decide(swapped, stored, when=at(n))
        stored = apply_decisions(stored, result.decisions, Source.FLASHSCORE)  # raises on a clash
        if result.counts.no_change == 40:
            break
    else:
        pytest.fail("the swap did not settle")
    by_key = {e.lineup_key: e.shirt_number for e in stored}
    assert by_key[a.source_player_id or ""] == b.shirt_number
    assert by_key[b.source_player_id or ""] == a.shirt_number


def test_made_up_a_number_chain_is_resolved_in_steps_without_a_clash() -> None:
    records = official().records
    stored = stored_after(records)
    a = find(records, "Arsenal", STARTER, 1)
    b = find(records, "Arsenal", STARTER, 2)
    spare = next(n for n in range(50, 99) if n not in {r.shirt_number for r in records})
    # a takes b's number, b takes a spare one.
    chain = replace_one(records, a, edited(a, shirt_number=b.shirt_number))
    chain = replace_one(chain, b, edited(b, shirt_number=spare))
    for n in range(1, 6):
        result = decide(chain, stored, when=at(n))
        stored = apply_decisions(stored, result.decisions, Source.FLASHSCORE)
        if result.counts.no_change == 40:
            break
    else:
        pytest.fail("the chain did not settle")
    assert {e.lineup_key: e.shirt_number for e in stored}[
        a.source_player_id or ""
    ] == b.shirt_number


# ---- validation of the inputs ------------------------------------------------------------------


def test_bad_inputs_raise_without_a_name_in_the_message() -> None:
    stored = stored_after(official().records)
    with pytest.raises(ValueError, match="timezone-aware"):
        decide(official(), stored, when=T0.replace(tzinfo=None))
    other_team = replace(stored[0], team_id="t-elsewhere")
    with pytest.raises(ValueError, match="not in the match"):
        decide(official(), [other_team])
    with pytest.raises(ValueError, match="twice"):
        decide(official(), [stored[0], stored[0]])
    with pytest.raises(ValueError, match="neither the home nor the away"):
        decide(official(), [], ctx=context(home_name="Somebody", away_name="Nobody FC"))


def test_the_settings_defaults_and_the_context_rules() -> None:
    assert SETTINGS.lineup_removal_confirm_polls == 2
    assert SETTINGS.lineup_mass_removal_confirm_polls == 3
    assert SETTINGS.lineup_hold_expiry_seconds == 600.0
    with pytest.raises(ValueError, match="different"):
        LineupMatchContext("m", MatchStatus.LIVE, KICKOFF, "a", "a", "X", "Y")
    custom = LineupUpdateSettings(
        lineup_removal_confirm_polls=3, lineup_mass_removal_confirm_polls=4
    )
    records = official().records
    stored = stored_after(records)
    gone = find(records, "Arsenal", BENCH, 0)
    state = LineupHoldState()
    removed_at = None
    for n in range(1, 6):
        result = decide(without(records, gone), stored, state=state, settings=custom, when=at(n))
        state = result.hold_state
        if result.counts.removed:
            removed_at = n
            break
    assert removed_at == 3
