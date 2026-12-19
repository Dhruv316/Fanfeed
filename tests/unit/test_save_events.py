"""The events save step (A14c step 3), offline, with a fake repository.

Everything here is MADE UP (names, ids, times) and proves nothing about a real site or about
PostgreSQL. The record SHAPES are the real ones. The decisions come from the real A14
`decide_event_updates`, except where a test needs a decision the rules do not give on demand
(a void, a reinstate, a hold): those are built by hand with the real `EventDecision` type.
The real events of both sources are in `tests/integration/test_save_events_integration.py`.
"""

import dataclasses
import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from fanfeed.config.event_update import EventUpdateSettings
from fanfeed.db import event_store
from fanfeed.db.event_store import DatabaseEventStore
from fanfeed.db.match_events import (
    EventColumn,
    EventInsert,
    EventReinstate,
    EventUpdate,
    EventVoid,
    StoredEventRow,
)
from fanfeed.domain.enums import CardColour, EventStatus, EventType, Source
from fanfeed.domain.errors import DatabaseConstraintError
from fanfeed.pipeline import save_events
from fanfeed.pipeline.save_events import (
    EventSaveError,
    EventSaveReport,
    plan_event_writes,
    read_stored_events,
    save_event_decisions,
    stored_event_of,
)
from fanfeed.sources.records import EventRecord
from fanfeed.validate.event_identity import event_dedupe_keys
from fanfeed.validate.event_update import decide_event_updates
from fanfeed.validate.event_update_flags import EventFlag, EventFlagCode
from fanfeed.validate.event_update_types import (
    EventAction,
    EventDecision,
    EventField,
    EventFieldChange,
    EventHoldState,
    MatchContext,
    StoredEvent,
)
from tests.fakes.event_store import InMemoryEventStore
from tests.unit.event_identity_helpers import AWAY, CONTEXT, HOME, card, goal, substitution

SOURCE = Source.SCORES365
NOW = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)
LATER = NOW + timedelta(minutes=5)
SETTINGS = EventUpdateSettings()
SECRET = "postgresql://user:made-up-password@db.example.invalid/x"


def records(source: Source = SOURCE) -> list[EventRecord]:
    """MADE UP, shaped like the real events: a goal with assist, a card, a substitution.

    Flashscore records carry the source's own incident id (as the real ones always do), so a
    corrected minute keeps the key and becomes an UPDATE; a 365Scores key holds the minute.
    """
    ids = (
        ("made-up-i-1", "made-up-i-2", "made-up-i-3")
        if source is Source.FLASHSCORE
        else (None,) * 3
    )
    return [
        goal(
            source=source,
            minute=6,
            player="Made Up Scorer",
            assist="Made Up Assister",
            incident_id=ids[0],
        ),
        card(source=source, minute=78, player="Made Up Defender", incident_id=ids[1]),
        substitution(
            source=source,
            minute=73,
            player_on="Made Up On",
            player_off="Made Up Off",
            incident_id=ids[2],
        ),
    ]


def decide(
    stored: Sequence[StoredEvent],
    recs: Sequence[EventRecord],
    *,
    source: Source = SOURCE,
    context: MatchContext = CONTEXT,
    hold_state: EventHoldState | None = None,
    now: datetime = NOW,
) -> tuple[EventDecision, ...]:
    return decide_event_updates(
        context,
        stored,
        recs,
        source=source,
        complete=True,
        hold_state=hold_state or EventHoldState(),
        now=now,
        settings=SETTINGS,
    ).decisions


async def poll(
    store: InMemoryEventStore,
    recs: Sequence[EventRecord],
    *,
    source: Source = SOURCE,
    at: datetime = NOW,
) -> EventSaveReport:
    """read, decide, save: the three lines the poll job of A14d will have."""
    stored = await read_stored_events(store, source, CONTEXT)
    decisions = decide(stored, recs, source=source, now=at)
    return await save_event_decisions(
        store, decisions, context=CONTEXT, source=source, now=at, records=recs
    )


