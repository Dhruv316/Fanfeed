"""Flashscore day feed scores (A10a step 1): the raw score texts -> home and away goals.

One pure function, `goals_from_raw_scores`. No I/O, no clock, no logging. The inputs are the raw
home and away score values of a raw day-feed entry exactly as the A10 reader returns them: text
such as "4", or None when the key was not in the record.

WHAT THE SAMPLES SHOW (observed in samples, see docs/BUILD_LOG.md, "A10a step 1: status table,
scores, minute, kickoff"). The current or final score is the pair of keys `AG` (home) and `AH`
(away). In both day feeds every score value is plain digits without sign, space or leading zero
(values 0 to 14); a key is absent, together with its partner, in every not started entry (class
1) and every postponed entry (`AC=4`); every other entry has both. A finished match keeps its
final score. Period scores sit in other keys (`BC`/`BD`: second-half goals; `AT`/`AU`: equal to
`AG`/`AH` except in some extra time and shoot-out entries); this function does not read them and
the record asks only for the totals. What `AG`/`AH` hold after extra time or penalties is
UNVERIFIED (see the BUILD_LOG).

THE RULES
- Both None: the match has no score yet. The result is `(None, None)`. A score of 0 is never
  invented (the A06b record keeps an absent score absent).
- Both text: each must be exactly `0` or a digit string without a leading zero, ASCII digits
  only. Nothing is trimmed. A sign, a space, a decimal point, a leading zero, a thousands
  separator, other digits and the empty text are all refused: no sample shows them, and a score
  is never guessed. A negative number is refused with its own reason.
- One None and one text: refused (the record needs both or neither).
- A value that is not text (a number, for example) is refused: the reader gives text only.
Every refusal is a `SourceFormatError` from `changed_format`, naming the entry's position and the
side, never the value.
"""

from dataclasses import dataclass
from typing import Final

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.parsing import changed_format

# Observed in samples: a score is `0` or digits with no leading zero.
_ASCII_DIGITS: Final = frozenset("0123456789")


@dataclass(frozen=True, slots=True)
class Goals:
    """Home and away goals. Both None means the source gave no score."""

    home: int | None
    away: int | None


def _problem(position: int, side: str, what: str) -> SourceFormatError:
    return changed_format(Source.FLASHSCORE, f"the {side} score of entry {position} {what}")


def _one_score(raw: object, position: int, side: str) -> int:
    if not isinstance(raw, str):
        raise _problem(position, side, "is not text")
    if raw.startswith("-") and raw[1:].isascii() and raw[1:].isdigit():
        raise _problem(position, side, "is negative")
    if not raw or not set(raw) <= _ASCII_DIGITS or (len(raw) > 1 and raw.startswith("0")):
        raise _problem(position, side, "is not a whole number in the form seen in the samples")
    goals: int | None = None
    try:
        goals = int(raw)
    except ValueError:  # a digit string too long for Python's integer conversion limit
        goals = None
    # Raised OUTSIDE the `except` block, so no other error stays reachable as `__context__`.
    if goals is None:
        raise _problem(position, side, "is too large to be a score")
    return goals


def goals_from_raw_scores(raw_home: str | None, raw_away: str | None, position: int) -> Goals:
    """Convert the raw home and away score texts of entry number `position`. Pure.

    Returns `Goals(None, None)` when both are None. Raises `SourceFormatError` (never returns a
    guess) for one missing and one present, a value that is not text, text that is not a whole
    number in the observed form, and a negative number. The message never holds the value.
    """
    if raw_home is None and raw_away is None:
        return Goals(home=None, away=None)
    if raw_home is None:
        raise _problem(position, "home", "is missing while the away score is present")
    if raw_away is None:
        raise _problem(position, "away", "is missing while the home score is present")
    home = _one_score(raw_home, position, "home")
    away = _one_score(raw_away, position, "away")
    return Goals(home=home, away=away)
