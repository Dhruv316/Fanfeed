"""365Scores kickoff conversion (A17a step 1): the raw `startTime` text -> a UTC-aware datetime.

The raw kickoff of a game entry (`start_time` of `RawGameEntry` and `RawGameDetailGame`, kept as
text by the readers) looks like `2026-12-07T01:30:00+05:30`: date, `T`, time to the second, and an
explicit offset. Observed in samples: all 109 games of both day lists, the game data of both
games and every game of the other answers have exactly this form, with the offset `+05:30`.

THE TIME ZONE. The value carries its own offset, so the conversion READS the offset from the value.
No zone is assumed and no zone database is used: `+05:30` is not written in this module. The
evidence that the offset is right (the time of day is Asia/Calcutta local time, the zone of the
request) is in docs/BUILD_LOG.md, "Kickoff time evidence": three games equal the true-UTC epoch of
the same game in the Flashscore fixtures feed, and the game clock of the live sample agrees.
Because the offset is fixed in the value, a clock change (the missing spring hour, the repeated
autumn hour) cannot change the result.

WARNING, observed in samples: the `/web/game/stats/` answers (statistics, out of scope here) give
a `startTime` for the same game that is 5 h 30 min EARLIER than the day list and the game data
(the same wall clock as UTC, but still labelled `+05:30`). Their label cannot be trusted, so
this function must only be fed the `startTime` of a day list or of the game data. Why the
statistics differ is UNVERIFIED.

A value that is missing, not text, not exactly in the observed form, or not a real date and time
raises `SourceFormatError` through `changed_format`. The message names the entry's position and
never holds the value.
"""

import re
from datetime import UTC, datetime, timedelta, timezone
from typing import Final

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.parsing import changed_format

# Observed in samples: the one form of every `startTime`. ASCII digits only, no fraction, no `Z`.
_FORM: Final = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})([+-])([0-9]{2}):([0-9]{2})"
)
_FORM_SHOWN: Final = "YYYY-MM-DDTHH:MM:SS+HH:MM"


def _problem(position: int, what: str) -> SourceFormatError:
    return changed_format(Source.SCORES365, f"the kickoff of entry {position} {what}")


def start_time_to_utc(raw_kickoff: str | None, position: int) -> datetime:
    """Convert the raw `startTime` text of entry number `position` to a UTC-aware datetime. Pure.

    Raises `SourceFormatError` (never returns a guess) for None, a value that is not text, any
    other form than the observed one, an offset of 24 hours or more, and a date or time that does
    not exist. The text of the value is never put into the message.
    """
    if raw_kickoff is None:
        raise _problem(position, "is missing")
    if not isinstance(raw_kickoff, str):
        raise _problem(position, "is not text")
    found = _FORM.fullmatch(raw_kickoff)
    if found is None:
        raise _problem(position, f"is not in the form {_FORM_SHOWN} seen in the samples")
    year, month, day, hour, minute, second, sign, offset_hours, offset_minutes = found.groups()
    if int(offset_hours) > 23 or int(offset_minutes) > 59:
        raise _problem(position, "has an offset that is not a real UTC offset")
    offset = timedelta(hours=int(offset_hours), minutes=int(offset_minutes))
    converted: datetime | None = None
    try:
        local = datetime(
            int(year),
            int(month),
            int(day),
            int(hour),
            int(minute),
            int(second),
            tzinfo=timezone(-offset if sign == "-" else offset),
        )
        converted = local.astimezone(UTC)
    except (ValueError, OverflowError):
        converted = None
    # Raised OUTSIDE the `except` block, so no other error stays reachable as `__context__`.
    if converted is None:
        raise _problem(position, "is not a real date and time")
    return converted
