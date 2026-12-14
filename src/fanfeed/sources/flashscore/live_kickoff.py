"""Flashscore day feed kickoff (A10a step 1): the raw kickoff text -> a UTC-aware datetime.

The day feed's kickoff (`AD` of a raw day-feed entry, text) is a Unix timestamp in seconds, the
same form and zone as the kickoff of the A07 fixtures feed (observed in samples: all 953 values of
both day feeds are exactly 10 digits, and the same match has the same value in the fixtures
feed, see docs/BUILD_LOG.md "Flashscore day feed: where the fields sit" and "A10a step 1"). So the
conversion is the A07 `kickoff_to_utc`, IMPORTED here and not copied. This module only adds what
the A10a task asks for and A07 did not have: the error names the entry's position and never the
value.

Pure: no I/O, no clock, no zone database. The input is UTC, so a clock change cannot move it.

The A06b `LiveStateRecord` has NO kickoff field, so nothing in this build puts the result into a
record; the function exists for the kickoff cross-check of A10a step 3.
"""

from datetime import datetime

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.flashscore.kickoff import KickoffValueError, kickoff_to_utc
from fanfeed.sources.parsing import changed_format


def day_feed_kickoff_to_utc(raw_kickoff: str | None, position: int) -> datetime:
    """Convert the raw kickoff text of entry number `position` to a UTC-aware datetime. Pure.

    Raises `SourceFormatError` (never returns a guess) when `kickoff_to_utc` refuses the value:
    None, empty, not text, negative, not exactly 10 digits, at or after 2100-01-01 UTC. The
    message holds the position and the short reason word, never the value, and the refusal of
    `kickoff_to_utc` (whose message shows the value) is not chained.
    """
    reason: str | None = None
    converted: datetime | None = None
    try:
        converted = kickoff_to_utc(raw_kickoff)
    except KickoffValueError as error:
        reason = error.reason
    # Raised OUTSIDE the `except` block, so the value-showing error is not `__context__`.
    if converted is None:
        raise _problem(position, reason or "unknown")
    return converted


def _problem(position: int, reason: str) -> SourceFormatError:
    return changed_format(
        Source.FLASHSCORE, f"the kickoff of entry {position} is not usable ({reason})"
    )
