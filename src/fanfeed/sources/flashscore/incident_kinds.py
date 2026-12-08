"""Flashscore incident kind mapping (A13b step 1): the raw incident kind -> our event kind.

ONE table of typed, immutable rows (`INCIDENT_KIND_TABLE`) and one pure lookup
(`lookup_incident_kind`). No I/O, no clock, no logging. The input is the wrapper `__typename`
of a raw incident entry exactly as the A13 reader returns it (`RawIncidentEntry.typename`).
Nothing is trimmed, lower-cased or converted: a kind is mapped only if it is exactly the text of
a row. Evidence per row: docs/BUILD_LOG.md, "A13b step 1: mapping table, minute parsing, team
side". Every row below was SEEN in the samples (`lineups_finished_20261207-105333.json`, 41
incidents, and `match_detail_live_20261129-164504.json`, 1 incident).

WHAT IS MAPPED
- `EventIncidentGoal` -> a goal. 11 in the finished sample (10 with `reasons: []`, 1 with
  `reasons: ["Penalty"]`). The penalty is NOT a separate kind: it is a goal with a reason, so
  `map_goal_reasons` below tells the two apart. The A06b goal record has no penalty field, so a
  penalty goal is an ordinary goal in the record.
- `EventIncidentAssistance` -> the ASSIST of a goal, never an event of its own (10 in the
  finished sample, always linked to its goal). The record of the goal carries the name.
- `EventIncidentYellowCard` -> a card, colour yellow (2 in the finished sample, 1 in the live one).
- `EventIncidentSubstitutionIn` -> the player coming ON of a substitution (9).
- `EventIncidentSubstitutionOut` -> the player going OFF of a substitution (9).
  One substitution is TWO raw entries; putting them together is the next step (A13b step 2).

WHAT IS NOT MAPPED (never seen in a sample, so never guessed). Own goals, red cards, second yellow
cards, missed penalties and goals cancelled by VAR have no sample: their incident names in this
layout are UNVERIFIED (the momentum legend sample uses the words `own_goal`, `red_card` and
`yellow_red_card`, but that is another request with its own vocabulary and no occurrences). The
lookup gives the "unrecognised" result for them (it keeps the raw text), so the parser can skip
and count them in step 2. The A02 `CardColour` has only yellow and red, so a second yellow cannot
be expressed as a colour; the raw text stays available in the lookup result instead. No row uses
`EventStatus.VOIDED`: no sample shows a cancelled incident.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from fanfeed.domain.enums import CardColour, EventType


class IncidentRole(StrEnum):
    """What a raw incident is in the event it belongs to."""

    GOAL = "goal"
    GOAL_ASSIST = "goal_assist"
    CARD = "card"
    SUBSTITUTION_ON = "substitution_on"
    SUBSTITUTION_OFF = "substitution_off"


# The event type each role belongs to.
ROLE_EVENT_TYPE: Final[Mapping[IncidentRole, EventType]] = MappingProxyType(
    {
        IncidentRole.GOAL: EventType.GOAL,
        IncidentRole.GOAL_ASSIST: EventType.GOAL,
        IncidentRole.CARD: EventType.CARD,
        IncidentRole.SUBSTITUTION_ON: EventType.SUBSTITUTION,
        IncidentRole.SUBSTITUTION_OFF: EventType.SUBSTITUTION,
    }
)


@dataclass(frozen=True, slots=True)
class IncidentKindRow:
    """One row of the table: a raw kind (text exactly as the sample writes it) and what it is.

    `card_colour` is set for a card row and only for a card row.
    """

    raw_kind: str
    event_type: EventType
    role: IncidentRole
    card_colour: CardColour | None = None

    def __post_init__(self) -> None:
        if not self.raw_kind or self.raw_kind != self.raw_kind.strip():
            raise ValueError("raw_kind must be non-empty text without surrounding spaces")
        if ROLE_EVENT_TYPE[self.role] is not self.event_type:
            raise ValueError("the role does not belong to the event type")
        if (self.role is IncidentRole.CARD) != (self.card_colour is not None):
            raise ValueError("a card row needs a colour and no other row may have one")


# Observed in samples: the five wrapper `__typename` values of the incidents (see the module text).
INCIDENT_KIND_TABLE: Final[tuple[IncidentKindRow, ...]] = (
    IncidentKindRow("EventIncidentGoal", EventType.GOAL, IncidentRole.GOAL),
    IncidentKindRow("EventIncidentAssistance", EventType.GOAL, IncidentRole.GOAL_ASSIST),
    IncidentKindRow(
        "EventIncidentYellowCard", EventType.CARD, IncidentRole.CARD, CardColour.YELLOW
    ),
    IncidentKindRow(
        "EventIncidentSubstitutionIn", EventType.SUBSTITUTION, IncidentRole.SUBSTITUTION_ON
    ),
    IncidentKindRow(
        "EventIncidentSubstitutionOut", EventType.SUBSTITUTION, IncidentRole.SUBSTITUTION_OFF
    ),
)

# Kinds that occur in the samples but are deliberately NOT mapped. Empty: all five kinds that the
# samples hold are mapped. A kind that is neither here nor in the table fails a test.
SEEN_BUT_UNMAPPED_INCIDENT_KINDS: Final[frozenset[str]] = frozenset()


def _index_by_raw_kind(rows: tuple[IncidentKindRow, ...]) -> Mapping[str, IncidentKindRow]:
    index = {row.raw_kind: row for row in rows}
    if len(index) != len(rows):
        raise ValueError("the incident kind table has a raw kind twice")
    return MappingProxyType(index)


_ROW_BY_RAW_KIND: Final = _index_by_raw_kind(INCIDENT_KIND_TABLE)


@dataclass(frozen=True, slots=True)
class IncidentKindLookup:
    """The result of looking up one raw kind.

    `raw_kind` is the text exactly as given. `row` is the mapped row, or None when the kind is
    not in the table (unrecognised: never guessed).
    """

    raw_kind: str
    row: IncidentKindRow | None

    @property
    def is_recognised(self) -> bool:
        return self.row is not None


def lookup_incident_kind(raw_kind: str) -> IncidentKindLookup:
    """Look up a raw incident kind. Pure. Never raises, never guesses.

    The match is exact: no trimming and no change of case.
    """
    return IncidentKindLookup(raw_kind=raw_kind, row=_ROW_BY_RAW_KIND.get(raw_kind))


class GoalVariant(StrEnum):
    """How a goal came about, as far as the samples show it."""

    REGULAR = "regular"
    PENALTY = "penalty"


@dataclass(frozen=True, slots=True)
class GoalReasonRow:
    """The `reasons` list of a goal incident (exactly as in the sample) and its meaning."""

    raw_reasons: tuple[str, ...]
    variant: GoalVariant


# Observed in samples: 10 goals with `reasons: []` and 1 goal with `reasons: ["Penalty"]`.
GOAL_REASON_TABLE: Final[tuple[GoalReasonRow, ...]] = (
    GoalReasonRow((), GoalVariant.REGULAR),
    GoalReasonRow(("Penalty",), GoalVariant.PENALTY),
)


def map_goal_reasons(reasons: tuple[str, ...] | None) -> GoalVariant | None:
    """The variant of a goal from its `reasons`, or None when the reasons are not in the table.

    Pure. Never raises, never guesses: any other reasons (for example a text that would mark an
    own goal; none is in the samples), or no reasons list at all (None), give None, so the goal
    is not counted for a team by mistake. The parser skips and counts it in step 2.
    """
    if reasons is None:
        return None
    for row in GOAL_REASON_TABLE:
        if row.raw_reasons == reasons:
            return row.variant
    return None
