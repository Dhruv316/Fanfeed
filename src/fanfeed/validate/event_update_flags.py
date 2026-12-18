"""Flags of the event correction rules (A14 step 1): ONE table for codes, severity and message.

Same conventions as `live_update_flags` (A11): the codes, their severity and their fixed message
live in `EVENT_FLAG_RULES` and nowhere else. A message never holds body text, a player name, an
id or a value. Step 1 only defines the table; the rules that raise the codes are step 2.

- `ERROR` with `creates_hold`: the change is HELD, never written, until confirmed by more polls.
- `WARNING`: information only. It never creates a hold and never blocks a write.

THE CODES (all PROPOSALS, step 2 may add to them).
- `event_vanished` (hold): a stored valid event is missing from the source list.
- `event_reappeared` (hold): a voided event is in the source list again.
- `too_many_vanished` (hold): more events vanished in one round than the configured maximum.
- `too_many_events` (hold): the list holds more events than the configured maximum per match.
- `empty_event_list` (hold): the list is empty while the match has stored events.
- `hold_pending`, `hold_cleared`, `hold_expired`: information about a hold, as in A11.
- `event_corrected`: fields of a stored event were updated.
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
    EVENT_REAPPEARED = "event_reappeared"
    TOO_MANY_VANISHED = "too_many_vanished"
    TOO_MANY_EVENTS = "too_many_events"
    EMPTY_EVENT_LIST = "empty_event_list"
    HOLD_PENDING = "hold_pending"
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
        EventFlagCode.EVENT_REAPPEARED: _hold("a voided event is in the source list again"),
        EventFlagCode.TOO_MANY_VANISHED: _hold("more events vanished at once than the maximum"),
        EventFlagCode.TOO_MANY_EVENTS: _hold("the list holds more events than the maximum"),
        EventFlagCode.EMPTY_EVENT_LIST: _hold("the event list is empty but events are stored"),
        EventFlagCode.HOLD_PENDING: _info("a change of this event is already held"),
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
