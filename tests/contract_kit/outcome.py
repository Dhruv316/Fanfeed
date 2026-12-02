"""What one parser call did, in a form two calls can be compared in (A06b-2b part 1).

A parser call has three possible endings: a `ParseResult`, a typed `SourceError` (the parser did
not understand the data), or a crash (any other exception: a bug). `run_parser` goes through
`parse_response`, the one place that enforces the contract, so the kit sees exactly what an
adapter would see.

Failure messages never show a value from the data: only counts, field NAMES, error types and
the text of a `SourceError` (which the contract says is free of body content, and which is cut to
one short line anyway). A crash is described by its type only.
"""

from dataclasses import dataclass
from typing import Any

from fanfeed.domain.errors import SourceError, SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.fetch_and_parse import parse_response
from fanfeed.sources.parsing import Parser, ParseResult, safe_description


@dataclass(frozen=True, slots=True)
class Outcome:
    """The ending of one parser call. Exactly one of `result` and `error_type` is set.

    `error_text` is set for a `SourceError` and is None for a crash (a crash message could hold
    anything, so it is never kept). `format_error` is True when the error is a `SourceFormatError`
    (the changed-format error, judged by rule 3). Two outcomes are equal when all fields are equal.
    """

    result: ParseResult[Any] | None = None
    error_type: str | None = None
    error_text: str | None = None
    crashed: bool = False
    format_error: bool = False

    def summary(self) -> str:
        if self.result is not None:
            count = len(self.result.records)
            return f"gave a result with {count} record{'' if count == 1 else 's'}"
        if self.crashed:
            return f"crashed with {self.error_type} (a bug, not a typed source error)"
        return f"raised {self.error_type}: {self.error_text}"


def run_parser(parser: Parser[Any], raw: RawResponse) -> Outcome:
    """Call `parser` on `raw` through `parse_response` and return how it ended. Never raises for
    an ordinary exception (`BaseException` such as Ctrl+C still passes through)."""
    try:
        return Outcome(result=parse_response(raw, parser))
    except SourceError as exc:
        return Outcome(
            error_type=type(exc).__name__,
            error_text=safe_description(str(exc)),
            format_error=isinstance(exc, SourceFormatError),
        )
    except Exception as exc:
        return Outcome(error_type=type(exc).__name__, crashed=True)


def _differing_fields(first: Any, second: Any) -> list[str]:
    """The NAMES of the fields in which two records differ (never their values)."""
    if type(first) is not type(second):
        return ["(the record type)"]
    before = first.model_dump()
    after = second.model_dump()
    return sorted(n for n in before.keys() | after.keys() if before.get(n) != after.get(n))


def describe_difference(first: Outcome, second: Outcome) -> str | None:
    """None when the two outcomes are equal, otherwise one line that says how they differ."""
    if first == second:
        return None
    one, two = first.result, second.result
    if one is None or two is None:
        return f"the first call {first.summary()}; the second call {second.summary()}"
    if len(one.records) != len(two.records):
        return (
            f"the first call gave {len(one.records)} records; "
            f"the second call gave {len(two.records)}"
        )
    for index, (a, b) in enumerate(zip(one.records, two.records, strict=True)):
        if a != b:
            names = ", ".join(_differing_fields(a, b))
            return f"record {index} differs between the two calls in: {names}"
    return "the result header (source, fetched_at or body hash) differs between the two calls"