def hand(
    action: EventAction,
    key: str = "made-up-key",
    changes: tuple[EventFieldChange, ...] = (),
    flags: tuple[EventFlag, ...] = (),
    held_action: EventAction | None = None,
) -> EventDecision:
    return EventDecision(key, action, changes, flags, held_action)


def row_of(
    event: StoredEvent, *, match_id: str = CONTEXT.match_id, incident: str | None = None
) -> StoredEventRow:
    return StoredEventRow(
        id="made-up-row",
        match_id=match_id,
        dedupe_key=event.dedupe_key,
        type=event.type,
        status=event.status,
        voided_at=NOW if event.status is EventStatus.VOIDED else None,
        minute=event.minute,
        added_time=event.added_time,
        team_id=event.team_id,
        player_name=event.player_name,
        assist_player_name=event.assist_player_name,
        colour=event.colour,
        player_on_name=event.player_on_name,
        player_off_name=event.player_off_name,
        source_event_id=incident,
        raw_kind=None,
        source=event.source,
    )


# ---- every decision kind becomes the right write ----------------------------------------------


async def test_inserts_become_full_inserts_with_source_match_key_and_team_ids() -> None:
    recs = records()
    decisions = decide([], recs)
    plan = plan_event_writes(decisions, context=CONTEXT, source=SOURCE, now=NOW, records=recs)
    keys = event_dedupe_keys(CONTEXT, recs)
    assert all(isinstance(w, EventInsert) for w in plan.writes)
    scorer, defender, substitute = plan.writes
    assert isinstance(scorer, EventInsert)
    assert (scorer.match_id, scorer.source, scorer.dedupe_key) == (
        CONTEXT.match_id,
        SOURCE,
        keys[0],
    )
    assert (scorer.type, scorer.minute, scorer.team_id) == (EventType.GOAL, 6, "team-home")
    assert (scorer.player_name, scorer.assist_player_name) == ("Made Up Scorer", "Made Up Assister")
    assert (scorer.colour, scorer.player_on_name, scorer.player_off_name) == (None, None, None)
    assert isinstance(defender, EventInsert)
    assert (defender.type, defender.team_id, defender.colour) == (
        EventType.CARD,
        "team-away",
        CardColour.YELLOW,
    )
    assert defender.assist_player_name is None and defender.player_on_name is None
    assert isinstance(substitute, EventInsert)
    assert (substitute.player_on_name, substitute.player_off_name, substitute.player_name) == (
        "Made Up On",
        "Made Up Off",
        None,
    )
    assert {w.updated_at for w in plan.writes if isinstance(w, EventInsert)} == {NOW}
    assert (plan.no_change, plan.held, plan.skipped_noop) == (0, 0, 0)


async def test_an_insert_keeps_the_source_incident_id_when_the_records_are_given() -> None:
    recs = [goal(source=Source.FLASHSCORE, incident_id="made-up-incident-1")]
    decisions = decide([], recs, source=Source.FLASHSCORE)
    with_records = plan_event_writes(
        decisions, context=CONTEXT, source=Source.FLASHSCORE, now=NOW, records=recs
    )
    without = plan_event_writes(decisions, context=CONTEXT, source=Source.FLASHSCORE, now=NOW)
    (first,) = with_records.writes
    (second,) = without.writes
    assert isinstance(first, EventInsert) and isinstance(second, EventInsert)
    assert first.source_event_id == "made-up-incident-1"
    assert second.source_event_id is None
    assert first.raw_kind is None  # no record holds a raw kind yet (open since A13)


