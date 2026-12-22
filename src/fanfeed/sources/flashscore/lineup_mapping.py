"""Flashscore lineup mapping tables (A13d): starter or bench, and the position words.

ONE place for the mapping, as typed immutable rows. Evidence is in docs/BUILD_LOG.md, "A13d".
Observed in samples (the official samples O, F and L and the predicted sample P, see A13a):

GROUPS. Starter or bench is the `groupType` of the group that lists the player:

| groupType | our role | samples |
|---|---|---|
| STARTERS | starter | O, F, L: 11 per team |
| SUBSTITUTES | bench | O, L: 9 per team; F: 12 per team |
| PREDICTED_STARTERS | none: a predicted lineup is never a record | P: 11 per team |

Players who came on stay in SUBSTITUTES and substituted starters stay in STARTERS (F), so the
roles are the lineup AS AT KICKOFF.

POSITIONS. The players have NO position field. The only position word the data gives is the
`title` of a `playerRoles` item:

| suffix | title | what it is |
|---|---|---|
| (G) | Goalkeeper | a position: kept as the record's `position`, exactly "Goalkeeper" |
| (C) | Captain | a marker, not a position: never a position |

Any other role title is not observed in samples. It is NOT rejected: its raw text is used as the
position (the first one) and the parser adds a warning. The formation row of a starter (the
only other hint of a position) is a number, not a word, and the A06b record has no field for it,
so it is not carried.
"""

from dataclasses import dataclass
from typing import Final

from fanfeed.domain.enums import LineupRole

STARTERS_GROUP: Final = "STARTERS"
SUBSTITUTES_GROUP: Final = "SUBSTITUTES"
PREDICTED_STARTERS_GROUP: Final = "PREDICTED_STARTERS"
# Observed in samples: the one position word (`title` of the goalkeeper role).
GOALKEEPER_TITLE: Final = "Goalkeeper"


@dataclass(frozen=True, slots=True)
class GroupRow:
    """One row: the raw `groupType` and the role (None: not a lineup record)."""

    group_type: str
    role: LineupRole | None


@dataclass(frozen=True, slots=True)
class RoleRow:
    """One row: the raw `suffix` and `title` of a player role, and whether it is a position."""

    suffix: str
    title: str
    is_position: bool


GROUP_ROWS: Final[tuple[GroupRow, ...]] = (
    GroupRow(STARTERS_GROUP, LineupRole.STARTER),
    GroupRow(SUBSTITUTES_GROUP, LineupRole.BENCH),
    GroupRow(PREDICTED_STARTERS_GROUP, None),
)

ROLE_ROWS: Final[tuple[RoleRow, ...]] = (
    RoleRow("(G)", GOALKEEPER_TITLE, True),
    RoleRow("(C)", "Captain", False),
)

_GROUPS: Final = {row.group_type: row for row in GROUP_ROWS}
_ROLES: Final = {(row.suffix, row.title): row for row in ROLE_ROWS}


def lookup_group(group_type: str) -> GroupRow | None:
    """The row for a raw `groupType`, or None for a value no sample shows. Pure."""
    return _GROUPS.get(group_type)


def lookup_role(suffix: str | None, title: str | None) -> RoleRow | None:
    """The row for a raw role (suffix and title together), or None if no sample shows it."""
    if suffix is None or title is None:
        return None
    return _ROLES.get((suffix, title))
