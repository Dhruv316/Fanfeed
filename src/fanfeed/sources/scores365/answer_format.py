"""365Scores answer helpers (A17 step 3): the shared, format-only part of the raw readers.

Every `webws.365scores.com` answer in the samples is ONE JSON object, written on one line, no
BOM (observed in samples: all 14 `webws` files in tests/fixtures/scores365/). This module knows
that format and nothing about games: it decodes the body, checks that the top level is an object,
reads the three values every such answer starts with, and gives small typed getters. The games
list reader (`games_reader.py`) is built on it, and the game detail reader of step 4 can reuse
it. Pure: no I/O, no network, no clock, no logging. Nothing is mapped, converted or trimmed.

THE THREE TOP-LEVEL VALUES (observed in samples: first three keys of both day lists, the standings,
the game data and the statistics answers; the bets teaser has none of them, see docs/BUILD_LOG.md,
"Delta mechanism"):

    {"lastUpdateId":5843455760,"requestedUpdateId":-1,"ttl":5,"summary":{},"sports":[...],...}

All three are whole numbers in the samples. A key that is missing, or has another type, gives
None here (never 0, never a guess). What they mean for polling is UNVERIFIED (no sample was
requested with a `lastUpdateId`).

WHEN IT RAISES
`SourceFormatError` (through `changed_format`, so the text never holds the body or a piece of it)
only when the body is not JSON text (or is nested too deeply to read), or its top level is not an
object. Anything finer is not judged here (A17c).
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import changed_format

# Observed in samples: the first three keys of the answers listed in the module text.
LAST_UPDATE_ID_KEY: Final = "lastUpdateId"
REQUESTED_UPDATE_ID_KEY: Final = "requestedUpdateId"
TTL_KEY: Final = "ttl"


def mapping_of(value: object) -> Mapping[str, object] | None:
    """The value if it is a JSON object, else None."""
    return value if isinstance(value, dict) else None


def list_of(value: object) -> list[object] | None:
    """The value if it is a JSON list, else None."""
    return value if isinstance(value, list) else None


def text_of(values: Mapping[str, object], key: str) -> str | None:
    """The value of `key` if it is JSON text, else None. The text is kept as it is (not trimmed)."""
    value = values.get(key)
    return value if isinstance(value, str) else None


def flag_of(values: Mapping[str, object], key: str) -> bool | None:
    """The value of `key` if it is `true` or `false`, else None."""
    value = values.get(key)
    return value if isinstance(value, bool) else None


def whole_number_of(values: Mapping[str, object], key: str) -> int | None:
    """The value of `key` if it is a whole JSON number (`7`, `-1`), else None.

    `true` and `false` are not numbers here (Python counts a bool as an int, JSON does not), and
    `5.0` is not a whole number here: the file wrote a decimal point, so it is kept as a float.
    """
    value = values.get(key)
    if isinstance(value, bool):
        return None
    return value if isinstance(value, int) else None


def number_of(values: Mapping[str, object], key: str) -> int | float | None:
    """The value of `key` if it is a JSON number, else None. The number is kept as it is read.

    `-1` stays the integer -1 and `5.0` stays the float 5.0: nothing is rounded or converted.
    `true` and `false` are not numbers here.
    """
    value = values.get(key)
    if isinstance(value, bool):
        return None
    return value if isinstance(value, int | float) else None


def decode_answer(raw: RawResponse) -> Mapping[str, object]:
    """The top-level JSON object of the body. Raises `SourceFormatError` when it is not one.

    One decode of the body, no other copy. A body that is not valid UTF-8, not valid JSON, empty,
    nested too deeply, or whose top level is not an object is an unrecognised format.
    """
    parsed: object = None
    problem: str | None = None
    try:
        parsed = json.loads(raw.body)
    except RecursionError:
        problem = "the answer is nested too deeply to read"
    except ValueError:  # JSONDecodeError and UnicodeDecodeError: both hold part of the body
        problem = "the answer is not valid JSON text"
    top = mapping_of(parsed)
    if problem is None and top is None:
        problem = "the answer is not a JSON object"
    if problem is not None or top is None:
        # Raised OUTSIDE the `except` blocks: inside them, the decode error (which holds the body)
        # would stay reachable as `__context__` of our error, even with `from None`.
        raise changed_format(raw.source, problem or "the answer is not a JSON object")
    return top


@dataclass(frozen=True, slots=True)
class AnswerHeader:
    """The three top-level values of an answer, exactly as the sample has them.

    Observed in samples: `lastUpdateId` (e.g. 5843455760), `requestedUpdateId` (-1 in every
    sample) and `ttl` (seconds: 5, 10, 300 or 600 in the samples). None means the key was
    missing or was not a whole number.
    """

    last_update_id: int | None
    requested_update_id: int | None
    ttl: int | None


def read_header(top: Mapping[str, object]) -> AnswerHeader:
    """The three top-level values of an answer that was already decoded."""
    return AnswerHeader(
        last_update_id=whole_number_of(top, LAST_UPDATE_ID_KEY),
        requested_update_id=whole_number_of(top, REQUESTED_UPDATE_ID_KEY),
        ttl=whole_number_of(top, TTL_KEY),
    )
