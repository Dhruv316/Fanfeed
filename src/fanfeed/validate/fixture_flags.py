"""Validation flags for normalized fixtures (A08a part 1): ONE place for codes, severity, text.

A flag is a short, fixed statement about one fixture. The codes, their severity and their message
live in `FLAG_RULES` and nowhere else. A message never holds body text: it is a fixed sentence per
code, with no team name, no id and no value from a page. What a flag is ABOUT is its own field
(`source_match_id`); the raw names stay on the held item, not in the text.

SEVERITY.
- `ERROR`: the fixture is HELD. It is not saved and is listed with its flags.
- `WARNING`: the fixture is kept and saved, and the flag is a note for the person or for A08b.

THE CODES (what each one checks, and where the check runs):
- `unknown_team` (ERROR): a team name matched no alias. Never guessed.
- `same_team` (ERROR): home and away are the same team AFTER matching (two spellings of one
  team). The parser already refuses the same raw name or the same source team id, so this rule
  only adds the case that needs the alias table.
- `league_mismatch` (ERROR): the league key on the record is not the league that was asked for.
- `duplicate_in_batch` (ERROR for the LATER one): the same natural key (league, home, away,
  kickoff) twice in one batch with different source ids, or the same source match id twice. The
  first is kept. The parser already drops a repeated source match id with a warning, so the second
  case only happens for a parse result that did not come from that parser.
- `status_score_mismatch` (ERROR): a not-started fixture that has a score, or a finished fixture
  that has no score.
- `suspect_pair` (WARNING): the same ordered pair of teams twice in one league within 14 days
  (the limit is included) with different source ids. Both are kept: it may be a reschedule or a
  data error.
- `kickoff_changed` (WARNING): a mapped match whose kickoff differs from the stored one. A08b
  uses it to update the kickoff.

The pure checks that need no lookup are here (`has_status_score_mismatch`,
`is_suspect_pair_distance`). The checks that need the alias matcher or the lookup run in
`fanfeed.normalize.fixtures`.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from fanfeed.domain.enums import MatchStatus

# ASSUMPTION (A08a asked for 14 days): two fixtures of the same ordered pair this close are odd.
SUSPECT_PAIR_WINDOW: Final = timedelta(days=14)


class FlagSeverity(StrEnum):
    """`ERROR` holds the fixture, `WARNING` keeps it."""

    ERROR = "error"
    WARNING = "warning"


class FlagCode(StrEnum):
    """Every flag a normalized fixture can get."""

    UNKNOWN_TEAM = "unknown_team"
    SAME_TEAM = "same_team"
    LEAGUE_MISMATCH = "league_mismatch"
    DUPLICATE_IN_BATCH = "duplicate_in_batch"
    STATUS_SCORE_MISMATCH = "status_score_mismatch"
    SUSPECT_PAIR = "suspect_pair"
    KICKOFF_CHANGED = "kickoff_changed"


@dataclass(frozen=True, slots=True)
class FlagRule:
    """The severity and the fixed message of one code."""

    severity: FlagSeverity
    message: str


FLAG_RULES: Final[Mapping[FlagCode, FlagRule]] = MappingProxyType(
    {
        FlagCode.UNKNOWN_TEAM: FlagRule(
            FlagSeverity.ERROR, "a team name has no match in the alias table"
        ),
        FlagCode.SAME_TEAM: FlagRule(
            FlagSeverity.ERROR, "home and away are the same team after matching"
        ),
        FlagCode.LEAGUE_MISMATCH: FlagRule(
            FlagSeverity.ERROR, "the league of the record is not the league that was asked for"
        ),
        FlagCode.DUPLICATE_IN_BATCH: FlagRule(
            FlagSeverity.ERROR, "the same match appears earlier in this batch"
        ),
        FlagCode.STATUS_SCORE_MISMATCH: FlagRule(
            FlagSeverity.ERROR, "the status and the score do not fit each other"
        ),
        FlagCode.SUSPECT_PAIR: FlagRule(
            FlagSeverity.WARNING, "the same two teams meet again within 14 days"
        ),
        FlagCode.KICKOFF_CHANGED: FlagRule(
            FlagSeverity.WARNING, "the kickoff differs from the stored kickoff of this match"
        ),
    }
)


@dataclass(frozen=True, slots=True)
class FixtureFlag:
    """One flag on one fixture. `source_match_id` is the source's own id for the fixture."""

    code: FlagCode
    source_match_id: str

    @property
    def severity(self) -> FlagSeverity:
        return FLAG_RULES[self.code].severity

    @property
    def message(self) -> str:
        return FLAG_RULES[self.code].message

    @property
    def holds(self) -> bool:
        """True when this flag holds the fixture (it is not saved)."""
        return self.severity is FlagSeverity.ERROR


def has_status_score_mismatch(
    status: MatchStatus, home_score: int | None, away_score: int | None
) -> bool:
    """True for a not-started fixture with a score, or a finished fixture without a full score.

    Other statuses are not judged here: no rule was asked for them.
    """
    if status is MatchStatus.NOT_STARTED:
        return home_score is not None or away_score is not None
    if status is MatchStatus.FINISHED:
        return home_score is None or away_score is None
    return False


def is_suspect_pair_distance(first: datetime, second: datetime) -> bool:
    """True when two kickoffs are at most `SUSPECT_PAIR_WINDOW` apart (exactly 14 days counts)."""
    return abs(first - second) <= SUSPECT_PAIR_WINDOW
