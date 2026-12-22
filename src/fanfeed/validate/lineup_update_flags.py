"""Flags of the lineup update rules (A14a): ONE table for codes, severity and message.

Same conventions as `event_update_flags` (A14): the codes, their severity and their fixed message
live in `LINEUP_FLAG_RULES` and nowhere else. A message never holds body text, a player name, an
id or a value.

- `ERROR` with `creates_hold`: the change is HELD, never written, until confirmed by more polls.
- `WARNING`: information only. It never creates a hold and never blocks a write.

THE CODES (all PROPOSALS).
Hold codes:
- `lineup_player_missing`: a stored player is missing from the new official lineup.
- `lineup_mass_removal`: more than three players of one team (or a team with fewer than eleven
  starters) would be removed at once: the whole removal is ONE hold, confirmed more slowly.
- `lineup_shrank_after_kickoff`: a removal is pending but the match is not waiting for kickoff
  any more (live, half time, finished, postponed, cancelled or kickoff passed): it is never
  applied.
Information codes:
- `lineup_not_official`: the answer is predicted, absent or holds no records: nothing changes.
- `lineup_incomplete`: a team has fewer than eleven starters in the official list.
- `lineup_corrected`: fields of a stored entry were updated.
- `lineup_shirt_number_deferred`: a shirt number is held by another entry of the team, so it is
  not written yet (a later poll writes it once the number is free).
- `lineup_shirt_number_unusable`: a shirt number is repeated inside the team's list or outside
  0 to 99, so the entry is stored without one.
- `lineup_duplicate_entry`: two records of one team have the same lineup key, the first is kept.
- `hold_pending`, `hold_restarted`, `hold_cleared`, `hold_expired`: information about a hold.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from fanfeed.validate.fixture_flags import FlagSeverity


class LineupFlagCode(StrEnum):
    """Every flag a lineup decision or a lineup poll can carry."""

    LINEUP_NOT_OFFICIAL = "lineup_not_official"
    LINEUP_INCOMPLETE = "lineup_incomplete"
    LINEUP_PLAYER_MISSING = "lineup_player_missing"
    LINEUP_MASS_REMOVAL = "lineup_mass_removal"
    LINEUP_SHRANK_AFTER_KICKOFF = "lineup_shrank_after_kickoff"
    LINEUP_CORRECTED = "lineup_corrected"
    LINEUP_SHIRT_NUMBER_DEFERRED = "lineup_shirt_number_deferred"
    LINEUP_SHIRT_NUMBER_UNUSABLE = "lineup_shirt_number_unusable"
    LINEUP_DUPLICATE_ENTRY = "lineup_duplicate_entry"
    HOLD_PENDING = "hold_pending"
    HOLD_RESTARTED = "hold_restarted"
    HOLD_CLEARED = "hold_cleared"
    HOLD_EXPIRED = "hold_expired"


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
        LineupFlagCode.LINEUP_NOT_OFFICIAL: _info("the lineup is not official, nothing is stored"),
        LineupFlagCode.LINEUP_INCOMPLETE: _info("a team has fewer than eleven starters"),
        LineupFlagCode.LINEUP_PLAYER_MISSING: _hold(
            "a stored player is missing from the official lineup"
        ),
        LineupFlagCode.LINEUP_MASS_REMOVAL: _hold(
            "many players would be removed at once or a team would have too few starters"
        ),
        LineupFlagCode.LINEUP_SHRANK_AFTER_KICKOFF: _hold(
            "the lineup shrank but the match is not waiting for kickoff, so nothing is removed"
        ),
        LineupFlagCode.LINEUP_CORRECTED: _info("fields of a stored lineup entry were updated"),
        LineupFlagCode.LINEUP_SHIRT_NUMBER_DEFERRED: _info(
            "a shirt number is held by another player and is not written yet"
        ),
        LineupFlagCode.LINEUP_SHIRT_NUMBER_UNUSABLE: _info(
            "a shirt number is repeated or out of range, so the entry has none"
        ),
        LineupFlagCode.LINEUP_DUPLICATE_ENTRY: _info(
            "two entries of a team have the same key, the first is kept"
        ),
        LineupFlagCode.HOLD_PENDING: _info("a removal of this player is already held"),
        LineupFlagCode.HOLD_RESTARTED: _info("an earlier hold of this player was replaced"),
        LineupFlagCode.HOLD_CLEARED: _info(
            "the held removal is dropped, the source is back to normal"
        ),
        LineupFlagCode.HOLD_EXPIRED: _info(
            "a held removal was not confirmed in time and is dropped"
        ),
    }
)


@dataclass(frozen=True, slots=True)
class LineupFlag:
    """One flag on one decision or on a whole poll."""

    code: LineupFlagCode

    @property
    def severity(self) -> FlagSeverity:
        return LINEUP_FLAG_RULES[self.code].severity

    @property
    def message(self) -> str:
        return LINEUP_FLAG_RULES[self.code].message

    @property
    def creates_hold(self) -> bool:
        """True when this flag makes a change suspicious (so it is held, never written)."""
        return LINEUP_FLAG_RULES[self.code].creates_hold
