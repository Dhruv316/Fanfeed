"""A14 step 1: the event update types. Offline, MADE UP data. No decision logic is tested here
because none exists yet (step 2)."""

import dataclasses
from datetime import UTC, datetime, timedelta, timezone

import pytest

from fanfeed.domain.enums import CardColour, EventStatus, EventType, Source
from fanfeed.domain.events import CardEvent, GoalEvent, SubstitutionEvent
from fanfeed.validate.event_update_flags import (
    EVENT_FLAG_RULES,
    EventFlag,
    EventFlagCode,
)
from fanfeed.validate.event_update_types import (
    EVENT_FIELD_ORDER,
    FIELDS_OF_KIND,
    EmptyListCount,
    EventAction,
    EventDecision,
    EventField,
    EventFieldChange,
    EventHoldState,
    EventUpdateCounts,
    EventUpdateResult,
    GoalConsistencyReport,
    MatchContext,
    PendingEventHold,
    StoredEvent,
)
from fanfeed.validate.fixture_flags import FlagSeverity

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
KEY = "v1:" + "a" * 64


def _context(**overrides: object) -> MatchContext:
    values: dict[str, object] = {
        "match_id": "m1",
        "home_team_id": "t-home",
        "away_team_id": "t-away",
        "home_team_name": "Home FC",
        "away_team_name": "Away United",
    }
    values.update(overrides)
    return MatchContext(**values)  # type: ignore[arg-type]


def _goal_stored(**overrides: object) -> StoredEvent:
    values: dict[str, object] = {
        "dedupe_key": KEY,
        "type": EventType.GOAL,
        "status": EventStatus.VALID,
        "minute": 6,
        "team_id": "t-home",
        "source": Source.FLASHSCORE,
        "player_name": "Marc Pubill",
    }
    values.update(overrides)
    return StoredEvent(**values)  # type: ignore[arg-type]


def _insert_changes(kind: EventType = EventType.GOAL) -> tuple[EventFieldChange, ...]:
    return tuple(EventFieldChange(field, _value(field, kind)) for field in FIELDS_OF_KIND[kind])


def _value(field: EventField, kind: EventType) -> EventType | CardColour | str | int | None:
    values: dict[EventField, EventType | CardColour | str | int | None] = {
        EventField.TYPE: kind,
        EventField.MINUTE: 6,
        EventField.ADDED_TIME: None,
        EventField.TEAM_ID: "t-home",
        EventField.COLOUR: CardColour.YELLOW,
        EventField.ASSIST_PLAYER_NAME: None,
    }
    return values.get(field, "A Player")


# ------------------------------------------------------------------ MatchContext


