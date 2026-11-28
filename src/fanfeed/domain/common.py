"""Shared base model, field types and small checks for the domain models."""

from datetime import UTC, datetime
from typing import Annotated

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    StringConstraints,
)


class DomainModel(BaseModel):
    """Base for every domain model: immutable, and unknown fields are an error."""

    model_config = ConfigDict(frozen=True, extra="forbid")


def _reject_number(value: object) -> object:
    # Pydantic would read a bare number as a unix timestamp. We never want to guess that.
    if isinstance(value, int | float):
        raise ValueError("a datetime must be a datetime object or an ISO 8601 string")
    return value


def _to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


# A timezone-aware datetime, always stored in UTC. A naive datetime is rejected.
UtcDatetime = Annotated[AwareDatetime, BeforeValidator(_reject_number), AfterValidator(_to_utc)]

# Text with surrounding whitespace removed. An empty string is rejected, so "" never
# means "missing".
NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

# Opaque internal id. The real format is decided in A04 (database).
InternalId = NonEmptyStr

# Player names are plain text. Matching them across sources is A16.
PlayerName = NonEmptyStr


def check_added_time(minute: int | None, added_time: int | None) -> None:
    """Added time (the 2 in 45+2) only makes sense next to a minute."""
    if added_time is not None and minute is None:
        raise ValueError("added_time needs a minute")


def same_name(first: str, second: str) -> bool:
    """True if two player names are the same ignoring case."""
    return first.casefold() == second.casefold()
