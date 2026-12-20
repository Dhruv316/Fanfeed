"""The parser contract (A06b-1): what a parse function takes, returns and raises.
(A07b part 1 added two optional result fields, `skipped` and `warnings`: see `ParseResult`.
A13d added one more optional field, `availability`, for lineups: see `LineupAvailability`.)

THE CONTRACT
A parser is a plain function `parse(raw: RawResponse) -> ParseResult[R]`.
- Pure: no I/O, no clock, no randomness, no logging, no global state. The same response gives the
  same result, so a parser can be tested offline on a saved sample.
- Input: ONE `RawResponse` (already fetched; the fetcher raised for any non-2xx answer).
- Output: a `ParseResult` with the source, the `fetched_at` of the response, the SHA-256 of the
  raw body and a tuple of records. Every record has the same source and `fetched_at`.
- If the data cannot be understood (wrong structure, a missing required field, a value a record
  rejects) it raises `SourceFormatError` with the source and a short, safe description. The
  description never holds the body or a piece of it. Use `changed_format()` to build the error.
- It never returns half of a response: either all records, or an error.
- If the answer needs a match id that the body does not contain, the adapter binds the known
  `SourceMatchRef` before handing the parser over (a closure or `functools.partial`), so the
  parser stays a function of the response alone.
- A parser does not match teams, normalize names or judge values (A08, A11).

EMPTY ANSWERS (HTTP 204, or a body with nothing but whitespace)
`answer_is_empty()` applies the rule below. It returns True where an empty result is valid, and
raises `SourceEmptyResultError` where it is not:
- fixtures: NOT valid. A fixtures answer with no data at all is more likely a failure than a day
  without matches. (A well-formed body that lists zero matches is a valid empty result: it was
  understood.)
- live state, match detail (events), lineups, ratings: valid. Flashscore's live feed answers 204
  when nothing changed (D20), a match can have no events yet, a lineup may not be published and
  ratings may not exist yet.
This table is a proposal made without real samples. A07 and later steps may change an entry.
An empty result is NOT a judgement that all is well: "zero results while a live match is
expected" is a failure for the validator (A11), not something a parser decides.

`parse_response()` and `fetch_and_parse()` (in `fetch_and_parse.py`) are where this contract is
enforced for every adapter.
"""

import hashlib
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceEmptyResultError, SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.records import SourceRecord


class Capability(StrEnum):
    """What a source can provide. A source implements only the capabilities it has."""

    FIXTURES = "fixtures"
    LIVE_STATE = "live_state"
    MATCH_DETAIL = "match_detail"
    LINEUPS = "lineups"
    RATINGS = "ratings"


# Is an empty answer (204 or no data) a valid empty result for this capability? See the contract.
EMPTY_ANSWER_VALID: Final[Mapping[Capability, bool]] = MappingProxyType(
    {
        Capability.FIXTURES: False,
        Capability.LIVE_STATE: True,
        Capability.MATCH_DETAIL: True,
        Capability.LINEUPS: True,
        Capability.RATINGS: True,
    }
)


class LineupAvailability(StrEnum):
    """What a lineup answer holds (A13d). Set only by a parser that can tell; None otherwise.

    - `OFFICIAL`: the confirmed lineup. Only this value comes with lineup records.
    - `PREDICTED`: a forecast lineup. It must never be stored or shown as official, so a result
      with this value has NO records.
    - `ABSENT`: the answer holds no lineup (not published yet). No records either.
    """

    OFFICIAL = "official"
    PREDICTED = "predicted"
    ABSENT = "absent"


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def body_sha256(body: bytes) -> str:
    """The SHA-256 of the raw body as 64 lower-case hex characters."""
    return hashlib.sha256(body).hexdigest()


