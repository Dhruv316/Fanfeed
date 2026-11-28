"""Domain layer: enums, models and typed errors. Imports nothing from sources, db or api."""

from fanfeed.domain.enums import CardColour, EventStatus, EventType, LineupRole, MatchStatus, Source
from fanfeed.domain.errors import (
    FanFeedError,
    SourceBlockedError,
    SourceEmptyResultError,
    SourceError,
    SourceFormatError,
    SourceTimeoutError,
)
from fanfeed.domain.events import (
    CardEvent,
    GoalEvent,
    MatchEvent,
    SubstitutionEvent,
    parse_match_event,
)
from fanfeed.domain.models import RATING_RANGE, League, LineupEntry, Match, PlayerRating, Team

__all__ = [
    "RATING_RANGE",
    "CardColour",
    "CardEvent",
    "EventStatus",
    "EventType",
    "FanFeedError",
    "GoalEvent",
    "League",
    "LineupEntry",
    "LineupRole",
    "Match",
    "MatchEvent",
    "MatchStatus",
    "PlayerRating",
    "Source",
    "SourceBlockedError",
    "SourceEmptyResultError",
    "SourceError",
    "SourceFormatError",
    "SourceTimeoutError",
    "SubstitutionEvent",
    "Team",
    "parse_match_event",
]
