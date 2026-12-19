"""Types of the event correction rules (A14 step 1): context, stored view, decision, hold state.

All plain, immutable data, validated when built. No database code, no clock, no decision logic
(`decide_event_updates` is step 2). Lists are tuples. Error messages never hold a name or other
body text.

- `MatchContext`: the internal match, both teams (ids and names AS THE SOURCE WRITES THEM) and the
  match score from the live pipeline when known. It turns a team name into a side or a team id.
- `StoredEvent`: what the database holds about one event, as far as a decision needs it.
- `EventFieldChange`: one field and its value. An `insert` lists all fields of its kind, an
  `update` only the fields that differ, both in the fixed `EVENT_FIELD_ORDER`.
- `EventDecision`: the verdict for ONE event key (see `EventAction`).
- `PendingEventHold`, `EmptyListCount`, `EventHoldState`: what is held per match and key, since
  when, how many polls agreed, and how many polls in a row gave an empty list. The CALLER keeps it
  in memory. If it is lost that is SAFE: nothing held was ever written, so the next polls simply
  hold and confirm again.
- `GoalConsistencyReport`: valid goals per side against the match score, with the information flags
  `goals_vs_score_mismatch` and `score_unknown` (step 3, built by `check_goal_consistency`).
- `EventUpdateResult`: the decisions in source order, the new hold state, the counts.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Final, Literal, Self

from fanfeed.domain.common import check_added_time, same_name
from fanfeed.domain.enums import CardColour, EventStatus, EventType, Source
from fanfeed.domain.events import CardEvent, GoalEvent, MatchEvent
from fanfeed.validate.event_update_flags import EventFlag, EventFlagCode

Side = Literal["home", "away"]


def _need_text(value: str, what: str) -> None:
    if not value or value != value.strip():
        raise ValueError(f"{what} must be text without spaces at the ends and not empty")


def _need_aware(value: datetime, what: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{what} must be timezone-aware")


@dataclass(frozen=True, slots=True)
class MatchContext:
    """One match for the event rules. `match_id` and the team ids are INTERNAL ids; the team
    names are the source's own spelling, so a record's `team_name` can be compared exactly."""

    match_id: str
    home_team_id: str
    away_team_id: str
    home_team_name: str
    away_team_name: str
    home_score: int | None = None
    away_score: int | None = None

    def __post_init__(self) -> None:
        _need_text(self.match_id, "match_id")
        _need_text(self.home_team_id, "home_team_id")
        _need_text(self.away_team_id, "away_team_id")
        _need_text(self.home_team_name, "home_team_name")
        _need_text(self.away_team_name, "away_team_name")
        if self.home_team_id == self.away_team_id:
            raise ValueError("home_team_id and away_team_id must be different")
        if same_name(self.home_team_name, self.away_team_name):
            raise ValueError("home_team_name and away_team_name must be different teams")
        if (self.home_score is None) != (self.away_score is None):
            raise ValueError("home_score and away_score must both be set or both be empty")
        for score in (self.home_score, self.away_score):
            if score is not None and (isinstance(score, bool) or score < 0):
                raise ValueError("a score must be a whole number of 0 or more")

    def side_of(self, team_name: str) -> Side:
        """`home` or `away` for the exact name the source writes. Anything else raises."""
        if team_name == self.home_team_name:
            return "home"
        if team_name == self.away_team_name:
            return "away"
        raise ValueError("the team name is neither the home nor the away team of the match")

    def team_id_of(self, team_name: str) -> str:
        """The internal team id for a source team name (see `side_of`)."""
        return self.home_team_id if self.side_of(team_name) == "home" else self.away_team_id


class EventField(StrEnum):
    """The fields an event decision can carry, in the fixed order they are listed in."""

    TYPE = "type"
    MINUTE = "minute"
    ADDED_TIME = "added_time"
    TEAM_ID = "team_id"
    PLAYER_NAME = "player_name"
    ASSIST_PLAYER_NAME = "assist_player_name"
    COLOUR = "colour"
    PLAYER_ON_NAME = "player_on_name"
    PLAYER_OFF_NAME = "player_off_name"


EVENT_FIELD_ORDER: Final[tuple[EventField, ...]] = tuple(EventField)

_COMMON_FIELDS: Final = (
    EventField.TYPE,
    EventField.MINUTE,
    EventField.ADDED_TIME,
    EventField.TEAM_ID,
)
# The fields an event of each kind has (an insert lists exactly these, in the fixed order).
FIELDS_OF_KIND: Final[dict[EventType, tuple[EventField, ...]]] = {
    EventType.GOAL: (*_COMMON_FIELDS, EventField.PLAYER_NAME, EventField.ASSIST_PLAYER_NAME),
    EventType.CARD: (*_COMMON_FIELDS, EventField.PLAYER_NAME, EventField.COLOUR),
    EventType.SUBSTITUTION: (
        *_COMMON_FIELDS,
        EventField.PLAYER_ON_NAME,
        EventField.PLAYER_OFF_NAME,
    ),
}


@dataclass(frozen=True, slots=True)
class EventFieldChange:
    """One field and the value it should get. `None` is a real value (an assist cleared)."""

    field: EventField
    value: EventType | CardColour | str | int | None


@dataclass(frozen=True, slots=True)
class StoredEvent:
    """The stored view of one event. Fields of other kinds stay None."""

    dedupe_key: str
    type: EventType
    status: EventStatus
    minute: int
    team_id: str
    source: Source
    added_time: int | None = None
    player_name: str | None = None
    assist_player_name: str | None = None
    colour: CardColour | None = None
    player_on_name: str | None = None
    player_off_name: str | None = None

    def __post_init__(self) -> None:
        _need_text(self.dedupe_key, "dedupe_key")
        _need_text(self.team_id, "team_id")
        if isinstance(self.minute, bool) or self.minute < 0:
            raise ValueError("minute must be a whole number of 0 or more")
        check_added_time(self.minute, self.added_time)
        if self.added_time is not None and self.added_time < 1:
            raise ValueError("added_time must be 1 or more")
        wanted = {field.value for field in FIELDS_OF_KIND[self.type]}
        for name in _PLAYER_FIELDS:
            value = getattr(self, name)
            if name not in wanted:
                if value is not None:
                    raise ValueError(f"a {self.type.value} cannot have {name}")
            elif value is None and name != EventField.ASSIST_PLAYER_NAME.value:
                raise ValueError(f"a {self.type.value} needs {name}")
        if self.type is EventType.GOAL and self.assist_player_name is not None:
            assert self.player_name is not None
            if same_name(self.player_name, self.assist_player_name):
                raise ValueError("a player cannot assist their own goal")
        if self.type is EventType.SUBSTITUTION:
            assert self.player_on_name is not None and self.player_off_name is not None
            if same_name(self.player_on_name, self.player_off_name):
                raise ValueError("player_on_name and player_off_name must be different players")

    @classmethod
    def from_event(cls, event: MatchEvent) -> Self:
        """The stored view of an A02 event model."""
        if isinstance(event, GoalEvent):
            return cls(
                dedupe_key=event.dedupe_key,
                type=event.type,
                status=event.status,
                minute=event.minute,
                added_time=event.added_time,
                team_id=event.team_id,
                source=event.source,
                player_name=event.player_name,
                assist_player_name=event.assist_player_name,
            )
        if isinstance(event, CardEvent):
            return cls(
                dedupe_key=event.dedupe_key,
                type=event.type,
                status=event.status,
                minute=event.minute,
                added_time=event.added_time,
                team_id=event.team_id,
                source=event.source,
                player_name=event.player_name,
                colour=event.colour,
            )
        return cls(
            dedupe_key=event.dedupe_key,
            type=event.type,
            status=event.status,
            minute=event.minute,
            added_time=event.added_time,
            team_id=event.team_id,
            source=event.source,
            player_on_name=event.player_on_name,
            player_off_name=event.player_off_name,
        )


_PLAYER_FIELDS: Final = (
    "player_name",
    "assist_player_name",
    "colour",
    "player_on_name",
    "player_off_name",
)


class EventAction(StrEnum):
    """What the caller does with an event key.

    - `insert`: store a new event (`changes` has every field of its kind).
    - `update`: write `changes` (only the fields that differ) and the source.
    - `no_change`: nothing differs, write nothing.
    - `void`: mark the stored event voided (never deleted).
    - `reinstate`: mark the voided event valid again.
    - `hold`: suspicious. NOTHING is written; `held_action` is what waits for confirmation.
    """

    INSERT = "insert"
    UPDATE = "update"
    NO_CHANGE = "no_change"
    VOID = "void"
    REINSTATE = "reinstate"
    HOLD = "hold"


@dataclass(frozen=True, slots=True)
class EventDecision:
    """The verdict for one event key (the key of the source record or of the stored event)."""

    dedupe_key: str
    action: EventAction
    changes: tuple[EventFieldChange, ...] = ()
    flags: tuple[EventFlag, ...] = ()
    held_action: EventAction | None = None

    def __post_init__(self) -> None:
        _need_text(self.dedupe_key, "dedupe_key")
        fields = [change.field for change in self.changes]
        if len(set(fields)) != len(fields):
            raise ValueError("a field appears twice in the changes")
        if fields != sorted(fields, key=EVENT_FIELD_ORDER.index):
            raise ValueError("the changes are not in the fixed field order")
        if self.action is EventAction.INSERT:
            self._check_insert()
        elif self.action is EventAction.UPDATE:
            if not self.changes:
                raise ValueError("an update needs at least one changed field")
        elif self.changes:
            raise ValueError(f"a {self.action.value} decision carries no changes")
        if self.action is EventAction.HOLD:
            if self.held_action not in _HELD_ACTIONS:
                raise ValueError("a hold names what is held: insert, update, void or reinstate")
            if not any(flag.creates_hold for flag in self.flags):
                raise ValueError("a hold needs at least one flag that explains it")
        elif self.held_action is not None:
            raise ValueError("only a hold has a held_action")

    def _check_insert(self) -> None:
        kinds = [c.value for c in self.changes if c.field is EventField.TYPE]
        kind = kinds[0] if kinds else None
        if not isinstance(kind, EventType):
            raise ValueError("an insert lists the event type")
        if tuple(c.field for c in self.changes) != FIELDS_OF_KIND[kind]:
            raise ValueError(
                f"an insert of a {kind.value} lists exactly the fields of a {kind.value}"
            )

    @property
    def flag_codes(self) -> tuple[EventFlagCode, ...]:
        return tuple(flag.code for flag in self.flags)


_HELD_ACTIONS: Final = frozenset(
    {EventAction.INSERT, EventAction.UPDATE, EventAction.VOID, EventAction.REINSTATE}
)


@dataclass(frozen=True, slots=True)
class PendingEventHold:
    """A held change of one event. `agreeing_polls` counts the polls that agree with it
    (1 for the poll that created the hold). `flags` are the suspicious codes only."""

    match_id: str
    dedupe_key: str
    held_action: EventAction
    flags: tuple[EventFlagCode, ...]
    since: datetime
    agreeing_polls: int
    source: Source
    changes: tuple[EventFieldChange, ...] = ()

    def __post_init__(self) -> None:
        _need_text(self.match_id, "match_id")
        _need_text(self.dedupe_key, "dedupe_key")
        _need_aware(self.since, "since")
        if self.held_action not in _HELD_ACTIONS:
            raise ValueError("a hold names what is held: insert, update, void or reinstate")
        if isinstance(self.agreeing_polls, bool) or self.agreeing_polls < 1:
            raise ValueError("agreeing_polls must be 1 or more")
        if not self.flags:
            raise ValueError("a hold needs at least one flag code")


@dataclass(frozen=True, slots=True)
class EmptyListCount:
    """Consecutive polls in which a match with stored events got an empty event list."""

    match_id: str
    polls: int

    def __post_init__(self) -> None:
        _need_text(self.match_id, "match_id")
        if isinstance(self.polls, bool) or self.polls < 1:
            raise ValueError("polls must be 1 or more")


@dataclass(frozen=True, slots=True)
class EventHoldState:
    """Everything the caller keeps in memory between polls. Holds are sorted by match id and
    key, empty-list counts by match id; no pair repeats."""

    holds: tuple[PendingEventHold, ...] = ()
    empty_lists: tuple[EmptyListCount, ...] = ()

    def __post_init__(self) -> None:
        pairs = [(hold.match_id, hold.dedupe_key) for hold in self.holds]
        if pairs != sorted(set(pairs)):
            raise ValueError("holds must be sorted by match id and key, without repeats")
        matches = [entry.match_id for entry in self.empty_lists]
        if matches != sorted(set(matches)):
            raise ValueError("empty list counts must be sorted by match id, without repeats")

    def pending_for(self, match_id: str, dedupe_key: str) -> PendingEventHold | None:
        for hold in self.holds:
            if hold.match_id == match_id and hold.dedupe_key == dedupe_key:
                return hold
        return None

    def empty_polls(self, match_id: str) -> int:
        for entry in self.empty_lists:
            if entry.match_id == match_id:
                return entry.polls
        return 0


class GoalConsistencyFlag(StrEnum):
    """The two information flags of a goal consistency report (never a hold, never blocking)."""

    GOALS_VS_SCORE_MISMATCH = "goals_vs_score_mismatch"
    SCORE_UNKNOWN = "score_unknown"


# The fixed text of each flag. No name, id or value ever goes into it.
GOAL_CONSISTENCY_MESSAGES: Final[Mapping[GoalConsistencyFlag, str]] = MappingProxyType(
    {
        GoalConsistencyFlag.GOALS_VS_SCORE_MISMATCH: (
            "the valid goal events of this source do not add up to the match score; for a few "
            "polls this is normal while the match is live, because the score and the events "
            "come from different requests; only a mismatch that lasts longer than a few polls "
            "is a problem"
        ),
        GoalConsistencyFlag.SCORE_UNKNOWN: (
            "the match score is not known, so the goal events cannot be checked against it"
        ),
    }
)


@dataclass(frozen=True, slots=True)
class GoalConsistencyReport:
    """The VALID goal events of ONE source, counted per side, against the match score (A14 step 3).

    `other_goals` counts valid goals whose team is neither side of the match (a stored data error;
    normally 0). A score of None means the live pipeline does not know it. It is INFORMATION only:
    the report never blocks anything and never changes a decision.
    """

    home_goals: int
    away_goals: int
    home_score: int | None
    away_score: int | None
    other_goals: int = 0

    def __post_init__(self) -> None:
        if min(self.home_goals, self.away_goals, self.other_goals) < 0:
            raise ValueError("a goal count cannot be negative")
        if (self.home_score is None) != (self.away_score is None):
            raise ValueError("home_score and away_score must both be set or both be empty")

    @property
    def consistent(self) -> bool | None:
        """True or False when the score is known, None when it is not."""
        if self.home_score is None:
            return None
        counts = (self.home_goals, self.away_goals)
        return counts == (self.home_score, self.away_score) and self.other_goals == 0

    @property
    def flag(self) -> GoalConsistencyFlag | None:
        """`score_unknown`, `goals_vs_score_mismatch`, or None when the goals match the score."""
        verdict = self.consistent
        if verdict is None:
            return GoalConsistencyFlag.SCORE_UNKNOWN
        return None if verdict else GoalConsistencyFlag.GOALS_VS_SCORE_MISMATCH

    @property
    def message(self) -> str | None:
        """The fixed text of `flag`, or None when there is no flag."""
        flag = self.flag
        return None if flag is None else GOAL_CONSISTENCY_MESSAGES[flag]


@dataclass(frozen=True, slots=True)
class EventUpdateCounts:
    """How many decisions of each kind. `cleared` counts holds dropped because the source is back
    to normal, `expired` counts holds dropped for age (added in step 2, default 0)."""

    inserted: int = 0
    updated: int = 0
    no_change: int = 0
    voided: int = 0
    reinstated: int = 0
    held: int = 0
    expired: int = 0
    cleared: int = 0

    def __post_init__(self) -> None:
        numbers = (
            self.inserted,
            self.updated,
            self.no_change,
            self.voided,
            self.reinstated,
            self.held,
            self.expired,
            self.cleared,
        )
        if any(isinstance(n, bool) or n < 0 for n in numbers):
            raise ValueError("a count must be a whole number of 0 or more")


@dataclass(frozen=True, slots=True)
class EventUpdateResult:
    """What one call decided: the decisions in source order, the new hold state to keep in
    memory, the counts, the flags of the whole poll and the goal consistency report (step 3: the
    valid goals of the source as they are AFTER this round's decisions are applied)."""

    decisions: tuple[EventDecision, ...]
    hold_state: EventHoldState
    counts: EventUpdateCounts
    flags: tuple[EventFlag, ...] = ()
    consistency: GoalConsistencyReport | None = None