def test_a_context_resolves_sides_and_team_ids_by_the_exact_name() -> None:
    context = _context(home_score=1, away_score=0)
    assert context.side_of("Home FC") == "home"
    assert context.side_of("Away United") == "away"
    assert context.team_id_of("Away United") == "t-away"
    assert context.team_id_of("Home FC") == "t-home"
    with pytest.raises(ValueError, match="neither"):
        context.side_of("home fc")


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"match_id": ""}, "match_id"),
        ({"home_team_id": " x"}, "home_team_id"),
        ({"away_team_name": ""}, "away_team_name"),
        ({"away_team_id": "t-home"}, "different"),
        ({"away_team_name": "HOME fc"}, "different teams"),
        ({"home_score": 1}, "both be set"),
        ({"home_score": -1, "away_score": 0}, "0 or more"),
    ],
)
def test_a_bad_context_fails_clearly(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _context(**overrides)


def test_a_context_is_immutable_and_compares_by_value() -> None:
    context = _context()
    assert context == _context()
    assert hash(context) == hash(_context())
    with pytest.raises(dataclasses.FrozenInstanceError):
        context.match_id = "other"  # type: ignore[misc]


# ------------------------------------------------------------------ StoredEvent


def test_a_stored_event_equals_one_with_the_same_fields_and_is_immutable() -> None:
    assert _goal_stored() == _goal_stored()
    assert _goal_stored() != _goal_stored(status=EventStatus.VOIDED)
    with pytest.raises(dataclasses.FrozenInstanceError):
        _goal_stored().minute = 7  # type: ignore[misc]


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"dedupe_key": ""}, "dedupe_key"),
        ({"minute": -1}, "minute"),
        ({"added_time": 0}, "added_time"),
        ({"player_name": None}, "needs player_name"),
        ({"colour": CardColour.RED}, "cannot have colour"),
        ({"player_on_name": "X Y"}, "cannot have player_on_name"),
        ({"assist_player_name": "marc pubill"}, "own goal"),
    ],
)
def test_a_bad_stored_goal_fails_clearly(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _goal_stored(**overrides)


def test_card_and_substitution_rules_of_the_stored_view() -> None:
    with pytest.raises(ValueError, match="needs colour"):
        StoredEvent(
            dedupe_key=KEY,
            type=EventType.CARD,
            status=EventStatus.VALID,
            minute=5,
            team_id="t",
            source=Source.FLASHSCORE,
            player_name="A B",
        )
    with pytest.raises(ValueError, match="needs player_off_name"):
        StoredEvent(
            dedupe_key=KEY,
            type=EventType.SUBSTITUTION,
            status=EventStatus.VALID,
            minute=5,
            team_id="t",
            source=Source.FLASHSCORE,
            player_on_name="A B",
        )
    with pytest.raises(ValueError, match="different players"):
        StoredEvent(
            dedupe_key=KEY,
            type=EventType.SUBSTITUTION,
            status=EventStatus.VALID,
            minute=5,
            team_id="t",
            source=Source.FLASHSCORE,
            player_on_name="A B",
            player_off_name="a b",
        )


def test_a_stored_event_is_built_from_each_a02_model() -> None:
    common = {
        "match_id": "m1",
        "minute": 90,
        "added_time": 5,
        "team_id": "t-home",
        "source": Source.SCORES365,
        "dedupe_key": KEY,
        "updated_at": NOW,
    }
    goal = StoredEvent.from_event(GoalEvent(**common, player_name="A B", assist_player_name="C D"))
    assert (goal.type, goal.player_name, goal.assist_player_name) == (
        EventType.GOAL,
        "A B",
        "C D",
    )
    assert goal.added_time == 5
    card = StoredEvent.from_event(CardEvent(**common, player_name="A B", colour=CardColour.RED))
    assert (card.colour, card.player_name) == (CardColour.RED, "A B")
    sub = StoredEvent.from_event(
        SubstitutionEvent(**common, player_on_name="A B", player_off_name="C D")
    )
    assert (sub.player_on_name, sub.player_off_name, sub.player_name) == ("A B", "C D", None)
    voided = StoredEvent.from_event(
        GoalEvent(**{**common, "status": EventStatus.VOIDED}, player_name="A B")
    )
    assert voided.status is EventStatus.VOIDED


# ------------------------------------------------------------------ flags


def test_every_flag_code_has_a_rule_and_a_short_safe_message() -> None:
    assert set(EVENT_FLAG_RULES) == set(EventFlagCode)
    for code in EventFlagCode:
        flag = EventFlag(code)
        assert 0 < len(flag.message) <= 80
        assert flag.message == flag.message.strip()
        assert flag.severity in FlagSeverity
        assert flag.creates_hold == (flag.severity is FlagSeverity.ERROR)


def test_the_suspicious_codes_are_the_five_hold_codes() -> None:
    # Step 2 renamed two codes (reappeared, too_many_vanished), added `kind_changed` and made
    # `too_many_events` an information code (a sanity flag that never blocks).
    holds = {code for code in EventFlagCode if EventFlag(code).creates_hold}
    assert holds == {
        EventFlagCode.EVENT_VANISHED,
        EventFlagCode.EVENT_REINSTATED_PENDING,
        EventFlagCode.MASS_VANISH,
        EventFlagCode.EMPTY_EVENT_LIST,
        EventFlagCode.KIND_CHANGED,
    }


# ------------------------------------------------------------------ EventDecision


def test_a_decision_per_action_can_be_built() -> None:
    assert EventDecision(KEY, EventAction.NO_CHANGE).changes == ()
    assert EventDecision(KEY, EventAction.VOID).action is EventAction.VOID
    assert EventDecision(KEY, EventAction.REINSTATE).action is EventAction.REINSTATE
    for kind in EventType:
        insert = EventDecision(KEY, EventAction.INSERT, changes=_insert_changes(kind))
        assert tuple(c.field for c in insert.changes) == FIELDS_OF_KIND[kind]
    update = EventDecision(
        KEY,
        EventAction.UPDATE,
        changes=(EventFieldChange(EventField.MINUTE, 7),),
        flags=(EventFlag(EventFlagCode.EVENT_CORRECTED),),
    )
    assert update.flag_codes == (EventFlagCode.EVENT_CORRECTED,)
    hold = EventDecision(
        KEY,
        EventAction.HOLD,
        flags=(EventFlag(EventFlagCode.EVENT_VANISHED),),
        held_action=EventAction.VOID,
    )
    assert hold.held_action is EventAction.VOID


def test_a_none_value_is_a_real_change() -> None:
    change = EventFieldChange(EventField.ASSIST_PLAYER_NAME, None)
    decision = EventDecision(KEY, EventAction.UPDATE, changes=(change,))
    assert decision.changes[0].value is None


def test_decisions_are_immutable_and_compare_by_value() -> None:
    first = EventDecision(KEY, EventAction.NO_CHANGE)
    assert first == EventDecision(KEY, EventAction.NO_CHANGE)
    assert first != EventDecision(KEY, EventAction.VOID)
    with pytest.raises(dataclasses.FrozenInstanceError):
        first.action = EventAction.VOID  # type: ignore[misc]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"action": EventAction.INSERT}, "event type"),
        (
            {"action": EventAction.INSERT, "changes": _insert_changes()[:-1]},
            "exactly the fields",
        ),
        ({"action": EventAction.UPDATE}, "at least one"),
        (
            {
                "action": EventAction.UPDATE,
                "changes": (
                    EventFieldChange(EventField.MINUTE, 7),
                    EventFieldChange(EventField.MINUTE, 8),
                ),
            },
            "twice",
        ),
        (
            {
                "action": EventAction.UPDATE,
                "changes": (
                    EventFieldChange(EventField.PLAYER_NAME, "A B"),
                    EventFieldChange(EventField.MINUTE, 8),
                ),
            },
            "fixed field order",
        ),
        (
            {"action": EventAction.VOID, "changes": (EventFieldChange(EventField.MINUTE, 7),)},
            "carries no changes",
        ),
        ({"action": EventAction.HOLD}, "names what is held"),
        (
            {"action": EventAction.HOLD, "held_action": EventAction.VOID},
            "needs at least one flag",
        ),
        (
            {
                "action": EventAction.HOLD,
                "held_action": EventAction.VOID,
                "flags": (EventFlag(EventFlagCode.HOLD_PENDING),),
            },
            "needs at least one flag",
        ),
        (
            {
                "action": EventAction.HOLD,
                "held_action": EventAction.HOLD,
                "flags": (EventFlag(EventFlagCode.EVENT_VANISHED),),
            },
            "names what is held",
        ),
        ({"action": EventAction.VOID, "held_action": EventAction.VOID}, "only a hold"),
    ],
)
def test_a_contradictory_decision_fails_clearly(kwargs: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        EventDecision(KEY, **kwargs)  # type: ignore[arg-type]


def test_the_field_order_is_the_enum_order() -> None:
    assert tuple(EventField) == EVENT_FIELD_ORDER
    for fields in FIELDS_OF_KIND.values():
        assert list(fields) == sorted(fields, key=EVENT_FIELD_ORDER.index)


# ------------------------------------------------------------------ hold state


def _hold(match_id: str = "m1", key: str = KEY, **overrides: object) -> PendingEventHold:
    values: dict[str, object] = {
        "match_id": match_id,
        "dedupe_key": key,
        "held_action": EventAction.VOID,
        "flags": (EventFlagCode.EVENT_VANISHED,),
        "since": NOW,
        "agreeing_polls": 1,
        "source": Source.FLASHSCORE,
    }
    values.update(overrides)
    return PendingEventHold(**values)  # type: ignore[arg-type]


def test_a_hold_state_looks_up_holds_and_empty_polls() -> None:
    state = EventHoldState(
        holds=(_hold("m1", "k1"), _hold("m1", "k2"), _hold("m2", "k1")),
        empty_lists=(EmptyListCount("m1", 2),),
    )
    found = state.pending_for("m1", "k2")
    assert found is not None
    assert found.dedupe_key == "k2"
    assert state.pending_for("m2", "k2") is None
    assert state.empty_polls("m1") == 2
    assert state.empty_polls("m2") == 0
    assert EventHoldState() == EventHoldState(holds=(), empty_lists=())


def test_a_hold_state_must_be_sorted_and_without_repeats() -> None:
    with pytest.raises(ValueError, match="sorted"):
        EventHoldState(holds=(_hold("m2", "k1"), _hold("m1", "k1")))
    with pytest.raises(ValueError, match="repeats"):
        EventHoldState(holds=(_hold("m1", "k1"), _hold("m1", "k1")))
    with pytest.raises(ValueError, match="sorted"):
        EventHoldState(empty_lists=(EmptyListCount("m2", 1), EmptyListCount("m1", 1)))


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"match_id": ""}, "match_id"),
        ({"since": datetime(2026, 12, 8, 10, 0)}, "timezone-aware"),
        ({"agreeing_polls": 0}, "1 or more"),
        ({"agreeing_polls": True}, "1 or more"),
        ({"flags": ()}, "at least one flag"),
        ({"held_action": EventAction.HOLD}, "names what is held"),
    ],
)
def test_a_bad_hold_fails_clearly(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _hold(**overrides)  # type: ignore[arg-type]


def test_an_aware_non_utc_time_is_accepted_and_a_zero_empty_count_is_not() -> None:
    assert _hold(since=NOW.astimezone(timezone(timedelta(hours=5, minutes=30)))).agreeing_polls == 1
    with pytest.raises(ValueError, match="1 or more"):
        EmptyListCount("m1", 0)


# ------------------------------------------------------------------ report and result


def test_the_consistency_report_compares_goals_with_the_score() -> None:
    assert GoalConsistencyReport(5, 6, 5, 6).consistent is True
    assert GoalConsistencyReport(5, 6, 5, 5).consistent is False
    assert GoalConsistencyReport(5, 6, None, None).consistent is None
    with pytest.raises(ValueError, match="both be set"):
        GoalConsistencyReport(1, 0, 1, None)
    with pytest.raises(ValueError, match="negative"):
        GoalConsistencyReport(-1, 0, None, None)


def test_the_result_container_holds_decisions_state_counts_and_the_report_slot() -> None:
    decision = EventDecision(KEY, EventAction.NO_CHANGE)
    result = EventUpdateResult(
        decisions=(decision,),
        hold_state=EventHoldState(),
        counts=EventUpdateCounts(no_change=1),
    )
    assert result.decisions == (decision,)
    assert result.consistency is None
    assert result.flags == ()
    assert result.counts.no_change == 1
    assert result == EventUpdateResult(
        (decision,), EventHoldState(), EventUpdateCounts(no_change=1)
    )
    with pytest.raises(ValueError, match="count"):
        EventUpdateCounts(held=-1)


# ------------------------------------------------------------------ safe messages


def test_validation_errors_never_hold_a_player_name() -> None:
    secret = "Secret Playername"
    with pytest.raises(ValueError, match="own goal") as caught:
        _goal_stored(player_name=secret, assist_player_name=secret.lower())
    assert "Secret" not in str(caught.value)
    with pytest.raises(ValueError) as other:
        _goal_stored(player_name=None, colour=CardColour.RED, assist_player_name=secret)
    assert "Secret" not in str(other.value)
