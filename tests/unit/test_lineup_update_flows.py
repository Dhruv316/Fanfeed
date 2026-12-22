"""Late lineup changes, poll by poll. EVERY SEQUENCE HERE IS MADE UP: no real example of a lineup
that changed before kickoff exists."""

import copy
from dataclasses import FrozenInstanceError, replace

import pytest

from fanfeed.domain.enums import LineupRole, MatchStatus, Source
from fanfeed.sources.parsing import LineupAvailability
from fanfeed.validate.lineup_update import decide_lineup_update
from fanfeed.validate.lineup_update_flags import LINEUP_FLAG_RULES, LineupFlag, LineupFlagCode
from fanfeed.validate.lineup_update_types import (
    LineupAction,
    LineupField,
    LineupHoldState,
)
from tests.unit.lineup_update_helpers import NOW, Run, answer, player, squad

BASE = [*squad(), *squad("Made Up Away", "a")]
NEW = player("new", number=20)
# Starter h5 is replaced by a new player before the kickoff.
LATE = [*(r for r in BASE if r.source_player_id != "h5"), NEW]


def started(confirm: int = 2) -> Run:
    run = Run(confirm)
    assert run.poll(BASE).counts.inserted == 28
    return run


def change(player_id: str, **values: object) -> list:  # type: ignore[type-arg]
    return [r.model_copy(update=values) if r.source_player_id == player_id else r for r in BASE]


def test_role_swap_is_two_updates() -> None:
    run = started()
    swapped = [
        r.model_copy(update={"role": LineupRole.BENCH}) if r.source_player_id == "h5" else r
        for r in change("h12", role=LineupRole.STARTER)
    ]
    result = run.poll(swapped)
    assert (result.counts.updated, result.counts.held) == (2, 0)


@pytest.mark.parametrize(
    ("values", "field"),
    [
        ({"shirt_number": 30}, LineupField.SHIRT_NUMBER),
        ({"position": "Made Up"}, LineupField.POSITION),
        ({"player_name": "Made Up Fixed"}, LineupField.PLAYER_NAME),
    ],
)
def test_a_correction_updates_only_that_field(values: dict[str, object], field: str) -> None:
    result = started().poll(change("h5", **values))
    updates = [d for d in result.decisions if d.action is LineupAction.UPDATE]
    assert [[c.field for c in d.changes] for d in updates] == [[field]]


def test_late_replacement_is_inserted_at_once_and_removed_on_the_second_poll() -> None:
    run = started()
    first = run.poll(LATE)
    assert (first.counts.inserted, first.counts.held, first.counts.removed) == (1, 1, 0)
    assert LineupFlagCode.PLAYER_MISSING in first.flags
    assert {"h5", "new"} <= run.ids()
    assert run.poll(LATE).counts.removed == 1
    assert run.ids() == {r.source_player_id for r in LATE}
    assert not run.holds.pending


def test_a_one_poll_glitch_is_cleared() -> None:
    run = started()
    run.poll([r for r in BASE if r.source_player_id != "h13"])
    back = run.poll(BASE)
    assert (back.counts.cleared, back.counts.removed) == (1, 0)
    assert LineupFlagCode.HOLD_CLEARED in back.flags
    assert not run.holds.pending


@pytest.mark.parametrize("status", [s for s in MatchStatus if s is not MatchStatus.NOT_STARTED])
def test_nothing_is_removed_unless_not_started(status: MatchStatus) -> None:
    run = started()
    run.context = replace(run.context, status=status)
    for _ in range(5):
        result = run.poll(LATE)
        assert result.counts.removed == 0
        assert LineupFlagCode.SHRANK_AFTER_KICKOFF in result.flags
    assert LineupFlagCode.HOLD_EXPIRED in run.poll(LATE, seconds=601).flags
    assert "h5" in run.ids()


def test_a_late_status_after_the_kickoff_time_removes_nothing() -> None:
    run = started()
    run.poll(LATE, seconds=3 * 3600)
    assert run.poll(LATE).counts.removed == 0


@pytest.mark.parametrize("gone", [{"h1", "h2", "h3", "h4"}, {f"h{n}" for n in range(9, 15)}])
def test_mass_removal_needs_one_more_poll(gone: set[str]) -> None:
    # The second case leaves eight starters.
    run = started()
    short = [r for r in BASE if r.source_player_id not in gone]
    for _ in range(2):
        result = run.poll(short)
        assert (result.counts.held, result.counts.removed) == (len(gone), 0)
        assert LineupFlagCode.MASS_REMOVAL in result.flags
    assert len(run.holds.pending) == 1
    assert run.poll(short).counts.removed == len(gone)


def test_a_restart_in_the_middle_of_a_hold_only_delays() -> None:
    run = started()
    run.poll(LATE)
    run.holds = LineupHoldState()
    assert run.poll(LATE).counts.removed == 0
    assert run.poll(LATE).counts.removed == 1


