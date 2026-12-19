"""A14 step 3: the event rules stay pure, fast enough, and free of I/O. MADE UP data.

Pure = no network, no clock, no randomness, inputs never changed (deep copies are compared before
and after: stored events, records, the hold state, the settings and the context, and the result
container too). The speed test measures one call for 80 events of one match and 20 calls (the
function decides ONE match per call) for 20 matches, with GENEROUS limits so it cannot flake. The
numbers and the CPU arithmetic are in docs/BUILD_LOG.md ("A14 step 3").
"""

import copy
import re
import socket
import statistics
import time
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from fanfeed.config.event_update import EventUpdateSettings
from fanfeed.domain.enums import EventStatus, Source
from fanfeed.sources.records import EventRecord, GoalRecord
from fanfeed.validate import event_identity, event_update, event_update_fields, goal_consistency
from fanfeed.validate.event_update import decide_event_updates
from fanfeed.validate.event_update_flags import EventFlagCode as F
from fanfeed.validate.event_update_types import (
    EventAction,
    EventHoldState,
    EventUpdateResult,
    MatchContext,
    PendingEventHold,
    StoredEvent,
)
from fanfeed.validate.goal_consistency import check_goal_consistency
from tests.unit.event_identity_helpers import AWAY, HOME
from tests.unit.event_update_helpers import NOW, Sim, card, goal, stored_from, substitution

SOURCE = Source.FLASHSCORE
SETTINGS = EventUpdateSettings()
# The busy call needs three missing events in one round without a bulk hold.
BUSY_SETTINGS = EventUpdateSettings(event_max_voided_per_round=3)


def _records(count: int) -> list[EventRecord]:
    """MADE UP: `count` distinct Flashscore events (goals, cards, substitutions) of one match."""
    records: list[EventRecord] = []
    for i in range(count):
        team = HOME if i % 2 == 0 else AWAY
        minute = 1 + i % 90
        incident = f"fs-{i}"
        if i % 4 == 0:
            records.append(
                goal(
                    source=SOURCE,
                    team=team,
                    minute=minute,
                    player=f"Scorer {i}",
                    incident_id=incident,
                )
            )
        elif i % 4 == 1:
            records.append(
                card(
                    source=SOURCE,
                    team=team,
                    minute=minute,
                    player=f"Carded {i}",
                    incident_id=incident,
                )
            )
        else:
            records.append(
                substitution(
                    source=SOURCE,
                    team=team,
                    minute=minute,
                    player_on=f"On {i}",
                    player_off=f"Off {i}",
                    incident_id=incident,
                )
            )
    return records


def _context(number: int) -> MatchContext:
    return MatchContext(f"m-{number}", "t-h", "t-a", HOME, AWAY, 20, 20)


def _busy_inputs() -> tuple[MatchContext, list[StoredEvent], list[EventRecord], EventHoldState]:
    """Every path in one call: insert, update, no_change, hold, void, reinstate, expiry, clear."""
    context = _context(0)
    base = _records(30)
    stored = stored_from(context, base)
    stored[5] = replace(stored[5], status=EventStatus.VOIDED)
    stored[6] = replace(stored[6], status=EventStatus.VOIDED)
    # Stored events 10, 11 and 12 are missing: 10 is held (new), 11 has a hold that confirms,
    # 12 has a hold that expired.
    records = [record for i, record in enumerate(base) if i not in (10, 11, 12)]
    records.append(
        goal(source=SOURCE, team=HOME, minute=88, player="New Scorer", incident_id="fs-new")
    )
    assert isinstance(records[0], GoalRecord)
    records[0] = records[0].model_copy(update={"assist_player_name": "Late Assist"})  # a correction
    keys = [e.dedupe_key for e in stored]

    def hold(index: int, action: EventAction, flags, age: float, polls: int) -> PendingEventHold:  # type: ignore[no-untyped-def]
        return PendingEventHold(
            match_id=context.match_id,
            dedupe_key=keys[index],
            held_action=action,
            flags=flags,
            since=NOW - timedelta(seconds=age),
            agreeing_polls=polls,
            source=SOURCE,
        )

    holds = [
        hold(11, EventAction.VOID, (F.EVENT_VANISHED,), 30, 1),
        hold(12, EventAction.VOID, (F.EVENT_VANISHED,), 999, 1),
        hold(5, EventAction.REINSTATE, (F.EVENT_REINSTATED_PENDING,), 30, 1),
        hold(20, EventAction.VOID, (F.EVENT_VANISHED,), 30, 1),  # present again: cleared
    ]
    state = EventHoldState(holds=tuple(sorted(holds, key=lambda h: (h.match_id, h.dedupe_key))))
    return context, stored, records, state


def _call(
    context: MatchContext,
    stored: list[StoredEvent],
    records: list[EventRecord],
    state: EventHoldState,
) -> EventUpdateResult:
    return decide_event_updates(
        context,
        stored,
        records,
        source=SOURCE,
        complete=True,
        hold_state=state,
        now=NOW,
        settings=BUSY_SETTINGS,
    )


def test_the_busy_call_reaches_every_decision_kind() -> None:
    result = _call(*_busy_inputs())
    kinds = {d.action for d in result.decisions}
    assert kinds == {
        EventAction.INSERT,
        EventAction.UPDATE,
        EventAction.NO_CHANGE,
        EventAction.HOLD,
        EventAction.VOID,
        EventAction.REINSTATE,
    }
    assert result.counts.expired == 1 and result.counts.cleared >= 1
    assert result.consistency is not None


