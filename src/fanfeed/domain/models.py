"""Internal domain models: league, team, match, player rating and lineup entry.

These describe FanFeed's own format, not any source's response. Match events live in events.py.
Every model that carries source data carries which source it came from and when (`updated_at`).
League and Team are internal reference data, so they carry no source.
"""

from typing import Final, Self

from pydantic import Field, model_validator

from fanfeed.domain.common import (
    DomainModel,
    InternalId,
    NonEmptyStr,
    PlayerName,
    UtcDatetime,
    check_added_time,
)
from fanfeed.domain.enums import LineupRole, MatchStatus, Source

# Allowed player rating range as (lowest, highest), both inclusive.
# STILL UNVERIFIED (A15a step 1): the real Rubiscore samples hold ratings from 5.89 to 6.95 (about
# 10 minutes into one match) and do not show the scale, so the range is unchanged. Rubiscore
# writes the integer 0 for a player who has not played: that is "not rated", not a rating.
RATING_RANGE: Final[tuple[float, float]] = (0.0, 10.0)


class League(DomainModel):
    """A competition, for example a national league."""

    id: InternalId
    name: NonEmptyStr


class Team(DomainModel):
    """A team. Source spellings are handled by the alias table in `matching/`, not here."""

    id: InternalId
    name: NonEmptyStr


class Match(DomainModel):
    """One match. Scores and minute stay empty until a source gives them, never guessed as 0."""

    id: InternalId
    league_id: InternalId
    kickoff: UtcDatetime
    home_team_id: InternalId
    away_team_id: InternalId
    status: MatchStatus
    minute: int | None = Field(default=None, ge=0)
    added_time: int | None = Field(default=None, ge=1)
    home_score: int | None = Field(default=None, ge=0)
    away_score: int | None = Field(default=None, ge=0)
    source: Source
    updated_at: UtcDatetime

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        if self.home_team_id == self.away_team_id:
            raise ValueError("home_team_id and away_team_id must be different teams")
        if (self.home_score is None) != (self.away_score is None):
            raise ValueError("home_score and away_score must both be set or both be empty")
        check_added_time(self.minute, self.added_time)
        return self


class PlayerRating(DomainModel):
    """A player's rating in one match, from one source."""

    match_id: InternalId
    team_id: InternalId
    player_name: PlayerName
    rating: float = Field(ge=RATING_RANGE[0], le=RATING_RANGE[1], allow_inf_nan=False)
    source: Source
    updated_at: UtcDatetime


class LineupEntry(DomainModel):
    """One player in a team's lineup for one match: starting 11 or bench.

    Shirt number and position are optional because no source has been checked yet.
    """

    match_id: InternalId
    team_id: InternalId
    player_name: PlayerName
    role: LineupRole
    shirt_number: int | None = Field(default=None, ge=1)
    position: NonEmptyStr | None = None
    source: Source
    updated_at: UtcDatetime