@pytest.mark.parametrize("availability", [LineupAvailability.PREDICTED, LineupAvailability.ABSENT])
def test_a_not_official_answer_neither_confirms_nor_clears(
    availability: LineupAvailability,
) -> None:
    run = started()
    run.poll(LATE)
    before = (copy.deepcopy(run.stored), run.holds)
    result = run.poll([], availability)
    assert LineupFlagCode.NOT_OFFICIAL in result.flags
    assert (run.stored, run.holds) == before
    assert run.poll(LATE).counts.removed == 1


def test_a_not_official_answer_lets_a_hold_expire() -> None:
    run = started()
    run.poll(LATE)
    result = run.poll([], LineupAvailability.ABSENT, seconds=601)
    assert result.counts.expired == 1
    assert not run.holds.pending


def test_the_poll_that_expires_a_hold_starts_a_new_round() -> None:
    run = started()
    run.poll(LATE)
    result = run.poll(LATE, seconds=601)
    assert (result.counts.expired, result.counts.held, result.counts.removed) == (1, 1, 0)
    assert run.holds.pending[0].polls == 1
    assert run.holds.pending[0].since == run.now


def test_a_hold_at_exactly_the_expiry_still_counts() -> None:
    run = started()
    run.poll(LATE)
    assert run.poll(LATE, seconds=600).counts.removed == 1


def test_the_same_moment_does_not_count_twice() -> None:
    run = started()
    run.poll(LATE)
    assert run.poll(LATE, seconds=0).counts.removed == 0


def test_a_confirmation_count_of_three() -> None:
    run = started(3)
    assert run.poll(LATE).counts.removed == 0
    assert run.poll(LATE).counts.removed == 0
    assert run.poll(LATE).counts.removed == 1


def test_a_move_to_the_other_team_is_a_removal_and_an_addition() -> None:
    run = started()
    moved = change("h13", team_name="Made Up Away", shirt_number=33)
    first = run.poll(moved)
    assert (first.counts.inserted, first.counts.held) == (1, 1)
    assert run.poll(moved).counts.removed == 1
    assert [e.team_id for e in run.stored if e.source_player_id == "h13"] == ["away"]


def test_a_name_correction_under_a_name_key_is_remove_and_add_with_a_blocked_number() -> None:
    run = Run()
    old = player(None, number=40, name="Made Up Old")
    new = player(None, number=40, name="Made Up Corrected")
    run.poll([*BASE, old])
    first = run.poll([*BASE, new])
    assert (first.counts.inserted, first.counts.held) == (1, 1)
    assert LineupFlagCode.NUMBER_BLOCKED in first.flags
    second = run.poll([*BASE, new])
    assert (second.counts.removed, second.counts.updated) == (1, 1)
    assert second.decisions[0].action is LineupAction.REMOVE
    assert [e.shirt_number for e in run.stored if e.player_name == "Made Up Corrected"] == [40]


def test_a_shared_number_is_written_empty() -> None:
    result = Run().poll(change("h2", shirt_number=1))
    inserted = [d.entry for d in result.decisions if d.entry and d.team_id == "home"]
    assert [e.source_player_id for e in inserted if e.shirt_number is None] == ["h1", "h2"]
    assert LineupFlagCode.DUPLICATE_NUMBER in result.flags


def test_a_duplicate_player_is_used_once() -> None:
    result = Run().poll([*BASE, BASE[0]])
    assert (result.counts.inserted, result.counts.ignored) == (28, 1)


def test_an_unknown_team_writes_nothing() -> None:
    run = started()
    result = run.poll(change("h1", team_name="Somebody Else"))
    assert LineupFlagCode.UNKNOWN_TEAM in result.flags
    assert result.counts.unchanged == 28
    assert not run.holds.pending


def test_entries_of_another_source_are_ignored_and_never_changed() -> None:
    run = started()
    foreign = [replace(e, source=Source.SCORES365) for e in run.stored]
    run.stored += foreign
    run.poll(LATE)
    result = run.poll(LATE)
    assert result.counts.ignored == 28
    assert [e for e in run.stored if e.source is Source.SCORES365] == foreign


def test_inputs_are_not_changed_and_results_are_equal() -> None:
    run = started()
    run.poll(LATE)
    records = answer(LATE)
    before = copy.deepcopy((run.context, run.stored, records, run.holds))
    results = [
        decide_lineup_update(
            run.context, run.stored, records, run.holds, now=run.now, settings=run.settings
        )
        for _ in range(2)
    ]
    assert (run.context, run.stored, records, run.holds) == before
    assert results[0] == results[1]
    with pytest.raises(FrozenInstanceError):
        results[0].counts.held = 0  # type: ignore[misc]


def test_now_must_be_aware() -> None:
    run = Run()
    with pytest.raises(ValueError, match="timezone"):
        decide_lineup_update(
            run.context,
            [],
            answer(BASE),
            run.holds,
            now=NOW.replace(tzinfo=None),
            settings=run.settings,
        )


def test_every_code_has_a_rule_and_a_safe_message() -> None:
    assert set(LINEUP_FLAG_RULES) == set(LineupFlagCode)
    for code in LineupFlagCode:
        flag = LineupFlag(code)
        assert flag.message and "made up" not in flag.message.lower()
