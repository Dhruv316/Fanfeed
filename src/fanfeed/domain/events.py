"""Match events as a union of three models, one per event type.

Design: `GoalEvent`, `CardEvent` and `SubstitutionEvent` each carry only the fields that make
sense for them, and every model forbids unknown fields. A goal cannot have a card colour, a card
cannot have an assist, and a substitution must have both a player on and a player off. The `type`
field is the discriminator, so `parse_match_event` picks the right model from plain data.

This step defines the dedupe key FIELD only. How the key is computed belongs to A14.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, TypeAdapter, model_validator

from fanfeed.domain.common import (
    DomainModel,
    InternalId,
    NonEmptyStr,
    PlayerName,
    UtcDatetime,
    check_added_time,
    same_name,
)
from fanfeed.domain.enums import CardColour, EventStatus, EventType, Source


class _EventBase(DomainModel):
    """Fields every event has."""

    match_id: InternalId
    minute: int = Field(ge=0)
    added_time: int | None = Field(default=None, ge=1)
    team_id: InternalId
    status: EventStatus = EventStatus.VALID
    source: Source
    dedupe_key: NonEmptyStr
    updated_at: UtcDatetime

    @model_validator(mode="after")
    def _check_clock(self) -> Self:
        check_added_time(self.minute, self.added_time)
        return self


class GoalEvent(_EventBase):
    """A goal. The assist is optional because a source may not give it (365Scores has none)."""

    type: Literal[EventType.GOAL] = EventType.GOAL
    player_name: PlayerName
    assist_player_name: PlayerName | None = None

    @model_validator(mode="after")
    def _check_assist(self) -> Self:
        assist = self.assist_player_name
        if assist is not None and same_name(self.player_name, assist):
            raise ValueError("a player cannot assist their own goal")
        return self


class CardEvent(_EventBase):
    """A yellow or red card."""

    type: Literal[EventType.CARD] = EventType.CARD
    player_name: PlayerName
    colour: CardColour


class SubstitutionEvent(_EventBase):
    """A player coming on and a player going off."""

    type: Literal[EventType.SUBSTITUTION] = EventType.SUBSTITUTION
    player_on_name: PlayerName
    player_off_name: PlayerName

    @model_validator(mode="after")
    def _check_players(self) -> Self:
        if same_name(self.player_on_name, self.player_off_name):
            raise ValueError("player_on_name and player_off_name must be different players")
        return self


MatchEvent = GoalEvent | CardEvent | SubstitutionEvent

_EVENT_ADAPTER: TypeAdapter[MatchEvent] = TypeAdapter(
    Annotated[MatchEvent, Field(discriminator="type")]
)


def parse_match_event(data: object) -> MatchEvent:
    """Build the right event model from plain data (a dict with a `type` key) or an event.

    Raises `pydantic.ValidationError` if the type is missing or unknown, or if the fields do not
    fit that type.
    """
    return _EVENT_ADAPTER.validate_python(data)