def test_the_busy_call_changes_no_input_and_is_deterministic() -> None:
    context, stored, records, state = _busy_inputs()
    before = copy.deepcopy((context, stored, records, state, BUSY_SETTINGS))
    first = _call(context, stored, records, state)
    second = _call(context, stored, records, state)
    assert (context, stored, records, state, BUSY_SETTINGS) == before
    assert first == second
    # The result is data of its own: changing a copy of it changes no input and no other result.
    container = copy.deepcopy(first)
    assert container == first and container.consistency == first.consistency


def test_the_report_function_changes_no_input_and_is_deterministic() -> None:
    context, stored, _, _ = _busy_inputs()
    before = copy.deepcopy((context, stored))
    first = check_goal_consistency(context, stored, source=SOURCE)
    second = check_goal_consistency(context, stored, source=SOURCE)
    assert (context, stored) == before
    assert first == second


def test_no_network_and_no_clock_in_the_busy_call() -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("the pure functions must not touch the network or the clock")

    inputs = _busy_inputs()
    with (
        patch.object(socket, "socket", boom),
        patch.object(socket, "create_connection", boom),
        patch.object(socket, "getaddrinfo", boom),
        patch("time.time", boom),
        patch("time.monotonic", boom),
        patch("time.perf_counter", boom),
        patch("time.sleep", boom),
    ):
        result = _call(*inputs)
        check_goal_consistency(inputs[0], inputs[1], source=SOURCE)
    assert result.decisions


def test_the_rule_modules_import_no_io_clock_or_random() -> None:
    banned = re.compile(
        r"^\s*(?:import|from)\s+(?:time|socket|random|secrets|os|sys|subprocess|pathlib|asyncio"
        r"|threading|urllib|http|httpx|requests|curl_cffi|psycopg|structlog|logging)\b",
        re.MULTILINE,
    )
    for module in (event_update, event_update_fields, event_identity, goal_consistency):
        assert module.__file__ is not None
        text = Path(module.__file__).read_text(encoding="utf-8")
        assert not banned.findall(text), module.__name__
        assert "datetime.now" not in text and "utcnow" not in text and "today(" not in text


# --- speed ------------------------------------------------------------------------------------


def _speed_case(number: int) -> tuple[MatchContext, list[StoredEvent], list[EventRecord]]:
    """MADE UP: 80 stored events; the list has 4 missing (a bulk hold), 3 corrected goals, 1 new."""
    context = _context(number)
    base = _records(80)
    stored = stored_from(context, base)
    records = [r for i, r in enumerate(base) if i not in (7, 19, 31, 43)]
    goals = [i for i, record in enumerate(records) if isinstance(record, GoalRecord)][:3]
    for index in goals:
        records[index] = records[index].model_copy(update={"assist_player_name": "Assist"})
    records.append(goal(source=SOURCE, team=HOME, minute=90, player="Late", incident_id="fs-late"))
    return context, stored, records


def _time_one(case: tuple[MatchContext, list[StoredEvent], list[EventRecord]]) -> float:
    context, stored, records = case
    start = time.perf_counter()
    result = decide_event_updates(
        context,
        stored,
        records,
        source=SOURCE,
        complete=True,
        hold_state=EventHoldState(),
        now=NOW,
        settings=SETTINGS,
    )
    elapsed = time.perf_counter() - start
    assert result.counts.held == 4 and result.counts.updated == 3 and result.counts.inserted == 1
    return elapsed


def measure(runs: int = 30) -> dict[str, tuple[float, float, float]]:
    """(best, median, worst) seconds for 1 match of 80 events and for 20 matches of 80 events."""
    one = _speed_case(0)
    twenty = [_speed_case(n) for n in range(20)]
    singles = [_time_one(one) for _ in range(runs)]
    groups = [sum(_time_one(case) for case in twenty) for _ in range(runs)]
    return {
        "1 match, 80 events": (min(singles), statistics.median(singles), max(singles)),
        "20 matches, 80 events each": (min(groups), statistics.median(groups), max(groups)),
    }


def test_one_match_of_80_events_is_far_inside_one_tick() -> None:
    times = [_time_one(_speed_case(0)) for _ in range(10)]
    assert statistics.median(times) < 0.5, "80 events of one match must take well under 0.5 s"


def test_twenty_matches_of_80_events_are_far_inside_one_tick() -> None:
    cases = [_speed_case(n) for n in range(20)]
    start = time.perf_counter()
    for case in cases:
        _time_one(case)
    assert time.perf_counter() - start < 5.0, "20 matches must take well under 5 s (a tick is 15 s)"


def test_the_cost_grows_roughly_with_the_number_of_events() -> None:
    def run(count: int) -> float:
        context = _context(0)
        base = _records(count)
        stored = stored_from(context, base)
        best = float("inf")
        for _ in range(5):
            start = time.perf_counter()
            decide_event_updates(
                context,
                stored,
                base,
                source=SOURCE,
                complete=True,
                hold_state=EventHoldState(),
                now=NOW,
                settings=SETTINGS,
            )
            best = min(best, time.perf_counter() - start)
        return best

    small, large = run(20), run(80)
    assert large < max(small, 1e-4) * 4 * 20, "four times the events must not cost 80 times more"


def test_sim_polls_are_cheap_too() -> None:
    sim = Sim(context=_context(0), source=SOURCE)
    records = _records(80)
    start = time.perf_counter()
    for _ in range(20):
        sim.poll(records)
    assert time.perf_counter() - start < 5.0
    assert len(sim.store) == 80
