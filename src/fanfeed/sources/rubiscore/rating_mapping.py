"""Rubiscore rating mapping decisions (A15a step 1): small pure functions, all in one place.

Each function turns ONE value of a raw rating entry (see `ratings_reader.py`) into the value that
the A06b rating record holds. No I/O, no clock, no logging, no network. Nothing here builds a
record or parses an answer: that is step 2. Every decision below says what the real samples show
(observed in samples: `match_detail_live_20261129-164103.json` and
`match_detail_live_20261129-164002.txt`, the two answers that hold ratings, both about 10 minutes
into Arsenal v Manchester City; see docs/BUILD_LOG.md, "A15a step 1").

THE RATING VALUE. `playerStats[].rating` is a JSON number. The 22 rated players have floats with
1 or 2 decimals (6.9, 5.89, 6.46); the 18 players who have not played have the integer `0`. The
value becomes our rating number as it is: `float(value)`, no rounding and no rescaling. The
samples do NOT show the scale (UNVERIFIED), so nothing is rescaled and the domain `RATING_RANGE`
is only the guard: a rating outside it raises. A whole number other than 0 (for example `7`) was
never seen in a sample; it would become `7.0`.

UNRATED. The only form of "no rating" that the samples show in `playerStats` is the number `0`
(always together with `minutes` 0, always a substitute who did not play). It is reported as
`NOT_RATED`, never as a rating of 0. `NOT_RATED` is not a number. UNVERIFIED: a `0` for a player
with minutes above 0 (not in any sample; the rule looks at the rating only), and every other form
(missing key, `null`, a starter not yet rated): none is in `playerStats` of a sample. The reader
gives None for a missing key, a `null` and a value of another type alike, and a None is NOT
reported as unrated: it raises, because the unobserved forms must not be guessed (A15b decides).

THE TEAM. `playerStats` has no side; the reader works it out as the sample's own words `home` or
`away` (or None). The team name is a PARAMETER (the caller passes `data.match.home.name` and
`away.name`, observed in samples as "Arsenal" and "Manchester City"), returned exactly as given.

THE PLAYER. `playerStats` has the source's own `playerId` (a whole number, 40 of 40) and nothing
else about the player. The name, the shirt number and the position are only in `lineups` (`name`,
`num`, `pos`, observed: text, whole number 1 to 82, one of G, D, M, F) and join to `playerStats` by
`playerId` for only 31 of 40 players. The three functions for them take a value that the caller
found there and keep it exactly: no trimming and no change of case ("allan" stays "allan"). Where
a source writes "no value" the samples show: `motm` has `num` 0 and `pos` "" for a player whose
lineup entry has `num` 20 and `pos` "M". So a 0 shirt number and an empty position mean "not given"
and become None. How the caller finds the lineup entry is NOT decided here (step 2).

WHEN IT RAISES. `SourceFormatError` through `changed_format`. The message names the POSITION of
the entry and what kind of problem it is, never the value. A blank team name for the chosen side
is a programming error of the caller and raises `ValueError`, as in the Flashscore mapping.
"""

import math
from enum import Enum
from typing import Final

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.domain.models import RATING_RANGE
from fanfeed.sources.parsing import changed_format
from fanfeed.sources.rubiscore.match_answer import SIDE_AWAY, SIDE_HOME

# Observed in samples: the value of `playerStats[].rating` of a player who has not played.
UNRATED_VALUE: Final = 0


class NotRated(Enum):
    """The answer of the rating mapping for a player who has no rating. It is not a number."""

    NOT_RATED = "not_rated"


NOT_RATED: Final = NotRated.NOT_RATED


def _problem(position: int, what: str) -> SourceFormatError:
    """The error for the entry at `position`. `what` never holds a value of the answer."""
    return changed_format(Source.RUBISCORE, f"rating entry at position {position}: {what}")


def map_rating_value(value: object, position: int) -> float | NotRated:
    """Our rating number for the raw rating of the entry at `position`, or `NOT_RATED`.

    The number `0` is `NOT_RATED`. Any other number inside `RATING_RANGE` is returned as a float
    exactly as it is (no rounding, no rescaling). Raises `SourceFormatError` for None, a value
    that is not a finite number (text, a bool, a list, NaN, infinity) and a number outside the
    range, naming the position and never the value.
    """
    if value is None:
        raise _problem(position, "the rating is missing or is not a number")
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise _problem(position, "the rating is not a number")
    if isinstance(value, float) and not math.isfinite(value):
        raise _problem(position, "the rating is not a finite number")
    if value == UNRATED_VALUE:
        return NOT_RATED
    lowest, highest = RATING_RANGE
    if value < lowest or value > highest:
        raise _problem(position, "the rating is outside the rating scale")
    return float(value)


def resolve_team_name(
    side: str | None, position: int, home_team_name: str, away_team_name: str
) -> str:
    """The team name for the side of the entry at `position`. Pure.

    `home` gives `home_team_name` and `away` gives `away_team_name`, both exactly as passed. The
    side is compared exactly (no trimming, no change of case). Raises `SourceFormatError`, naming
    the position and not the side, for any other side or None.
    """
    if side == SIDE_HOME:
        name = home_team_name
    elif side == SIDE_AWAY:
        name = away_team_name
    else:
        raise _problem(position, "the team side is not home or away")
    if not name.strip():
        raise ValueError("the team name for this side is empty")
    return name


def map_player_name(value: object, position: int) -> str:
    """The player name exactly as the source writes it (no trimming, no change of case).

    Raises `SourceFormatError` when the value is not text or is empty or only spaces.
    """
    if not isinstance(value, str) or not value.strip():
        raise _problem(position, "the player name is missing or is not text")
    return value


def map_shirt_number(value: object, position: int) -> int | None:
    """The shirt number: a whole number of 1 or more as it is, None when the source gives none.

    None and `0` (what `motm` writes for a number it does not give) mean "not given". Raises
    `SourceFormatError` for a bool, a text, a decimal or a negative number.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise _problem(position, "the shirt number is not a whole number")
    return value or None


def map_position(value: object, position: int) -> str | None:
    """The playing position text exactly as written (G, D, M or F in the samples), or None.

    None and the empty text (what `motm` writes for a position it does not give) mean "not
    given". Raises `SourceFormatError` for a value that is not text or is only spaces.
    """
    if value is None:
        return None
    if not isinstance(value, str) or (value and not value.strip()):
        raise _problem(position, "the player position is not text")
    return value or None


def map_source_player_id(player_id: object, position: int) -> str:
    """The source's own player id as text (the record keeps source ids as text).

    Observed in samples: a whole number of 1 or more (774583, 10000275432). Raises
    `SourceFormatError` for anything else, naming the position and never the value.
    """
    if isinstance(player_id, bool) or not isinstance(player_id, int) or player_id < 1:
        raise _problem(position, "the player id is not a positive whole number")
    return str(player_id)