async def test_an_update_lists_exactly_the_changed_fields_and_never_key_source_or_match() -> None:
    flash = Source.FLASHSCORE
    recs = records(flash)
    stored = [stored_event_of(row_of(e)) for e in _stored(recs)]
    changed = [recs[0].model_copy(update={"minute": 7, "assist_player_name": None}), *recs[1:]]
    decisions = decide(stored, changed, source=flash)
    assert [d.action for d in decisions] == [
        EventAction.UPDATE,
        EventAction.NO_CHANGE,
        EventAction.NO_CHANGE,
    ]
    plan = plan_event_writes(decisions, context=CONTEXT, source=flash, now=LATER)
    (write,) = plan.writes
    assert isinstance(write, EventUpdate)
    assert {c.column: c.value for c in write.changes} == {
        EventColumn.MINUTE: 7,
        EventColumn.ASSIST_PLAYER_NAME: None,
    }
    assert (write.match_id, write.source, write.updated_at) == (CONTEXT.match_id, flash, LATER)
    assert write.dedupe_key == decisions[0].dedupe_key
    columns = {column.value for column in EventColumn}
    assert not columns & {"dedupe_key", "source", "match_id", "id", "status", "created_at"}
    assert plan.no_change == 2


async def test_an_update_of_the_kind_lists_the_new_fields_and_clears_the_old_ones() -> None:
    # A hand-made decision with the real shape of a kind change (a card becomes a goal).
    hand_made = hand(
        EventAction.UPDATE,
        "made-up-key",
        (
            EventFieldChange(EventField.TYPE, EventType.GOAL),
            EventFieldChange(EventField.PLAYER_NAME, "Made Up Player"),
            EventFieldChange(EventField.COLOUR, None),
        ),
    )
    plan = plan_event_writes([hand_made], context=CONTEXT, source=SOURCE, now=NOW)
    (write,) = plan.writes
    assert isinstance(write, EventUpdate)
    assert [(c.column, c.value) for c in write.changes] == [
        (EventColumn.TYPE, EventType.GOAL),
        (EventColumn.PLAYER_NAME, "Made Up Player"),
        (EventColumn.COLOUR, None),
    ]


async def test_a_void_and_a_reinstate_become_their_writes_at_the_given_time_in_utc() -> None:
    local = datetime(2026, 12, 8, 20, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    plan = plan_event_writes(
        [hand(EventAction.VOID, "k-1"), hand(EventAction.REINSTATE, "k-2")],
        context=CONTEXT,
        source=SOURCE,
        now=local,
    )
    void, reinstate = plan.writes
    assert isinstance(void, EventVoid) and isinstance(reinstate, EventReinstate)
    expected = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)
    assert (void.match_id, void.dedupe_key, void.source) == (CONTEXT.match_id, "k-1", SOURCE)
    assert void.at == expected and void.at.utcoffset() == timedelta(0)
    assert (reinstate.dedupe_key, reinstate.at) == ("k-2", expected)


def _stored(recs: Sequence[EventRecord]) -> list[StoredEvent]:
    from tests.unit.event_update_helpers import stored_from

    return stored_from(CONTEXT, recs)


# ---- hold and no_change are never written -----------------------------------------------------


async def test_hold_and_no_change_never_become_writes_and_a_hold_is_counted_with_its_codes() -> (
    None
):
    held = hand(
        EventAction.HOLD,
        "k-held",
        flags=(EventFlag(EventFlagCode.EVENT_VANISHED), EventFlag(EventFlagCode.HOLD_PENDING)),
        held_action=EventAction.VOID,
    )
    other = hand(
        EventAction.HOLD,
        "k-held-2",
        flags=(EventFlag(EventFlagCode.EVENT_VANISHED),),
        held_action=EventAction.VOID,
    )
    plan = plan_event_writes(
        [held, other, hand(EventAction.NO_CHANGE, "k-same")],
        context=CONTEXT,
        source=SOURCE,
        now=NOW,
    )
    assert plan.writes == ()
    assert (plan.held, plan.no_change) == (2, 1)
    assert plan.held_flags == (
        (EventFlagCode.EVENT_VANISHED, 2),
        (EventFlagCode.HOLD_PENDING, 1),
    )
    store = InMemoryEventStore()
    report = await save_event_decisions(
        store, [held, other, hand(EventAction.NO_CHANGE, "k-same")],
        context=CONTEXT, source=SOURCE, now=NOW,
    )  # fmt: skip
    assert store.apply_calls == [] and store.read_calls == []
    assert (report.held, report.no_change, report.written) == (2, 1, 0)


