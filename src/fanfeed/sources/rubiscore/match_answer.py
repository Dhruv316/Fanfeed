"""Rubiscore match data answer helpers (A15 step 2): the shared, format-only part.

The match data request (see `match_config.py`) answers with one JSON document that holds the
whole match model: identity, teams, events, lineups, statistics and the player ratings. This
module knows the FORMAT of that document and nothing about ratings: it decodes the body, finds
the `data.match` object and tells which team id is the home side and which the away side. The
ratings reader (`ratings_reader.py`) is built on it, and a later lineups or events reader can use
it too. Pure: no I/O, no network, no clock, no logging. Nothing is mapped, converted or trimmed.

WHAT THE SAMPLE LOOKS LIKE (observed in samples: `match_detail_live_20261129-164103.json`, see
docs/BUILD_LOG.md, "What the Rubiscore samples show"). One JSON object, written on one line, no
BOM:

    {"ok": true,
     "data": {"match": {"eventId": 10000167312, "status": "live", ...,
                        "home": {"code": "ARSE", "name": "Arsenal", ..., "teamId": 44, ...},
                        "away": {"code": "MANC", "name": "Manchester City", ..., "teamId": 66, ...},
                        "playerStats": [...], "lineups": {...}, "events": [...], ...},
              "tabs": ..., "breadcrumb": ..., "seo": ...}}

`data.match` has 49 keys in the sample. The same model also sits inside the page's Next.js "RSC"
payload (`match_detail_live_20261129-164002.txt`, `text/x-component`), but that is NOT JSON text
and is NOT read here: the configured request is the JSON endpoint.

WHEN IT RAISES
`SourceFormatError` (through `changed_format`, so the text never holds the body or a piece of
it) only when the overall structure is not recognised: the body is not JSON text (or is nested
too deeply to read), the top level is not an object, or there is no `data.match` object. The
`ok` flag is NOT looked at: only `ok: true` was ever observed (UNVERIFIED what an error answer
looks like). Anything finer is NOT judged here (A15b).
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import changed_format

# Observed in samples: the keys on the way from the top of the answer to the match model.
DATA_KEY: Final = "data"
MATCH_KEY: Final = "match"
HOME_KEY: Final = "home"
AWAY_KEY: Final = "away"
TEAM_ID_KEY: Final = "teamId"

# Observed in samples: the words the sample itself uses for the two sides (`events[].side`,
# `motm.side` and `highlights.topRated.side` are `home` or `away`), and the keys `home` and
# `away` of `data.match`. Kept as the sample writes them: lower case text.
SIDE_HOME: Final = "home"
SIDE_AWAY: Final = "away"


def mapping_of(value: object) -> Mapping[str, object] | None:
    """The value if it is a JSON object, else None."""
    return value if isinstance(value, dict) else None


def list_of(value: object) -> list[object] | None:
    """The value if it is a JSON list, else None."""
    return value if isinstance(value, list) else None


def whole_number_of(values: Mapping[str, object], key: str) -> int | None:
    """The value of `key` if it is a whole JSON number (`10`, `0`), else None.

    `true` and `false` are not numbers here (Python counts a bool as an int, JSON does not).
    """
    value = values.get(key)
    if isinstance(value, bool):
        return None
    return value if isinstance(value, int) else None


def number_of(values: Mapping[str, object], key: str) -> int | float | None:
    """The value of `key` if it is a JSON number, else None. The number is kept as it is read.

    `0` stays the integer 0 and `6.5` stays the float 6.5: nothing is rounded or converted.
    `true` and `false` are not numbers here.
    """
    value = values.get(key)
    if isinstance(value, bool):
        return None
    return value if isinstance(value, int | float) else None


def decode_answer(raw: RawResponse) -> object:
    """The JSON value of the body. Raises `SourceFormatError` when it is not JSON text.

    One decode of the body, no other copy. A body that is not valid UTF-8, not valid JSON, empty
    or nested too deeply is an unrecognised format.
    """
    parsed: object = None
    problem: str | None = None
    try:
        parsed = json.loads(raw.body)
    except RecursionError:
        problem = "the answer is nested too deeply to read"
    except ValueError:  # JSONDecodeError and UnicodeDecodeError: both hold part of the body
        problem = "the answer is not valid JSON text"
    if problem is not None:
        # Raised OUTSIDE the `except` blocks: inside them, the decode error (which holds the body)
        # would stay reachable as `__context__` of our error, even with `from None`.
        raise changed_format(raw.source, problem)
    return parsed


def match_of_answer(raw: RawResponse, answer: object) -> Mapping[str, object]:
    """The `data.match` object of an answer that was already decoded (a reference, not a copy).

    Added in A15b step 1 so that a parser can decode the body ONCE and still use this check.
    Raises `SourceFormatError` when the structure is not recognised (see the module text).
    """
    top = mapping_of(answer)
    if top is None:
        raise changed_format(raw.source, "the answer is not a JSON object")
    data = mapping_of(top.get(DATA_KEY))
    if data is None:
        raise changed_format(raw.source, "the answer has no data object")
    match = mapping_of(data.get(MATCH_KEY))
    if match is None:
        raise changed_format(raw.source, "the answer has no data.match object")
    return match


def read_match(raw: RawResponse) -> Mapping[str, object]:
    """The `data.match` object of the answer (a reference into the decoded answer, not a copy).

    Raises `SourceFormatError` only when the overall structure is not recognised (see the module
    text). The decoded answer stays alive for as long as the caller holds the returned object.
    """
    return match_of_answer(raw, decode_answer(raw))


@dataclass(frozen=True, slots=True)
class MatchTeamIds:
    """The two team ids of the match, exactly as the sample has them.

    Observed in samples: `data.match.home.teamId` (44, Arsenal) and `data.match.away.teamId`
    (66, Manchester City), whole numbers. None when the key is missing or is not a whole number.
    """

    home: int | None
    away: int | None

    def side_of(self, team_id: int | None) -> str | None:
        """`home` or `away` (the sample's words) when `team_id` is the id of exactly one side.

        None when the id is missing, equals neither side, or both sides have the same id (the
        side cannot be told then). Nothing is guessed.
        """
        if team_id is None:
            return None
        is_home = team_id == self.home
        is_away = team_id == self.away
        if is_home == is_away:
            return None
        return SIDE_HOME if is_home else SIDE_AWAY


def read_team_ids(match: Mapping[str, object]) -> MatchTeamIds:
    """The home and away team ids of a `data.match` object (None for a missing id)."""
    home = mapping_of(match.get(HOME_KEY)) or {}
    away = mapping_of(match.get(AWAY_KEY)) or {}
    return MatchTeamIds(
        home=whole_number_of(home, TEAM_ID_KEY), away=whole_number_of(away, TEAM_ID_KEY)
    )
