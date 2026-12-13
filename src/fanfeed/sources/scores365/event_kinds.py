"""365Scores event kind mapping (A17b step 1): raw eventType ids -> our event kind.

One table of immutable rows and one pure lookup. The key is the exact pair
(`eventType.id`, `eventType.subTypeId`). Only pairs seen in the samples are listed.
Evidence: docs/BUILD_LOG.md, "A17b step 1".
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from fanfeed.domain.enums import CardColour, EventType


class GoalVariant(StrEnum):
    REGULAR = "regular"
    PENALTY = "penalty"


@dataclass(frozen=True, slots=True)
class EventKindRow:
    type_id: int
    sub_type_id: int
    event_type: EventType
    goal_variant: GoalVariant | None = None
    card_colour: CardColour | None = None


EVENT_KIND_TABLE: Final[tuple[EventKindRow, ...]] = (
    # "Goal" / "Field Goal"
    EventKindRow(1, 1, EventType.GOAL, goal_variant=GoalVariant.REGULAR),
    # "Goal" / "Penalty" (a scored penalty)
    EventKindRow(1, 3, EventType.GOAL, goal_variant=GoalVariant.PENALTY),
    # "Yellow Card"
    EventKindRow(2, -1, EventType.CARD, card_colour=CardColour.YELLOW),
    # "Substitution": playerId comes on, extraPlayers[0] goes off
    EventKindRow(1000, -1, EventType.SUBSTITUTION),
)

# Seen in a sample, deliberately not mapped. (11, 25) is "Goal Disallowed" / "Var": it has no
# player, so no goal record can be built from it.
SEEN_BUT_UNMAPPED_EVENT_KINDS: Final[frozenset[tuple[int, int]]] = frozenset({(11, 25)})


def _index(rows: tuple[EventKindRow, ...]) -> Mapping[tuple[int, int], EventKindRow]:
    index = {(row.type_id, row.sub_type_id): row for row in rows}
    if len(index) != len(rows):
        raise ValueError("the event kind table has a pair twice")
    return MappingProxyType(index)


_INDEX: Final = _index(EVENT_KIND_TABLE)


@dataclass(frozen=True, slots=True)
class EventKindLookup:
    """The raw ids and names as given, and the row (None means unrecognised)."""

    type_id: int
    sub_type_id: int | None
    type_name: str | None
    sub_type_name: str | None
    row: EventKindRow | None

    @property
    def is_recognised(self) -> bool:
        return self.row is not None


def lookup_event_kind(
    type_id: int,
    sub_type_id: int | None,
    type_name: str | None = None,
    sub_type_name: str | None = None,
) -> EventKindLookup:
    """Look up a raw event kind. Pure. Never raises, never guesses."""
    row = None if sub_type_id is None else _INDEX.get((type_id, sub_type_id))
    return EventKindLookup(type_id, sub_type_id, type_name, sub_type_name, row)
