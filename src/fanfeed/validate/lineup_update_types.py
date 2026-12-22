"""Types of the lineup update rules (A14a): context, stored view, decision, hold state, result.

All plain, immutable data, validated when built. No database code, no clock, no decision logic
(`decide_lineup_update` is in `lineup_update.py`). Lists are tuples. Error messages never hold a
name or other body text.

- `LineupMatchContext`: the internal match, its status and kickoff (UTC) and both teams (ids and
  names AS THE SOURCE WRITES THEM). It turns a team name into a team id.
- `StoredLineupEntry`: what the database holds about one entry, as far as a decision needs it.
- `LineupDecision`: the verdict for ONE entry key of ONE team (see `LineupAction`).
- `PendingLineupHold`, `LineupHoldState`: what is held, since when and how many polls agreed.
  The CALLER keeps it in memory. If it is lost that is SAFE: nothing held was ever written, so
  the next polls simply hold and confirm again.
- `LineupUpdateResult`: the decisions in order, the new hold state, the counts, the poll flags
  and the availability the rules acted on.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Final

from fanfeed.domain.common import same_name
from fanfeed.domain.enums import LineupRole, MatchStatus, Source
from fanfeed.sources.parsing import LineupAvailability
from fanfeed.validate.lineup_update_flags import LineupFlag, LineupFlagCode

SHIRT_RANGE: Final = (0, 99)


def _need_text(value: str, what: str) -> None:
    if not value or value != value.strip():
        raise ValueError(f"{what} must be text without spaces at the ends and not empty")


def _need_aware(value: datetime, what: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{what} must be timezone-aware")


def _need_shirt(value: int | None) -> None:
    if value is None:
        return
    if isinstance(value, bool) or not SHIRT_RANGE[0] <= value <= SHIRT_RANGE[1]:
        raise ValueError("a shirt number must be a whole number from 0 to 99")


@dataclass(frozen=True, slots=True)
class LineupMatchContext:
    """One match for the lineup rules. `match_id` and the team ids are INTERNAL ids; the team
    names are the source's own spelling, so a record's `team_name` can be compared exactly.
    `kickoff` is UTC (any aware time is accepted and compared as an instant)."""

    match_id: str
    status: MatchStatus
    kickoff: datetime
    home_team_id: str
    away_team_id: str
    home_team_name: str
    away_team_name: str

    def __post_init__(self) -> None:
        _need_text(self.match_id, "match_id")
        _need_text(self.home_team_id, "home_team_id")
        _need_text(self.away_team_id, "away_team_id")
        _need_text(self.home_team_name, "home_team_name")
        _need_text(self.away_team_name, "away_team_name")
        _need_aware(self.kickoff, "kickoff")
        if self.home_team_id == self.away_team_id:
            raise ValueError("home_team_id and away_team_id must be different")
        if same_name(self.home_team_name, self.away_team_name):
            raise ValueError("home_team_name and away_team_name must be different teams")

    def team_id_of(self, team_name: str) -> str:
        """The internal team id for the exact name the source writes. Anything else raises."""
        if team_name == self.home_team_name:
            return self.home_team_id
        if team_name == self.away_team_name:
            return self.away_team_id
        raise ValueError("the team name is neither the home nor the away team of the match")

    @property
    def team_ids(self) -> tuple[str, str]:
        return (self.home_team_id, self.away_team_id)

    def removal_allowed(self, now: datetime) -> bool:
        """A stored player may be removed only while the match has not started: the status is
        `not_started` AND `now` is before the kickoff (a status that lags behind a started match
        must not let a removal through)."""
        return self.status is MatchStatus.NOT_STARTED and now.astimezone(
            UTC
        ) < self.kickoff.astimezone(UTC)


class LineupField(StrEnum):
    """The fields a lineup decision can carry, in the fixed order they are listed in."""

    PLAYER_NAME = "player_name"
    SOURCE_PLAYER_ID = "source_player_id"
    ROLE = "role"
    SHIRT_NUMBER = "shirt_number"
    POSITION = "position"


LINEUP_FIELD_ORDER: Final[tuple[LineupField, ...]] = tuple(LineupField)
# The fields an `update` may carry: the key, the team, the match and the source never change, and
# the source player id belongs to the key.
UPDATABLE_FIELDS: Final = frozenset(
    {LineupField.PLAYER_NAME, LineupField.ROLE, LineupField.SHIRT_NUMBER, LineupField.POSITION}
)


@dataclass(frozen=True, slots=True)
class LineupFieldChange:
    """One field and the value it should get. `None` is a real value (a position cleared)."""

    field: LineupField
    value: LineupRole | str | int | None


@dataclass(frozen=True, slots=True)
class StoredLineupEntry:
    """The stored view of one lineup entry."""

    team_id: str
    lineup_key: str
    player_name: str
    role: LineupRole
    source: Source
    shirt_number: int | None = None
    position: str | None = None
    source_player_id: str | None = None

    def __post_init__(self) -> None:
        _need_text(self.team_id, "team_id")
        _need_text(self.lineup_key, "lineup_key")
        _need_text(self.player_name, "player_name")
        _need_shirt(self.shirt_number)


class LineupAction(StrEnum):
    """What the caller does with a lineup entry.

    - `insert`: store a new entry (`changes` has all five fields).
    - `update`: write `changes` (only the fields that differ).
    - `remove`: the CONFIRMED removal of a stored entry (before kickoff only).
    - `hold`: suspicious. NOTHING is written; the removal waits for confirmation.
    - `no_change`: nothing differs, write nothing.
    """

    INSERT = "insert"
    UPDATE = "update"
    REMOVE = "remove"
    HOLD = "hold"
    NO_CHANGE = "no_change"


@dataclass(frozen=True, slots=True)
class LineupDecision:
    """The verdict for one entry key of one team."""

    team_id: str
    lineup_key: str
    action: LineupAction
    changes: tuple[LineupFieldChange, ...] = ()
    flags: tuple[LineupFlag, ...] = ()

    def __post_init__(self) -> None:
        _need_text(self.team_id, "team_id")
        _need_text(self.lineup_key, "lineup_key")
        fields = [change.field for change in self.changes]
        if len(set(fields)) != len(fields):
            raise ValueError("a field appears twice in the changes")
        if fields != sorted(fields, key=LINEUP_FIELD_ORDER.index):
            raise ValueError("the changes are not in the fixed field order")
        if self.action is LineupAction.INSERT:
            if tuple(fields) != LINEUP_FIELD_ORDER:
                raise ValueError("an insert lists all five fields")
        elif self.action is LineupAction.UPDATE:
            if not self.changes:
                raise ValueError("an update needs at least one changed field")
            if not set(fields) <= UPDATABLE_FIELDS:
                raise ValueError("an update may only change the name, role, shirt or position")
        elif self.changes:
            raise ValueError(f"a {self.action.value} decision carries no changes")
        if self.action is LineupAction.HOLD and not any(f.creates_hold for f in self.flags):
            raise ValueError("a hold needs at least one flag that explains it")

    @property
    def flag_codes(self) -> tuple[LineupFlagCode, ...]:
        return tuple(flag.code for flag in self.flags)


@dataclass(frozen=True, slots=True)
class PendingLineupHold:
    """A held removal. `lineup_keys` is one key (a single player) or several (a MASS removal of
    one team: ONE hold). `flags` are the suspicious codes of the hold itself (`player_missing` or
    `mass_removal`). `agreeing_polls` counts the polls that agree (1 for the creating poll)."""

    match_id: str
    source: Source
    team_id: str
    lineup_keys: tuple[str, ...]
    flags: tuple[LineupFlagCode, ...]
    since: datetime
    agreeing_polls: int

    def __post_init__(self) -> None:
        _need_text(self.match_id, "match_id")
        _need_text(self.team_id, "team_id")
        _need_aware(self.since, "since")
        if not self.lineup_keys or list(self.lineup_keys) != sorted(set(self.lineup_keys)):
            raise ValueError("lineup_keys must be sorted, without repeats, and not empty")
        if not self.flags:
            raise ValueError("a hold needs at least one flag code")
        if isinstance(self.agreeing_polls, bool) or self.agreeing_polls < 1:
            raise ValueError("agreeing_polls must be 1 or more")

    @property
    def identity(self) -> tuple[str, str, str, tuple[str, ...]]:
        return (self.match_id, self.source.value, self.team_id, self.lineup_keys)

    @property
    def is_mass(self) -> bool:
        return LineupFlagCode.LINEUP_MASS_REMOVAL in self.flags


@dataclass(frozen=True, slots=True)
class LineupHoldState:
    """Everything the caller keeps in memory between polls. Holds are sorted by identity."""

    holds: tuple[PendingLineupHold, ...] = ()

    def __post_init__(self) -> None:
        identities = [hold.identity for hold in self.holds]
        if identities != sorted(set(identities)):
            raise ValueError("holds must be sorted by identity, without repeats")


@dataclass(frozen=True, slots=True)
class LineupUpdateCounts:
    """How many decisions of each kind. `cleared` counts holds dropped because the player is
    back, `expired` counts holds dropped for age."""

    inserted: int = 0
    updated: int = 0
    removed: int = 0
    held: int = 0
    no_change: int = 0
    expired: int = 0
    cleared: int = 0

    def __post_init__(self) -> None:
        numbers = (
            self.inserted,
            self.updated,
            self.removed,
            self.held,
            self.no_change,
            self.expired,
            self.cleared,
        )
        if any(isinstance(n, bool) or n < 0 for n in numbers):
            raise ValueError("a count must be a whole number of 0 or more")


@dataclass(frozen=True, slots=True)
class LineupUpdateResult:
    """What one call decided. `availability` is the one the rules acted on: the parser's, or for
    a parser that does not say (365Scores) `official` when it gave records and `absent` when not."""

    decisions: tuple[LineupDecision, ...]
    hold_state: LineupHoldState
    counts: LineupUpdateCounts
    availability: LineupAvailability
    flags: tuple[LineupFlag, ...] = ()
