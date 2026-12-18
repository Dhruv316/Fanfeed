"""Builders and a small polling simulator for the event decision tests (A14 step 2).

Everything here is MADE UP and proves nothing about a real site. The simulator plays the part of
the caller: it keeps the stored events and the hold state, calls `decide_event_updates` once per
poll and applies the decisions to the store the way the A14c repository will (an insert stores,
an update writes the changed fields, a void marks voided, a reinstate marks valid again; nothing
is ever deleted).
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

from fanfeed.config.event_update import EventUpdateSettings
from fanfeed.domain.enums import EventStatus, Source
from fanfeed.sources.records import EventRecord
from fanfeed.validate.event_identity import event_dedupe_keys
from fanfeed.validate.event_update import decide_event_updates
from fanfeed.validate.event_update_fields import record_view
from fanfeed.validate.event_update_types import (
    EventAction,
    EventDecision,
    EventHoldState,
    EventUpdateResult,
    MatchContext,
    StoredEvent,
)
from tests.unit.event_identity_helpers import AWAY, CONTEXT, HOME, card, goal, substitution

__all__ = ["AWAY", "CONTEXT", "HOME", "NOW", "Sim", "card", "goal", "stored_from", "substitution"]

NOW = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)


def stored_from(
    context: MatchContext,
    records: Sequence[EventRecord],
    *,
    status: EventStatus = EventStatus.VALID,
) -> list[StoredEvent]:
    """The stored events that inserting `records` gives (built here, not by the function)."""
    keys = event_dedupe_keys(context, records)
    stored: list[StoredEvent] = []
    for record, key in zip(records, keys, strict=True):
        view = record_view(context, record)
        fields = {field.value: value for field, value in view.items()}
        stored.append(StoredEvent(dedupe_key=key, status=status, source=record.source, **fields))  # type: ignore[arg-type]
    return stored


def apply_decisions(
    store: list[StoredEvent], decisions: Sequence[EventDecision], records: Sequence[EventRecord]
) -> list[StoredEvent]:
    """The store after the decisions were written. A new list; events are never deleted."""
    by_key = {event.dedupe_key: event for event in store}
    order = [event.dedupe_key for event in store]
    for decision in decisions:
        key = decision.dedupe_key
        if decision.action is EventAction.INSERT:
            fields = {change.field.value: change.value for change in decision.changes}
            source = next(r.source for r in records)
            assert key not in by_key, "an insert of a key that is already stored (duplicate)"
            by_key[key] = StoredEvent(
                dedupe_key=key,
                status=EventStatus.VALID,
                source=source,
                **fields,  # type: ignore[arg-type]
            )
            order.append(key)
        elif decision.action is EventAction.UPDATE:
            fields = {change.field.value: change.value for change in decision.changes}
            by_key[key] = replace(by_key[key], **fields)  # type: ignore[arg-type]
        elif decision.action is EventAction.VOID:
            by_key[key] = replace(by_key[key], status=EventStatus.VOIDED)
        elif decision.action is EventAction.REINSTATE:
            by_key[key] = replace(by_key[key], status=EventStatus.VALID)
    return [by_key[key] for key in order]


@dataclass
class Sim:
    """Plays the caller across polls of ONE source. `poll` advances the clock first."""

    context: MatchContext = CONTEXT
    source: Source = Source.SCORES365
    settings: EventUpdateSettings = field(default_factory=EventUpdateSettings)
    store: list[StoredEvent] = field(default_factory=list)
    hold_state: EventHoldState = field(default_factory=EventHoldState)
    now: datetime = NOW
    step: timedelta = timedelta(seconds=60)
    history: list[EventUpdateResult] = field(default_factory=list)

    def poll(
        self,
        records: Sequence[EventRecord],
        *,
        complete: bool = True,
        wait: timedelta | None = None,
    ) -> EventUpdateResult:
        self.now = self.now + (self.step if wait is None else wait)
        result = decide_event_updates(
            self.context,
            self.store,
            records,
            source=self.source,
            complete=complete,
            hold_state=self.hold_state,
            now=self.now,
            settings=self.settings,
        )
        self.store = apply_decisions(self.store, result.decisions, records)
        self.hold_state = result.hold_state
        self.history.append(result)
        return result

    def restart(self) -> None:
        """A service restart: the hold state in memory is lost, the stored events stay."""
        self.hold_state = EventHoldState()

    def status_of(self, key: str) -> EventStatus:
        return next(event for event in self.store if event.dedupe_key == key).status

    def key_of(self, record: EventRecord) -> str:
        return event_dedupe_keys(self.context, [record])[0]


def actions(result: EventUpdateResult) -> list[EventAction]:
    return [decision.action for decision in result.decisions]
