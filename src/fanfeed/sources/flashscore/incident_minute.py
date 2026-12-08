"""Flashscore incident minute parsing (A13b step 1): the minute text -> minute and added time.

A pure function from the text of `RawIncidentEntry.minute` to a typed, immutable result. No I/O,
no clock, no logging. The text is read exactly as the sample writes it: no trimming, no change
of case, nothing guessed.

WHAT THE SAMPLES SHOW (observed in samples: the 42 incidents of
`lineups_finished_20261207-105333.json` and `match_detail_live_20261129-164504.json`, and the 4
incidents of the live update `match_detail_live_20261129-164505-2.json`). Two forms, both ending
in the tick `'` (the raw file writes it as the JSON escape `\\u0027`):
- plain: `6'`, `12'`, `56'`, `87'` (1 or 2 digits seen);
- with added time: `90+5'`, `90+9'` (second-half added time, one digit seen).
NOT in any sample: added time of the first half (`45+2'`), extra time, a shoot-out, a text
without the tick, a text with spaces. The same two forms are accepted for them (digits, a
plus, digits, the tick), but that is UNVERIFIED. Nothing else is accepted: a text that is not
one of the two forms raises. At most 3 digits for the minute and 2 for the added time (a
guess that keeps absurd numbers out; UNVERIFIED). Added time must be at least 1, as the A06b
record says (`AddedTime` is `ge=1`), so `45+0'` raises.

WHEN IT RAISES
`SourceFormatError` through `changed_format` when the text is missing (None) or cannot be read.
The message names the entry's POSITION and what was wrong, never the text itself.
"""

import re
from dataclasses import dataclass
from typing import Final

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.parsing import changed_format

_MINUTE_PATTERN: Final = re.compile(r"([0-9]{1,3})(?:\+([0-9]{1,2}))?'")


@dataclass(frozen=True, slots=True)
class ParsedMinute:
    """The minute (the 45 of `45+2'`) and the added time (the 2), or None without added time."""

    minute: int
    added_time: int | None

    def __post_init__(self) -> None:
        if self.minute < 0:
            raise ValueError("minute cannot be negative")
        if self.added_time is not None and self.added_time < 1:
            raise ValueError("added_time must be at least 1")


def _unreadable(position: int, problem: str) -> SourceFormatError:
    return changed_format(Source.FLASHSCORE, f"incident entry at position {position}: {problem}")


def parse_incident_minute(text: str | None, position: int) -> ParsedMinute:
    """Read the minute text of the incident entry at `position`. Pure.

    Raises `SourceFormatError` when the text is None or is not one of the two forms in the module
    text. The error names the position and never holds the text.
    """
    if text is None:
        raise _unreadable(position, "the minute text is missing")
    found = _MINUTE_PATTERN.fullmatch(text)
    if found is None:
        raise _unreadable(position, "the minute text is not in a known format")
    minute = int(found.group(1))
    added = found.group(2)
    if added is None:
        return ParsedMinute(minute=minute, added_time=None)
    if int(added) < 1:
        raise _unreadable(position, "the added time of the minute text is not at least 1")
    return ParsedMinute(minute=minute, added_time=int(added))
