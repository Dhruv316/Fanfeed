"""`fetch_and_parse` (A06b-1): fetch, parse and error handling in ONE tested place.

An adapter method only supplies (a) how to build the request and (b) the pure parse function:

    async def fetch_ratings(self, match: SourceMatchRef) -> ParseResult[PlayerRatingRecord]:
        match.ensure_source(self.source)
        request = FetchRequest(source=self.source, url=self._ratings_url(match), expect="json")
        return await fetch_and_parse(self._fetcher, request, partial(parse_ratings, match=match))

What it does:
- A fetch error (`SourceError` subclass from the fetcher: blocked, cool-down, timeout, unavailable,
  HTTP status) passes through unchanged.
- A `SourceError` raised by the parser (`SourceFormatError`, `SourceEmptyResultError`) passes
  through unchanged.
- A parser that fails with `ValueError` (this includes pydantic's `ValidationError`, bad JSON and
  bad text decoding), `KeyError`, `IndexError`, `TypeError` or `AttributeError` is treated as "the
  format is not what the parser expects" and becomes a `SourceFormatError`. The message holds only
  the exception type and, for a validation error, the field names and error kinds; never a value
  or the body. The original exception is NOT chained, because pydantic errors repeat input values.
- Any other exception (a real bug) and cancellation pass through untouched.
- After a good parse it checks that the result belongs to this response (same source, same
  fetched_at, same body hash). A parser that breaks this has a bug: `ValueError`.

The parser runs on the event loop thread. Bodies are capped at 8 MB (D20), so one parse is short;
if measuring on the real host shows otherwise, running it in a thread changes only this file,
because parsers are pure.
"""

import json

from pydantic import ValidationError

from fanfeed.domain.errors import SourceError, SourceHttpStatusError
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.parsing import Parser, ParseResult, body_sha256, changed_format
from fanfeed.sources.records import SourceRecord

_PARSER_FAILURES = (ValueError, KeyError, IndexError, TypeError, AttributeError)
_MAX_FIELDS_SHOWN = 3


def _describe_failure(exc: Exception) -> str:
    """The exception type, and for two kinds a safe detail. Never a value from the data."""
    name = type(exc).__name__
    if isinstance(exc, ValidationError):
        shown = [
            f"{'.'.join(str(part) for part in error['loc']) or '(root)'} ({error['type']})"
            for error in exc.errors(include_url=False, include_context=False, include_input=False)[
                :_MAX_FIELDS_SHOWN
            ]
        ]
        more = exc.error_count() - len(shown)
        suffix = f" and {more} more" if more > 0 else ""
        return f"{name}: {', '.join(shown)}{suffix}"
    if isinstance(exc, json.JSONDecodeError):
        return f"{name} at line {exc.lineno} column {exc.colno}"
    return name


def parse_response[R: SourceRecord](raw: RawResponse, parse: Parser[R]) -> ParseResult[R]:
    """Run `parse` on a response under the contract in `parsing.py`. No I/O. This is what the
    offline tests and the contract test kit (A06b-2) call."""
    if not 200 <= raw.status <= 299:
        raise SourceHttpStatusError(
            raw.source, f"a parser was given an answer with HTTP status {raw.status}", raw.status
        )
    try:
        result = parse(raw)
    except SourceError:
        raise
    except _PARSER_FAILURES as exc:
        raise changed_format(raw.source, _describe_failure(exc)) from None
    if (
        result.source is not raw.source
        or result.fetched_at != raw.fetched_at
        or result.body_sha256 != body_sha256(raw.body)
    ):
        raise ValueError("the parser returned a result that does not belong to this response")
    return result


async def fetch_and_parse[R: SourceRecord](
    fetcher: Fetcher, request: FetchRequest, parse: Parser[R]
) -> ParseResult[R]:
    """Fetch `request` with `fetcher`, then `parse_response`. See the module text."""
    raw = await fetcher.fetch(request)
    if raw.source is not request.source:
        raise ValueError("the fetcher answered for another source than the request")
    return parse_response(raw, parse)
