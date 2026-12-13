"""Source-level records (A06b-1): what a parser hands over, before any matching or normalizing.

These are NOT the domain models in `fanfeed.domain`. They describe what ONE source said, in that
source's own words and ids: team and player names are the source's spelling (matching them to our
teams is A08 and A16), ids are the source's own ids kept as text, and there is no internal id.
Every record carries the `source` it came from and the `fetched_at` time of the response it was
read from (UTC). The status is our PROVISIONAL `MatchStatus` plus, when the source has one, the
raw status text exactly as the source gave it, so a wrong mapping can be found later.

Design rules:
- Strict about what a source must give: required fields have no default, text is never empty,
  numbers are real integers (a bool or a string is rejected, not converted), datetimes are
  timezone-aware and stored in UTC (a naive one is rejected).
- Optional means "the source may not provide it". An unknown value stays None. It is never
  guessed, and a missing score is never turned into 0.
- Nothing here was checked against a real sample (the samples folder was empty when this was
  written, see docs/BUILD_LOG.md, build A06b-1). The field list comes from docs/02 and docs/04.
  Real samples may add fields or loosen one; that is decided in A07 and later steps.

Events are three models (goal, card, substitution) with a `type` field, the same design as
`fanfeed.domain.events`, so a card cannot carry an assist and a substitution always has a player
on and a player off.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from fanfeed.domain.common import (
    DomainModel,
    NonEmptyStr,
    PlayerName,
    UtcDatetime,
    check_added_time,
    same_name,
)
from fanfeed.domain.enums import CardColour, EventType, LineupRole, MatchStatus, Source
from fanfeed.domain.models import RATING_RANGE

# strict=True: 2 is accepted, "2" and True are not. A parser must convert on purpose.
Score = Annotated[int, Field(strict=True, ge=0)]
Minute = Annotated[int, Field(strict=True, ge=0)]
AddedTime = Annotated[int, Field(strict=True, ge=1)]
ShirtNumber = Annotated[int, Field(strict=True, ge=1)]
Rating = Annotated[
    float,
    Field(strict=True, ge=RATING_RANGE[0], le=RATING_RANGE[1], allow_inf_nan=False),
]


class SourceMatchRef(DomainModel):
    """One match as ONE source knows it: the source and the source's own match id, as text.

    It is how the pipeline asks an adapter about a match. It is hashable (usable as a dict key).
    """

    source: Source
    match_id: NonEmptyStr

    def ensure_source(self, expected: Source) -> None:
        """Raise ValueError if this reference belongs to another source (a wiring mistake)."""
        if self.source is not expected:
            raise ValueError(
                f"a {self.source.value} match reference was given to the {expected.value} adapter"
            )


class SourceRecord(DomainModel):
    """Fields every record has: the source and when the response it came from was fetched."""

    source: Source
    fetched_at: UtcDatetime


class MatchRecord(SourceRecord):
    """A record about one match. `match_id` is the source's own id for it, as text."""

    match_id: NonEmptyStr

    @property
    def match_ref(self) -> SourceMatchRef:
        return SourceMatchRef(source=self.source, match_id=self.match_id)


def _check_score_pair(home: int | None, away: int | None) -> None:
    if (home is None) != (away is None):
        raise ValueError("home_score and away_score must both be set or both be empty")


class FixtureRecord(MatchRecord):
    """One match in a fixtures list: who plays whom, where, when, and the status at fetch time.

    `raw_status` is the source's own status text or code, as text, kept for audit. It is optional
    because a fixtures list may not carry one. Scores stay empty until the source gives them.
    """

    league_name: NonEmptyStr
    source_league_id: NonEmptyStr | None = None
    kickoff: UtcDatetime
    home_team_name: NonEmptyStr
    home_source_team_id: NonEmptyStr | None = None
    away_team_name: NonEmptyStr
    away_source_team_id: NonEmptyStr | None = None
    status: MatchStatus
    raw_status: NonEmptyStr | None = None
    home_score: Score | None = None
    away_score: Score | None = None

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        if same_name(self.home_team_name, self.away_team_name):
            raise ValueError("home_team_name and away_team_name must be different teams")
        if (
            self.home_source_team_id is not None
            and self.home_source_team_id == self.away_source_team_id
        ):
            raise ValueError("home_source_team_id and away_source_team_id must be different")
        _check_score_pair(self.home_score, self.away_score)
        return self


class LiveStateRecord(MatchRecord):
    """The live state of one match: status, minute (with optional added time) and score.

    `minute` is None when the source gives none (not started, half time, finished).
    `added_time` is the 2 in 45+2 and needs a minute.
    """

    status: MatchStatus
    raw_status: NonEmptyStr | None = None
    minute: Minute | None = None
    added_time: AddedTime | None = None
    home_score: Score | None = None
    away_score: Score | None = None

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        check_added_time(self.minute, self.added_time)
        _check_score_pair(self.home_score, self.away_score)
        return self


class _EventRecordBase(MatchRecord):
    """Fields every event record has. `source_event_id` is set only if the source has one."""

    minute: Minute
    added_time: AddedTime | None = None
    team_name: NonEmptyStr
    source_event_id: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _check_clock(self) -> Self:
        check_added_time(self.minute, self.added_time)
        return self


class GoalRecord(_EventRecordBase):
    """A goal. The assist is optional (a source may not give it: 365Scores has none)."""

    type: Literal[EventType.GOAL] = EventType.GOAL
    player_name: PlayerName
    assist_player_name: PlayerName | None = None
    source_player_id: NonEmptyStr | None = None
    assist_source_player_id: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _check_assist(self) -> Self:
        assist = self.assist_player_name
        if assist is not None and same_name(self.player_name, assist):
            raise ValueError("a player cannot assist their own goal")
        return self


class CardRecord(_EventRecordBase):
    """A yellow or red card."""

    type: Literal[EventType.CARD] = EventType.CARD
    player_name: PlayerName
    colour: CardColour
    source_player_id: NonEmptyStr | None = None


class SubstitutionRecord(_EventRecordBase):
    """A player coming on and a player going off."""

    type: Literal[EventType.SUBSTITUTION] = EventType.SUBSTITUTION
    player_on_name: PlayerName
    player_off_name: PlayerName
    player_on_source_id: NonEmptyStr | None = None
    player_off_source_id: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _check_players(self) -> Self:
        if same_name(self.player_on_name, self.player_off_name):
            raise ValueError("player_on_name and player_off_name must be different players")
        return self


EventRecord = GoalRecord | CardRecord | SubstitutionRecord


class LineupEntryRecord(MatchRecord):
    """One player in a team's lineup: starter or bench. Shirt number and position are optional."""

    team_name: NonEmptyStr
    player_name: PlayerName
    role: LineupRole
    shirt_number: ShirtNumber | None = None
    position: NonEmptyStr | None = None
    source_player_id: NonEmptyStr | None = None


class PlayerRatingRecord(MatchRecord):
    """A player's rating in one match, from one source. The range is the domain's RATING_RANGE
    (still unverified: the real Rubiscore samples do not show the scale, see docs/BUILD_LOG.md).

    The three optional fields (A15a) are for matching players across sources in A16. Each is None
    when the source does not give it: `source_player_id` is the source's own player id as text,
    `shirt_number` and `position` are the same as in `LineupEntryRecord`.
    """

    team_name: NonEmptyStr
    player_name: PlayerName
    rating: Rating
    source_player_id: NonEmptyStr | None = None
    shirt_number: ShirtNumber | None = None
    position: NonEmptyStr | None = None