async def test_a_real_hold_from_the_rules_writes_nothing() -> None:
    recs = records()
    store = InMemoryEventStore()
    await poll(store, recs)
    before = store.snapshot()
    # The goal vanishes from the list on the first poll: the rules HOLD the void.
    report = await poll(store, recs[1:], at=LATER)
    assert report.held == 1 and report.written == 0
    assert report.held_flags == ((EventFlagCode.EVENT_VANISHED, 1),)
    assert store.snapshot() == before
    assert len(store.apply_calls) == 1  # only the first poll wrote


async def test_an_update_without_a_changed_field_writes_nothing_and_is_counted() -> None:
    empty = hand(EventAction.UPDATE, "k-1", (EventFieldChange(EventField.MINUTE, 5),))
    object.__setattr__(empty, "changes", ())  # a hand-made object: the type itself forbids this
    store = InMemoryEventStore()
    report = await save_event_decisions(store, [empty], context=CONTEXT, source=SOURCE, now=NOW)
    assert store.apply_calls == []
    assert (report.skipped_noop, report.written, report.received) == (1, 0, 1)


# ---- before any write -------------------------------------------------------------------------


@pytest.mark.parametrize("action", [EventAction.INSERT, EventAction.UPDATE])
async def test_a_team_that_is_not_in_the_match_raises_before_any_write(
    action: EventAction,
) -> None:
    good = decide([], records()[:1])[0]
    team = EventFieldChange(EventField.TEAM_ID, "team-stranger")
    if action is EventAction.INSERT:
        bad = hand(
            EventAction.INSERT,
            "k-bad",
            tuple(team if c.field is EventField.TEAM_ID else c for c in good.changes),
        )
    else:
        bad = hand(EventAction.UPDATE, "k-bad", (team,))
    store = InMemoryEventStore()
    with pytest.raises(EventSaveError) as raised:
        await save_event_decisions(
            store, [good, hand(EventAction.VOID, "k-void"), bad],
            context=CONTEXT, source=SOURCE, now=NOW,
        )  # fmt: skip
    assert store.apply_calls == [] and store.rows == {}
    assert "team-stranger" not in str(raised.value)
    assert HOME not in str(raised.value) and AWAY not in str(raised.value)


async def test_a_naive_time_is_refused_before_any_write() -> None:
    store = InMemoryEventStore()
    with pytest.raises(ValueError, match="timezone-aware"):
        await save_event_decisions(
            store, decide([], records()), context=CONTEXT, source=SOURCE,
            now=datetime(2026, 12, 8, 15, 0),
        )  # fmt: skip
    assert store.apply_calls == []


# ---- batches, races, sources ------------------------------------------------------------------


async def test_one_call_is_one_repository_batch_with_every_write_in_it() -> None:
    flash = Source.FLASHSCORE
    recs = records(flash)
    store = InMemoryEventStore()
    await poll(store, recs, source=flash)
    assert len(store.apply_calls) == 1 and len(store.apply_calls[0]) == 3
    late = goal(source=flash, minute=80, player="Made Up Late", incident_id="made-up-i-4")
    changed = [recs[0].model_copy(update={"minute": 7}), *recs[1:], late]
    report = await poll(store, changed, source=flash, at=LATER)
    assert len(store.apply_calls) == 2 and len(store.apply_calls[1]) == 2
    assert (report.inserted, report.updated, report.no_change) == (1, 1, 2)
    assert len(store.read_calls) == 2


async def test_a_write_whose_row_is_gone_is_reported_not_found_and_nothing_is_invented() -> None:
    store = InMemoryEventStore()
    report = await save_event_decisions(
        store, [hand(EventAction.VOID, "k-gone"), hand(EventAction.REINSTATE, "k-gone-2"),
                hand(EventAction.UPDATE, "k-gone-3", (EventFieldChange(EventField.MINUTE, 9),))],
        context=CONTEXT, source=SOURCE, now=NOW,
    )  # fmt: skip
    assert (report.not_found, report.written, report.received) == (3, 0, 3)
    assert store.rows == {}


