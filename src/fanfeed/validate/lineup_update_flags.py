"""Flags of the lineup update rules (A14a step 2): ONE table for codes, severity, message.

Same conventions as `event_update_flags`: the codes, their severity and their fixed message live
in `LINEUP_FLAG_RULES` and nowhere else. A message never holds body text, a player name, an id or
a value.

- `ERROR` with `creates_hold`: a removal that is HELD, never written until confirmed.
- `WARNING`: information only. It never creates a hold.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from fanfeed.validate.fixture_flags import FlagSeverity


class LineupFlagCode(StrEnum):
    """Every flag of the lineup rules."""

    PLAYER_MISSING = "lineup_player_missing"
    MASS_REMOVAL = "lineup_mass_removal"
    SHRANK_AFTER_KICKOFF = "lineup_shrank_after_kickoff"
    NOT_OFFICIAL = "lineup_not_official"
    INCOMPLETE = "lineup_incomplete"
    HOLD_CLEARED = "hold_cleared"
    HOLD_EXPIRED = "hold_expired"
    DUPLICATE_KEY = "lineup_duplicate_key"
    DUPLICATE_NUMBER = "lineup_duplicate_number"
    NUMBER_BLOCKED = "lineup_number_blocked"
    UNKNOWN_TEAM = "lineup_unknown_team"
    FOREIGN_ENTRY = "lineup_foreign_entry"


@dataclass(frozen=True, slots=True)
class LineupFlagRule:
    """Severity, fixed message, and whether the code makes a change suspicious (a hold)."""

    severity: FlagSeverity
    creates_hold: bool
    message: str


def _hold(message: str) -> LineupFlagRule:
    return LineupFlagRule(FlagSeverity.ERROR, True, message)


def _info(message: str) -> LineupFlagRule:
    return LineupFlagRule(FlagSeverity.WARNING, False, message)


LINEUP_FLAG_RULES: Final[Mapping[LineupFlagCode, LineupFlagRule]] = MappingProxyType(
    {
        LineupFlagCode.PLAYER_MISSING: _hold("a stored player is missing from the lineup"),
        LineupFlagCode.MASS_REMOVAL: _hold("the lineup of a team shrank too much at once"),
        LineupFlagCode.SHRANK_AFTER_KICKOFF: _hold("a player is missing after the kickoff"),
        LineupFlagCode.NOT_OFFICIAL: _info("the answer holds no official lineup"),
        LineupFlagCode.INCOMPLETE: _info("a team has too few starters"),
        LineupFlagCode.HOLD_CLEARED: _info("the held player is back"),
        LineupFlagCode.HOLD_EXPIRED: _info("a held removal was not confirmed in time"),
        LineupFlagCode.DUPLICATE_KEY: _info("a player is listed twice, the first is used"),
        LineupFlagCode.DUPLICATE_NUMBER: _info("a shared shirt number is left empty"),
        LineupFlagCode.NUMBER_BLOCKED: _info(
            "a shirt number of a held player is left empty for now"
        ),
        LineupFlagCode.UNKNOWN_TEAM: _info("the answer names a team that is not in the match"),
        LineupFlagCode.FOREIGN_ENTRY: _info("a stored entry of another source or team is ignored"),
    }
)


@dataclass(frozen=True, slots=True)
class LineupFlag:
    """One flag."""

    code: LineupFlagCode

    @property
    def severity(self) -> FlagSeverity:
        return LINEUP_FLAG_RULES[self.code].severity

    @property
    def message(self) -> str:
        return LINEUP_FLAG_RULES[self.code].message

    @property
    def creates_hold(self) -> bool:
        return LINEUP_FLAG_RULES[self.code].creates_hold
