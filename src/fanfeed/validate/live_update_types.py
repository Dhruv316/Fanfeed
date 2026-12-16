"""Types of the live update rules (A11 step 1): the stored view, the decision and the hold state.

All plain, immutable data. No database code, no clock. Lists are tuples, so a value can be copied,
compared and kept by the caller without any risk of changing it by accident.

- `StoredLiveState`: what the database holds about one match, as far as the rules need it. Built
  from the A02 `Match` model (`StoredLiveState.from_match`) or from its fields.
- `FieldChange`: one field and the new value for it. A decision lists only fields that differ.
- `LiveDecision`: the verdict for ONE record (see `LiveAction`).
- `PendingHold`, `HoldState`: what is held, per internal match id, and how many polls in a row a
  live match has been absent from the feed. The CALLER keeps it in memory and passes it in and
  back. If the service restarts it is lost, and that is SAFE: the next polls simply hold and
  confirm again, and a held change is never written (so nothing can be written wrongly).
- `LiveUpdateResult`: the decisions in the order of the records, the new hold state, the counts.

The source of the last update is NOT a compared field: a record that differs only in its source is
"no change". On `apply` the caller writes the source of the record next to the changed fields.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Self

from fanfeed.domain.common import check_added_time
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.models import Match
from fanfeed.validate.live_update_flags import LiveFlag, LiveFlagCode


class LiveField(StrEnum):
    """The fields a live update can change, in the fixed order they are listed in."""

    STATUS = "status"
    MINUTE = "minute"
    ADDED_TIME = "added_time"
    HOME_SCORE = "home_score"
    AWAY_SCORE = "away_score"


FIELD_ORDER: tuple[LiveField, ...] = tuple(LiveField)


@dataclass(frozen=True, slots=True)
class FieldChange:
    """One field and the value it should get. `None` is a real value (added time cleared)."""

    field: LiveField
    value: MatchStatus | int | None


@dataclass(frozen=True, slots=True)
class StoredLiveState:
    """The stored view of one match. `match_id` is the INTERNAL id."""

    match_id: str
    status: MatchStatus
    kickoff_utc: datetime
    source: Source
    minute: int | None = None
    added_time: int | None = None
    home_score: int | None = None
    away_score: int | None = None

    def __post_init__(self) -> None:
        if self.kickoff_utc.tzinfo is None or self.kickoff_utc.utcoffset() is None:
            raise ValueError("kickoff_utc must be timezone-aware")
        if (self.home_score is None) != (self.away_score is None):
            raise ValueError("home_score and away_score must both be set or both be empty")
        check_added_time(self.minute, self.added_time)

    @classmethod
    def from_match(cls, match: Match) -> Self:
        """The stored view of an A02 `Match` (no database code)."""
        return cls(
            match_id=match.id,
            status=match.status,
            kickoff_utc=match.kickoff,
            source=match.source,
            minute=match.minute,
            added_time=match.added_time,
            home_score=match.home_score,
            away_score=match.away_score,
        )


class LiveAction(StrEnum):
    """What the caller does with a record.

    - `apply`: write `changes` (only the fields that differ) and the record's source.
    - `no_change`: nothing differs, write nothing.
    - `hold`: suspicious. NOTHING is written; `pending` is the change that waits for confirmation.
    - `reject`: reserved. No rule returns it (a suspicious change is held, never refused).
    - `skip`: the record cannot be used (unmapped match). Nothing is written.
    """

    APPLY = "apply"
    NO_CHANGE = "no_change"
    HOLD = "hold"
    REJECT = "reject"
    SKIP = "skip"


@dataclass(frozen=True, slots=True)
class LiveDecision:
    """The verdict for one record. `match_id` is the internal id, None when unmapped."""

    source_match_id: str
    match_id: str | None
    action: LiveAction
    changes: tuple[FieldChange, ...] = ()
    flags: tuple[LiveFlag, ...] = ()
    pending: tuple[FieldChange, ...] | None = None

    @property
    def flag_codes(self) -> tuple[LiveFlagCode, ...]:
        return tuple(flag.code for flag in self.flags)


@dataclass(frozen=True, slots=True)
class PendingHold:
    """A held change of one match. `agreeing_polls` counts the polls that agree with it
    (1 for the poll that created the hold). `flags` are the suspicious codes only."""

    match_id: str
    changes: tuple[FieldChange, ...]
    flags: tuple[LiveFlagCode, ...]
    since: datetime
    agreeing_polls: int
    source: Source


@dataclass(frozen=True, slots=True)
class AbsenceCount:
    """Consecutive polls in which a stored live match was missing from the feed."""

    match_id: str
    polls: int


@dataclass(frozen=True, slots=True)
class HoldState:
    """Everything the caller keeps in memory between polls. Entries are sorted by match id."""

    holds: tuple[PendingHold, ...] = ()
    absences: tuple[AbsenceCount, ...] = ()

    def pending_for(self, match_id: str) -> PendingHold | None:
        for hold in self.holds:
            if hold.match_id == match_id:
                return hold
        return None

    def absent_polls(self, match_id: str) -> int:
        for entry in self.absences:
            if entry.match_id == match_id:
                return entry.polls
        return 0


@dataclass(frozen=True, slots=True)
class MissingLiveMatch:
    """A stored live match that was absent from the feed for the configured polls in a row.

    Information only: absence is never evidence, so no decision about its state exists.
    """

    match_id: str
    polls: int
    flags: tuple[LiveFlag, ...] = (LiveFlag(LiveFlagCode.MISSING_FROM_FEED),)


@dataclass(frozen=True, slots=True)
class LiveUpdateCounts:
    """How many of each kind. `unmapped` is also counted in `skipped`.

    - `confirmed`: applies that confirmed a hold (same source or other source).
    - `cleared`: decisions that carry `hold_cleared`.
    - `expired`: holds dropped because they were not confirmed in time (also for matches that were
      not in this poll).
    - `missing_live`: stored live matches listed in `LiveUpdateResult.missing_live`.
    `rejected` is always 0: no rule refuses a record for good (the action is reserved).
    """

    applied: int = 0
    no_change: int = 0
    held: int = 0
    rejected: int = 0
    skipped: int = 0
    unmapped: int = 0
    confirmed: int = 0
    cleared: int = 0
    expired: int = 0
    missing_live: int = 0


@dataclass(frozen=True, slots=True)
class LiveUpdateResult:
    """What one call decided.

    `decisions`: one per record, in the order of the records, FOLLOWED by one `apply` per match
    whose hold was confirmed only by a record of the other source (`confirming`) while the feed
    had no record for it (its `source_match_id` is the id of the confirming record). `hold_state`:
    the new state to keep in memory. `missing_live`: live matches absent long enough, sorted by id.
    `flags`: flags of the whole poll (`empty_feed`).
    """

    decisions: tuple[LiveDecision, ...]
    hold_state: HoldState
    counts: LiveUpdateCounts
    missing_live: tuple[MissingLiveMatch, ...] = ()
    flags: tuple[LiveFlag, ...] = ()
