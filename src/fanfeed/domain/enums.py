"""Enums shared by the domain models."""

from enum import StrEnum


class MatchStatus(StrEnum):
    """Where a match is in its life.

    PROVISIONAL: this set comes from docs/04_ARCHITECTURE.md and is not based on real samples.
    The final set comes from real samples in A10, and a later step may extend it.
    """

    NOT_STARTED = "not_started"
    LIVE = "live"
    HALF_TIME = "half_time"
    FINISHED = "finished"
    POSTPONED = "postponed"
    CANCELLED = "cancelled"
    ABANDONED = "abandoned"


class Source(StrEnum):
    """The data sources the pipeline reads from."""

    FLASHSCORE = "flashscore"
    RUBISCORE = "rubiscore"
    SCORES365 = "scores365"


class EventType(StrEnum):
    """Kinds of match event."""

    GOAL = "goal"
    CARD = "card"
    SUBSTITUTION = "substitution"


class EventStatus(StrEnum):
    """An event is never deleted. A disallowed goal is marked voided."""

    VALID = "valid"
    VOIDED = "voided"


class CardColour(StrEnum):
    """Card colours. No source has been checked yet, so a second yellow is not modelled."""

    YELLOW = "yellow"
    RED = "red"


class LineupRole(StrEnum):
    """Whether a player starts the match or is on the bench."""

    STARTER = "starter"
    BENCH = "bench"
