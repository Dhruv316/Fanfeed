"""Flags of the event correction rules (A14 steps 1 and 2): ONE table for codes, severity, message.

Same conventions as `live_update_flags` (A11): the codes, their severity and their fixed message
live in `EVENT_FLAG_RULES` and nowhere else. A message never holds body text, a player name, an
id or a value. Step 1 defined the table; `decide_event_updates` (step 2) raises the codes.

- `ERROR` with `creates_hold`: the change is HELD, never written, until confirmed by more polls.
- `WARNING`: information only. It never creates a hold and never blocks a write.

THE CODES (all PROPOSALS; step 2 renamed two and added the rest).
Hold codes:
- `event_vanished`: a stored valid event is missing from the complete source list.
- `event_reinstated_pending`: a voided event is in the source list again.
- `mass_vanish`: more events vanished in one round than the configured maximum.
- `empty_event_list`: the list is empty while the match has stored valid events of the source.
- `kind_changed`: the kind of a stored event changed under the same key (goal to card).
Information codes:
- `too_many_events`: the list holds more events than the configured maximum (never blocks).
- `minute_impossible`: a minute above the parsers' plausible bound (never blocks).
- `empty_list_tolerated`: an empty list within the configured tolerance, nothing held.
- `hold_pending`, `hold_restarted`, `hold_cleared`, `hold_expired`: information about a hold.
- `event_corrected`: fields of a stored event were updated.

The own-goal / penalty marker check of the step 2 prompt is NOT built: no event record or stored
event has such a field (see docs/BUILD_LOG.md, "A14 step 2").
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from fanfeed.validate.fixture_flags import FlagSeverity


class EventFlagCode(StrEnum):
    """Every flag an event decision can carry."""

    EVENT_VANISHED = "event_vanished"
    EVENT_REINSTATED_PENDING = "event_reinstated_pending"
    MASS_VANISH = "mass_vanish"
    EMPTY_EVENT_LIST = "empty_event_list"
    KIND_CHANGED = "kind_changed"
    TOO_MANY_EVENTS = "too_many_events"
    MINUTE_IMPOSSIBLE = "minute_impossible"
    EMPTY_LIST_TOLERATED = "empty_list_tolerated"
    HOLD_PENDING = "hold_pending"
    HOLD_RESTARTED = "hold_restarted"
    HOLD_CLEARED = "hold_cleared"
    HOLD_EXPIRED = "hold_expired"
    EVENT_CORRECTED = "event_corrected"


@dataclass(frozen=True, slots=True)
class EventFlagRule:
    """Severity, fixed message, and whether the code makes a change suspicious (a hold)."""

    severity: FlagSeverity
    creates_hold: bool
    message: str


def _hold(message: str) -> EventFlagRule:
    return EventFlagRule(FlagSeverity.ERROR, True, message)


def _info(message: str) -> EventFlagRule:
    return EventFlagRule(FlagSeverity.WARNING, False, message)


EVENT_FLAG_RULES: Final[Mapping[EventFlagCode, EventFlagRule]] = MappingProxyType(
    {
        EventFlagCode.EVENT_VANISHED: _hold("a stored event is missing from the source list"),
        EventFlagCode.EVENT_REINSTATED_PENDING: _hold("a voided event is in the source list again"),
        EventFlagCode.MASS_VANISH: _hold("more events vanished at once than the maximum"),
        EventFlagCode.EMPTY_EVENT_LIST: _hold("the event list is empty but events are stored"),
        EventFlagCode.KIND_CHANGED: _hold("the kind of a stored event changed"),
        EventFlagCode.TOO_MANY_EVENTS: _info("the list holds more events than the maximum"),
        EventFlagCode.MINUTE_IMPOSSIBLE: _info(
            "the minute of an event is above the plausible bound"
        ),
        EventFlagCode.EMPTY_LIST_TOLERATED: _info("an empty event list within the tolerance"),
        EventFlagCode.HOLD_PENDING: _info("a change of this event is already held"),
        EventFlagCode.HOLD_RESTARTED: _info("an earlier hold of this event was replaced"),
        EventFlagCode.HOLD_CLEARED: _info(
            "the held change is dropped, the source is back to normal"
        ),
        EventFlagCode.HOLD_EXPIRED: _info("a held change was not confirmed in time and is dropped"),
        EventFlagCode.EVENT_CORRECTED: _info("fields of a stored event were updated"),
    }
)


@dataclass(frozen=True, slots=True)
class EventFlag:
    """One flag on one decision."""

    code: EventFlagCode

    @property
    def severity(self) -> FlagSeverity:
        return EVENT_FLAG_RULES[self.code].severity

    @property
    def message(self) -> str:
        return EVENT_FLAG_RULES[self.code].message

    @property
    def creates_hold(self) -> bool:
        """True when this flag makes a change suspicious (so it is held, never written)."""
        return EVENT_FLAG_RULES[self.code].creates_hold