async def test_the_same_decisions_twice_write_nothing_the_second_time() -> None:
    recs = records()
    store = InMemoryEventStore()
    first = await poll(store, recs)
    before = store.snapshot()
    second = await poll(store, recs, at=LATER)
    assert (first.inserted, first.written) == (3, 3)
    assert (second.no_change, second.written, second.inserted) == (3, 0, 0)
    assert store.snapshot() == before and len(store.apply_calls) == 1


async def test_an_insert_of_an_event_that_is_already_stored_is_unchanged_not_an_error() -> None:
    recs = records()
    store = InMemoryEventStore()
    decisions = decide([], recs)
    await save_event_decisions(store, decisions, context=CONTEXT, source=SOURCE, now=NOW)
    again = await save_event_decisions(store, decisions, context=CONTEXT, source=SOURCE, now=LATER)
    assert (again.unchanged, again.written) == (3, 0)


async def test_two_sources_coexist_and_a_call_never_touches_the_rows_of_the_other() -> None:
    store = InMemoryEventStore()
    flash = [goal(source=Source.FLASHSCORE, minute=6, player="Made Up Scorer", incident_id="i-1")]
    s365 = [goal(source=Source.SCORES365, minute=6, player="Made Up Scorer")]
    await poll(store, flash, source=Source.FLASHSCORE)
    flash_rows = {k: r for k, r in store.rows.items() if r.source is Source.FLASHSCORE}
    flash_stamps = dict(store.updated_at)
    report = await poll(store, s365, source=Source.SCORES365, at=LATER)
    assert report.inserted == 1 and len(store.rows) == 2
    assert {k for k, r in store.rows.items() if r.source is Source.SCORES365}.isdisjoint(flash_rows)
    assert {k: r for k, r in store.rows.items() if r.source is Source.FLASHSCORE} == flash_rows
    assert {k: v for k, v in store.updated_at.items() if k in flash_rows} == {
        k: flash_stamps[k] for k in flash_rows
    }
    # The second source's void (hand-made) cannot find the first source's row: not found.
    (flash_key,) = (k[1] for k in flash_rows)
    voided = await save_event_decisions(
        store, [hand(EventAction.VOID, flash_key)],
        context=CONTEXT, source=Source.SCORES365, now=LATER,
    )  # fmt: skip
    assert voided.not_found == 1 and {r.status for r in store.rows.values()} == {EventStatus.VALID}
    assert all(w.source is Source.SCORES365 for w in store.apply_calls[-1])


async def test_a_failing_batch_raises_the_typed_error_and_leaves_the_store_as_it_was() -> None:
    store = InMemoryEventStore()
    store.fail_with = DatabaseConstraintError("made-up constraint")
    with pytest.raises(DatabaseConstraintError):
        await save_event_decisions(
            store, decide([], records()), context=CONTEXT, source=SOURCE, now=NOW
        )
    assert store.rows == {} and len(store.apply_calls) == 1


# ---- the report -------------------------------------------------------------------------------


async def test_the_report_holds_only_counts_and_flag_codes() -> None:
    recs: list[EventRecord] = [
        goal(source=SOURCE, minute=6, player="Zlatan Madeupovic", assist="Quentin Madeup"),
        card(source=SOURCE, minute=78, player="Bartholomew Madeup"),
    ]
    store = InMemoryEventStore()
    await poll(store, recs)
    report = await poll(store, recs[1:], at=LATER)  # a hold
    text = repr(report) + str(dataclasses.asdict(report))
    for forbidden in (
        "Zlatan", "Quentin", "Bartholomew", HOME, AWAY, "http", SECRET, "password", "postgres",
        "team-home", "team-away", CONTEXT.match_id, *event_dedupe_keys(CONTEXT, recs),
    ):  # fmt: skip
        assert forbidden not in text
    assert all(isinstance(v, int | float | tuple) for v in dataclasses.asdict(report).values())
    assert report.elapsed_seconds >= 0