@dataclass(frozen=True, slots=True)
class ParseResult[R: SourceRecord]:
    """What a parser returns. `body_sha256` ties the records to the exact bytes they came from
    (the same body always gives the same hash; a changed body gives another one).

    `skipped` and `warnings` (added in A07b part 1) say what the parser left out, so nothing is
    dropped silently. Both are optional and default to "nothing", so earlier code and tests that
    build a result with four values keep working.
    - `skipped`: how many entries of the body were clearly not records and were left out
      (for example headers and round titles). Never negative.
    - `warnings`: one short line per thing the parser did that the caller may want to know (for
      example a duplicate that was dropped). A line may name an id and positions but never holds
      body text. Order is the order of the body.

    `availability` (added in A13d) is optional metadata for lineup parsers: `None` (the default)
    means "the parser does not say", so every earlier parser and test is unchanged. A result that
    says `PREDICTED` or `ABSENT` must have no records (a predicted lineup is never a lineup record).
    """

    source: Source
    fetched_at: datetime
    body_sha256: str
    records: tuple[R, ...]
    skipped: int = 0
    warnings: tuple[str, ...] = ()
    availability: LineupAvailability | None = None

    def __post_init__(self) -> None:
        if self.fetched_at.tzinfo is None or self.fetched_at.utcoffset() is None:
            raise ValueError("fetched_at must be timezone-aware (UTC)")
        if not _SHA256_RE.fullmatch(self.body_sha256):
            raise ValueError("body_sha256 must be 64 lower-case hex characters")
        if not isinstance(self.records, tuple):
            raise TypeError("records must be a tuple")
        if isinstance(self.skipped, bool) or not isinstance(self.skipped, int) or self.skipped < 0:
            raise ValueError("skipped must be a whole number that is not negative")
        if not isinstance(self.warnings, tuple) or not all(
            isinstance(line, str) for line in self.warnings
        ):
            raise TypeError("warnings must be a tuple of text lines")
        if self.availability is not None and not isinstance(self.availability, LineupAvailability):
            raise TypeError("availability must be a LineupAvailability or None")
        if self.records and self.availability in (
            LineupAvailability.PREDICTED,
            LineupAvailability.ABSENT,
        ):
            raise ValueError("a predicted or absent lineup must have no records")
        for record in self.records:
            if record.source is not self.source:
                raise ValueError("every record must have the source of the result")
            if record.fetched_at != self.fetched_at:
                raise ValueError("every record must have the fetched_at of the result")

    @property
    def is_empty(self) -> bool:
        return not self.records


# A parse function. Records are built from the response alone (see the contract above).
type Parser[R: SourceRecord] = Callable[[RawResponse], ParseResult[R]]


def build_result[R: SourceRecord](
    raw: RawResponse,
    records: Iterable[R],
    skipped: int = 0,
    warnings: Iterable[str] = (),
    availability: LineupAvailability | None = None,
) -> ParseResult[R]:
    """The result for `raw`: its source, its fetched_at, the hash of its body and the records,
    plus how many entries were skipped, the warnings and, for lineups, the availability (all
    default to nothing)."""
    return ParseResult(
        source=raw.source,
        fetched_at=raw.fetched_at,
        body_sha256=body_sha256(raw.body),
        records=tuple(records),
        skipped=skipped,
        warnings=tuple(warnings),
        availability=availability,
    )


def empty_result[R: SourceRecord](raw: RawResponse) -> ParseResult[R]:
    """A valid result with no records (see `answer_is_empty`)."""
    return build_result(raw, ())


def is_empty_answer(raw: RawResponse) -> bool:
    """True for HTTP 204 and for a body that is empty or only whitespace."""
    return raw.status == 204 or not raw.body or raw.body.isspace()


def answer_is_empty(raw: RawResponse, capability: Capability) -> bool:
    """False when there is data to parse. True when the answer is empty and an empty result is
    valid for `capability`. Raises `SourceEmptyResultError` when it is empty and that is not valid.
    """
    if not is_empty_answer(raw):
        return False
    if EMPTY_ANSWER_VALID[capability]:
        return True
    raise SourceEmptyResultError(
        raw.source,
        f"the answer was empty (HTTP {raw.status}) but {capability.value} needs data",
    )


MAX_DESCRIPTION_CHARS: Final = 200
_WHITESPACE_RE = re.compile(r"\s+")


def safe_description(text: str) -> str:
    """One short line: control characters and line breaks become single spaces, at most 200
    characters. It does NOT make a body safe: do not put body content in the text."""
    line = _WHITESPACE_RE.sub(" ", "".join(c if c.isprintable() else " " for c in text)).strip()
    if len(line) > MAX_DESCRIPTION_CHARS:
        line = line[: MAX_DESCRIPTION_CHARS - 3] + "..."
    return line


def changed_format(source: Source, description: str) -> SourceFormatError:
    """The error a parser raises when it cannot understand the data. `description` says WHAT was
    unexpected (for example "no 'events' list"), never the body or a part of it."""
    detail = safe_description(description) or "the data was not understood"
    return SourceFormatError(source, f"the response format changed or is not understood: {detail}")
