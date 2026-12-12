"""365Scores game minute (A17a step 3): the raw clock values of a game -> a minute and added time.

A small pure function, `read_game_minute`, and one immutable result, `Scores365Minute`. No I/O,
no clock, no logging, no global state. The input is the two raw values a game entry has for its
clock, exactly as the A17 readers return them (`game_time` and `game_time_display` of
`RawGameEntry` and `RawGameDetailGame`). Nothing is trimmed or guessed.

WHAT THE SAMPLES SHOW (observed in samples: every game object of the 15 files in
tests/fixtures/scores365; counts and examples are in docs/BUILD_LOG.md, "A17a step 3"):
- `gameTime` is a number written with a decimal point (`19.0`, `70.0`), and `gameTimeDisplay` is
  the same number as text with a tick (`"19'"`, `"70'"`). They agree in every live game.
- Live, 1st half: `19.0` / `"19'"` (the game data sample, 4741992), `12.0`, `26.0` (day list).
- Live, 2nd half: `70.0` / `"70'"` and `71.0` / `"71'"` (the 2026-11-29 day list; no game data
  sample is in the 2nd half).
- Half time: `45.0` / `"45'"` (3 games of the 2026-11-29 day list).
- Finished: `90.0` with an EMPTY display (63 games), `125.0` to `128.0` after penalties, empty
  display; one suggestions entry of a finished game has neither key. Not started and cancelled:
  `-1.0` with an empty display.
- Added time of the game clock: NOT OBSERVED. No sample is in added time. The EVENTS have a
  separate `addedTime` whole number next to `gameTime`, but that is the event's time, not the
  clock of the game, and this function does not read it.
- Extra time and a penalty shoot-out in progress: NOT OBSERVED.

THE RULE. The minute is `game_time`: it must be a number that is a whole number (`19.0` is 19,
`19.5` is not read), not negative (`-1.0` is the source's "no time" mark, never a minute). The
display is only a cross-check: when it is there and not empty it must be exactly the minute and a
tick (`19'`); any other text, for example one with a plus sign, is NOT a form a sample shows, so it
is not read and raises (no added-time format is invented). A missing or empty display is accepted.
`added_time` is therefore always None for now; the field exists so the live state record can
carry it once a sample shows how the source writes it.

The function does not know the status. WHEN a minute is wanted (only for a live game) is decided
by `parse_scores365_live_state`.

WHEN IT RAISES. `Scores365MinuteError` (a `SourceFormatError`) names the entry's position and
step; the message never holds a value or the display text.
"""

import math
import re
from dataclasses import dataclass
from typing import Final

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError

# Observed in samples: the one form of a display text, ASCII digits and the tick.
# At most four digits and no leading zero, so a long digit text is "not the form" and never a
# huge number.
_DISPLAY: Final = re.compile(r"(0|[1-9][0-9]{0,3})'")


@dataclass(frozen=True, slots=True)
class Scores365Minute:
    """A minute of play and the optional added-time part (the 2 in 45+2)."""

    minute: int
    added_time: int | None = None


class Scores365MinuteError(SourceFormatError, ValueError):
    """The clock of one game could not be read. `position` is the entry's position; the text
    never holds the clock values."""

    def __init__(self, source: Source, message: str, position: int) -> None:
        super().__init__(source, message)
        # Passing every value keeps the error picklable and copyable.
        self.args = (source, message, position)
        self.position = position


def _error(position: int, what: str) -> Scores365MinuteError:
    message = f"the clock of entry {position} {what}"
    return Scores365MinuteError(Source.SCORES365, message, position)


def read_game_minute(
    game_time: int | float | None, game_time_display: str | None, position: int
) -> Scores365Minute:
    """The minute of entry number `position` from its raw `gameTime` and `gameTimeDisplay`. Pure.

    Raises `Scores365MinuteError` for a missing or non-numeric time, a time that is not whole
    or is negative, and a display text that is not the minute and a tick. Never guesses.
    """
    if game_time is None or isinstance(game_time, bool):
        raise _error(position, "is missing or not a number")
    if isinstance(game_time, float) and not math.isfinite(game_time):
        raise _error(position, "is not a finite number")
    minute = int(game_time)
    if minute != game_time:
        raise _error(position, "is not a whole number of minutes")
    if minute < 0:
        raise _error(position, "is negative, which is not a minute of play")
    if game_time_display:
        found = _DISPLAY.fullmatch(game_time_display)
        if found is None or int(found.group(1)) != minute:
            raise _error(position, "has a display text that is not the minute seen in the samples")
    return Scores365Minute(minute=minute)