async def test_the_report_counts_every_decision_exactly_once() -> None:
    with pytest.raises(ValueError, match="exactly once"):
        EventSaveReport(
            received=2, inserted=1, updated=0, voided=0, reinstated=0, unchanged=0,
            not_found=0, no_change=0, held=0, held_flags=(), skipped_noop=0, elapsed_seconds=0.0,
        )  # fmt: skip


async def test_the_elapsed_time_comes_from_the_timer() -> None:
    ticks = iter([10.0, 12.5])
    report = await save_event_decisions(
        InMemoryEventStore(), [], context=CONTEXT, source=SOURCE, now=NOW, timer=lambda: next(ticks)
    )
    assert (report.received, report.elapsed_seconds) == (0, 2.5)


# ---- the read side ----------------------------------------------------------------------------


async def test_the_read_returns_the_stored_events_of_one_match_and_one_source() -> None:
    recs = records()
    stored = _stored(recs)
    store = InMemoryEventStore()
    for event in stored:
        store.put(row_of(event, incident="made-up-incident"))
    store.put(row_of(dataclasses.replace(stored[0], dedupe_key="k-other-match"), match_id="m-2"))
    other = dataclasses.replace(stored[0], source=Source.FLASHSCORE, dedupe_key="k-other-source")
    store.put(row_of(other))
    voided = dataclasses.replace(stored[1], status=EventStatus.VOIDED)
    store.put(row_of(voided))
    got = await read_stored_events(store, SOURCE, CONTEXT)
    assert store.read_calls == [(SOURCE, (CONTEXT.match_id,))]
    assert {e.dedupe_key for e in got} == {e.dedupe_key for e in stored}
    assert {e.dedupe_key: e for e in got} == {
        **{e.dedupe_key: e for e in stored},
        voided.dedupe_key: voided,
    }
    assert all(isinstance(e, StoredEvent) and e.source is SOURCE for e in got)


async def test_the_read_of_a_match_without_events_is_empty() -> None:
    store = InMemoryEventStore()
    assert await read_stored_events(store, SOURCE, CONTEXT) == ()
    assert len(store.read_calls) == 1


# ---- the database store and the module rules --------------------------------------------------


async def test_the_database_store_passes_both_calls_to_the_repository(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[str, object]] = []

    async def fake_read(conn: object, source: Source, match_ids: Sequence[str]) -> dict[str, tuple]:  # type: ignore[type-arg]
        seen.append(("read", (conn, source, tuple(match_ids))))
        return {}

    async def fake_apply(conn: object, writes: Sequence[object]) -> str:
        seen.append(("apply", (conn, tuple(writes))))
        return "counts"

    monkeypatch.setattr(event_store, "get_stored_events", fake_read)
    monkeypatch.setattr(event_store, "apply_event_writes", fake_apply)
    marker: object = object()
    store = DatabaseEventStore(marker)  # type: ignore[arg-type]
    assert await store.read_events(SOURCE, ["m-1"]) == {}
    assert await store.apply_writes([]) == "counts"  # type: ignore[comparison-overlap]
    assert seen == [("read", (marker, SOURCE, ("m-1",))), ("apply", (marker, ()))]


def test_the_save_step_has_no_way_to_remove_a_row() -> None:
    for module in (save_events, event_store):
        text = Path(module.__file__ or "").read_text(encoding="utf-8").lower()
        code = re.sub(r'""".*?"""', "", text, flags=re.S)
        for word in ("delete", "truncate", "drop table", "remove("):
            assert word not in code, f"{word!r} in {module.__name__}"


def test_the_save_step_makes_no_query_of_its_own() -> None:
    text = Path(save_events.__file__ or "").read_text(encoding="utf-8")
    code = re.sub(r'""".*?"""', "", text, flags=re.S)
    assert "psycopg" not in code and ".execute(" not in code and "cursor" not in code
    assert not re.search(r"\b(SELECT|INSERT INTO|UPDATE public)\b", code)
