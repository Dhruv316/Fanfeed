"""Types of the lineup update rules (A14a step 2). Plain, immutable data, no logic.

- `LineupMatchContext`: internal match id, status, kickoff (UTC), both team ids and the names AS
  THE SOURCE OF THE RESPONSE WRITES THEM.
- `StoredLineupEntry`: what the database holds about one player, as far as a decision needs it.
- `LineupDecision`: the verdict for one (team, key).
- `LineupPendingRemoval`, `LineupHoldState`: held removals per match, source, team and keys. The
  CALLER keeps them in memory. Losing them is safe: it only delays.
- `LineupUpdateResult`: decisions in the order to apply them, the new hold state, counts, flags.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from fanfeed.domain.enums import LineupRole, MatchStatus, Source
from fanfeed.validate.lineup_update_flags import LineupFlag, LineupFlagCode


def _need_text(value: str, what: str) -> None:
    if not value or value != value.strip():
        raise ValueError(f"{what} must be text without spaces at the ends and not empty")


def _need_aware(value: datetime, what: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{what} must be timezone-aware")


@dataclass(frozen=True, slots=True)
class LineupMatchContext:
    """One match for the lineup rules."""

    match_id: str
    status: MatchStatus
    kickoff_utc: datetime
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
        _need_aware(self.kickoff_utc, "kickoff_utc")
        if self.home_team_id == self.away_team_id:
            raise ValueError("home_team_id and away_team_id must be different")
        if self.home_team_name == self.away_team_name:
            raise ValueError("home_team_name and away_team_name must be different")


@dataclass(frozen=True, slots=True)
class StoredLineupEntry:
    """One stored row of `match_lineups`, the fields a decision needs."""

    key: str
    team_id: str
    role: LineupRole
    shirt_number: int | None
    position: str | None
    player_name: str
    source_player_id: str | None
    source: Source


class LineupAction(StrEnum):
    INSERT = "insert"
    UPDATE = "update"
    REMOVE = "remove"
    HOLD = "hold"
    NO_CHANGE = "no_change"


class LineupField(StrEnum):
    """The fields an update may change, in this order."""

    ROLE = "role"
    SHIRT_NUMBER = "shirt_number"
    POSITION = "position"
    PLAYER_NAME = "player_name"


@dataclass(frozen=True, slots=True)
class LineupFieldChange:
    field: LineupField
    value: LineupRole | int | str | None


@dataclass(frozen=True, slots=True)
class LineupDecision:
    """`entry` is set for an insert only, `changes` for an update only."""

    action: LineupAction
    team_id: str
    key: str
    entry: StoredLineupEntry | None = None
    changes: tuple[LineupFieldChange, ...] = ()
    flags: tuple[LineupFlag, ...] = ()

    def __post_init__(self) -> None:
        if (self.entry is not None) != (self.action is LineupAction.INSERT):
            raise ValueError("an insert, and only an insert, has an entry")
        if bool(self.changes) != (self.action is LineupAction.UPDATE):
            raise ValueError("an update, and only an update, has changes")


@dataclass(frozen=True, slots=True)
class LineupPendingRemoval:
    """The pending removal of one team. `polls` counts agreeing polls while removal was allowed."""

    match_id: str
    source: Source
    team_id: str
    keys: tuple[str, ...]
    since: datetime
    last_seen: datetime
    polls: int
    mass: bool

    def __post_init__(self) -> None:
        _need_aware(self.since, "since")
        _need_aware(self.last_seen, "last_seen")
        if not self.keys or self.polls < 0:
            raise ValueError("a pending removal needs keys and a poll count of 0 or more")


@dataclass(frozen=True, slots=True)
class LineupHoldState:
    pending: tuple[LineupPendingRemoval, ...] = ()


@dataclass(frozen=True, slots=True)
class LineupCounts:
    """Players, not holds. `ignored` counts foreign stored entries and unusable records."""

    inserted: int = 0
    updated: int = 0
    removed: int = 0
    unchanged: int = 0
    held: int = 0
    cleared: int = 0
    expired: int = 0
    ignored: int = 0


@dataclass(frozen=True, slots=True)
class LineupUpdateResult:
    decisions: tuple[LineupDecision, ...]
    hold_state: LineupHoldState
    counts: LineupCounts
    flags: tuple[LineupFlagCode, ...]
