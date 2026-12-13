"""Shared hardening of the 365Scores parsers (A17c step 1): the answer check and duplicate ids.

Used by the fixtures parser now; the live state, events and lineups parsers reuse it in steps 2
to 4. Pure: no I/O, no network, no clock, no logging. No message holds body or header text.

`open_answer` IS THE FIRST THING A PARSER DOES. In this order:
1. EMPTY ANSWER (the A06b contract, as the Flashscore and Rubiscore parsers apply it).
   - HTTP 204: `answer_is_empty` decides. Fixtures raises `SourceEmptyResultError`; live state,
     match detail and lineups get None, which means "return a valid empty result".
   - An empty or whitespace body with another status: fixtures raises `SourceFormatError` (the
     A07b rule, which the contract kit demands); the others get None, as the A06b table says.
2. CONTENT TYPE. A `content-type` header whose media type is not `application/json` (or `*+json`)
   raises `SourceFormatError`. A missing header is accepted. All real samples are
   `application/json`.
3. NOT THE EXPECTED JSON raises `SourceFormatError` (`decode_answer`): an HTML or challenge page,
   text, bytes that are not UTF-8, `null`, a list, too deeply nested, and ANY CUT DOCUMENT.
4. UPDATE ANSWER. A `requestedUpdateId` other than -1 raises `SourceFormatError`. Every real
   sample that has the key holds -1 (a full answer to a request without `lastUpdateId`, the only
   request form this project uses). UNVERIFIED: no sample shows what an update (delta) answer
   looks like. A missing key is accepted: step 5 still applies.
5. MISSING DATA. The answer must hold the `games` list or the `game` object the parser needs.
   An error object, `{}`, an unknown-game answer or a delta without that data ends here.
   UNVERIFIED: what the site really returns in these cases; no sample has one.

BLOCKED. A parser never raises `SourceBlockedError`: that verdict belongs to the fetch layer
(`fetch/block_detection.py`), which sees a web page where JSON was asked for. A page that reaches
a parser is a changed format. A block is never worked around (D12).

TRUNCATION. Every `webws` sample is ONE JSON object that ends with its closing brace, so every
proper prefix is invalid JSON and step 3 raises. No plausibility guard is needed.
"""

from collections.abc import Mapping
from typing import Final, Literal

from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import (
    Capability,
    answer_is_empty,
    changed_format,
    is_empty_answer,
)
from fanfeed.sources.scores365.answer_format import (
    REQUESTED_UPDATE_ID_KEY,
    decode_answer,
    list_of,
    mapping_of,
    whole_number_of,
)

RequiredData = Literal["games", "game"]

JSON_MEDIA_TYPE: Final = "application/json"
JSON_SUFFIX: Final = "+json"
# Observed in samples: the `requestedUpdateId` of every answer that has the key.
FULL_ANSWER_UPDATE_ID: Final = -1
# Characters of an id that a warning shows (the same cut as the Flashscore parsers).
SHOWN_CHARS: Final = 30


def check_content_type(raw: RawResponse) -> None:
    """A `content-type` header whose media type is not JSON raises `SourceFormatError`."""
    value = next((v for name, v in raw.headers.items() if name.lower() == "content-type"), None)
    if value is None:
        return
    media = value.split(";", 1)[0].strip().lower()
    if media and media != JSON_MEDIA_TYPE and not media.endswith(JSON_SUFFIX):
        raise changed_format(raw.source, "the content type is not JSON")


def open_answer(
    raw: RawResponse, capability: Capability, required: RequiredData
) -> Mapping[str, object] | None:
    """The decoded top-level object, or None for an empty answer that is a valid empty result.

    `required` names the top-level key the parser needs: `games` (a list) or `game` (an object).
    Raises `SourceEmptyResultError` or `SourceFormatError` (see the module text).
    """
    if is_empty_answer(raw):
        if capability is Capability.FIXTURES and raw.status != 204:
            raise changed_format(raw.source, "the body is empty where a games list was expected")
        answer_is_empty(raw, capability)  # raises where an empty result is not valid
        return None
    check_content_type(raw)
    top = decode_answer(raw)
    requested = whole_number_of(top, REQUESTED_UPDATE_ID_KEY)
    if REQUESTED_UPDATE_ID_KEY in top and requested != FULL_ANSWER_UPDATE_ID:
        raise changed_format(raw.source, "the answer is an update answer, not a full one")
    value = top.get(required)
    if required == "games" and list_of(value) is None:
        raise changed_format(raw.source, "the answer has no games list")
    if required == "game" and mapping_of(value) is None:
        raise changed_format(raw.source, "the answer has no game object")
    return top


def duplicate_warning(
    first_seen: dict[str, int], kind: str, item_id: str, position: int
) -> str | None:
    """ "Same id twice: keep the first". None for a new id, which is noted in `first_seen`.

    For a repeated id the caller drops the entry and adds the returned line to
    `ParseResult.warnings`. `kind` is a word such as "match" or "player".
    """
    kept_at = first_seen.get(item_id)
    if kept_at is None:
        first_seen[item_id] = position
        return None
    shown = repr(item_id)
    if len(shown) > SHOWN_CHARS:
        shown = shown[: SHOWN_CHARS - 3] + "..."
    return (
        f"duplicate {kind} id {shown}: kept the entry at position {kept_at}, "
        f"dropped the entry at position {position}"
    )
