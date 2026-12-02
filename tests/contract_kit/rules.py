"""The rules of the contract test kit (A06b-2b).

A rule is a NAMED check of one parser on ONE real sample. The kit runs every rule in `RULES` on
every sample it is given, so adding a rule never changes how a caller uses the kit.

HOW TO ADD A RULE (a later step; the five rules below are the finished kit of A06b-2b)
1. Write a function `def check_xyz(case: RuleCase) -> str | None`. It returns None when the
   parser obeys the rule on this sample, or ONE line that says what is wrong (field names,
   counts and error types only: never a value, never a piece of the body).
2. Add `Rule(number=N, name="short-name", description="what the rule demands", check=check_xyz)`
   at the END of `RULES`. Numbers are unique and never reused or renumbered, because messages
   and docs refer to them.
That is all. The runner, the report and the failure text pick the rule up by themselves.

Every check runs with the network guard ON (see `network.py`), so a parser that tries the network
can never reach it, whatever rule is running.

THE FIVE RULES (A06b-2b parts 1 to 3)
1. same-input-same-output: the same response parsed twice gives equal output.
2. no-network: the parser never touches the network or a fetcher.
3. malformed-input-is-changed-format: an empty body, truncated JSON and a wrong content type
   each make the parser raise the changed-format error (`SourceFormatError`).
4. no-naive-datetimes: no naive datetime anywhere in the result, nested records included.
5. records-validate: every record in the result validates against its own model.
"""

import json
import warnings
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Final

from pydantic import ValidationError

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import Capability, Parser
from fanfeed.sources.records import SourceRecord
from fanfeed.sources.sample_listing import SampleFile
from tests.contract_kit.datetimes import find_naive_datetimes
from tests.contract_kit.network import NetworkGuard
from tests.contract_kit.outcome import Outcome, describe_difference, run_parser


@dataclass(frozen=True)
class RuleCase:
    """Everything a rule may use: the parser, the capability, the sample (and so its source),
    the replayed response and the network guard that is on for this check. `raw` is a fresh
    replay of the sample for this one check; the bytes are exactly the file's bytes."""

    parser: Parser[Any]
    capability: Capability
    sample: SampleFile
    raw: RawResponse
    network: NetworkGuard

    @property
    def source(self) -> Source:
        return self.sample.source

    def run_parser(self) -> Outcome:
        """One call of the parser on `raw`. See `outcome.run_parser`."""
        return run_parser(self.parser, self.raw)

    def run_parser_on(self, raw: RawResponse) -> Outcome:
        """One call of the parser on another response (a changed copy of `raw`, for a rule that
        feeds the parser damaged input). `raw` itself and the sample file are never changed."""
        return run_parser(self.parser, raw)


RuleCheck = Callable[[RuleCase], str | None]


@dataclass(frozen=True)
class Rule:
    """One named rule. `check` returns None for a pass, or one line that says what is wrong."""

    number: int
    name: str
    description: str
    check: RuleCheck

    def __post_init__(self) -> None:
        if self.number < 1:
            raise ValueError("a rule number starts at 1")
        if not self.name.strip() or not self.description.strip():
            raise ValueError("a rule needs a name and a description")

    @property
    def label(self) -> str:
        return f"rule {self.number} ({self.description})"


def check_same_input_same_output(case: RuleCase) -> str | None:
    """Rule 1: the same response parsed twice gives equal output. "Output" is the whole ending:
    an equal result, or the same typed error with the same text, or the same kind of crash."""
    first = case.run_parser()
    second = case.run_parser()
    return describe_difference(first, second)


def check_no_network(case: RuleCase) -> str | None:
    """Rule 2: the parser never touches the network. Every attempt is written down by the guard,
    so a parser that catches the error and carries on is found too."""
    case.run_parser()
    if not case.network.was_used:
        return None
    unique = ", ".join(dict.fromkeys(case.network.attempts))
    return f"the parser tried to use the network or a fetcher ({unique})"


# A content type no parser of this project can accept: not JSON, not HTML, not plain text.
WRONG_CONTENT_TYPE: Final = "image/png"
EMPTY_BODY_CASE: Final = "empty body"
TRUNCATED_JSON_CASE: Final = "truncated JSON"
WRONG_CONTENT_TYPE_CASE: Final = "wrong content type"


def _truncated_json_body(case: RuleCase) -> bytes | None:
    """The first half of the sample's bytes, when the sample is JSON and half of it is not itself
    valid JSON (it never is for an object or a list). None when the case does not apply: the
    sample is not a `.json` file, it is too short, or it is a bare JSON value."""
    body = case.raw.body
    if case.sample.extension != "json" or len(body) < 2:
        return None
    cut = body[: len(body) // 2]
    try:
        json.loads(cut)
    except ValueError:  # JSONDecodeError and UnicodeDecodeError are both ValueError
        return cut
    return None


def _damaged_responses(case: RuleCase) -> list[tuple[str, RawResponse]]:
    """The sample's response with one thing wrong, named. Status, URL, `fetched_at` and the
    other headers stay as they are; only the named thing changes."""
    raw = case.raw
    damaged = [(EMPTY_BODY_CASE, replace(raw, body=b""))]
    truncated = _truncated_json_body(case)
    if truncated is not None:
        damaged.append((TRUNCATED_JSON_CASE, replace(raw, body=truncated)))
    headers = {name: value for name, value in raw.headers.items() if name.lower() != "content-type"}
    headers["content-type"] = WRONG_CONTENT_TYPE
    damaged.append((WRONG_CONTENT_TYPE_CASE, replace(raw, headers=headers)))
    return damaged


def check_malformed_input_is_changed_format(case: RuleCase) -> str | None:
    """Rule 3: damaged input raises `SourceFormatError`. Three sub-cases, each on the sample:
    the body replaced by nothing, the body cut in half (only for a JSON sample), and the content
    type replaced by `WRONG_CONTENT_TYPE`. A parser that returns a result (even an empty one),
    raises another error or crashes on any of them fails, and the message names the sub-cases.

    NOTE: this is stricter than the empty-answer table in `parsing.py` (which lets a live-state
    parser return an empty result for an empty answer and makes `answer_is_empty` raise
    `SourceEmptyResultError` for fixtures). Rule 3 follows the part 2 prompt: an empty body on a
    200 answer raises the changed-format error. See docs/BUILD_LOG.md, A06b-2b part 2."""
    problems: list[str] = []
    for label, damaged in _damaged_responses(case):
        outcome = case.run_parser_on(damaged)
        if not outcome.format_error:
            problems.append(f"{label}: the parser {outcome.summary()}")
    if not problems:
        return None
    return "expected a SourceFormatError for every sub-case, but " + "; ".join(problems)


_MAX_PATHS_SHOWN: Final = 3


def check_no_naive_datetimes(case: RuleCase) -> str | None:
    """Rule 4: no naive datetime anywhere in the result (the header, every record, and anything
    nested inside a record). A parse that ends in an error has no result and passes this rule
    (rules 1 and 3 judge errors). The message holds paths of field names, never a value."""
    result = case.run_parser().result
    if result is None:
        return None
    found = find_naive_datetimes(result)
    if not found:
        return None
    shown = ", ".join(found[:_MAX_PATHS_SHOWN])
    more = len(found) - _MAX_PATHS_SHOWN
    suffix = f" and {more} more" if more > 0 else ""
    count = len(found)
    return f"{count} naive datetime{'' if count == 1 else 's'} in the result, at: {shown}{suffix}"


_MAX_RECORDS_SHOWN: Final = 3
_MAX_PROBLEMS_SHOWN: Final = 3
_WHOLE_RECORD: Final = "(the whole record)"


def _record_problems(record: object) -> list[str]:
    """What is wrong with ONE record, as short labels. An empty list means it validates.

    A record is checked by reading it back: its fields are dumped (`model_dump`, nested models
    become plain dicts) and validated again by the record's OWN class, so every field type, every
    constraint and every model-level check runs a second time. This finds a record that skipped
    validation (`model_construct`), and a nested model that was never checked. A label is a
    top-level field name and the pydantic error kind, for example `minute [greater_than_equal]`;
    never a value, never a nested key. An error that belongs to no single field says
    `(the whole record)`.
    """
    if not isinstance(record, SourceRecord):
        return [f"it is a {type(record).__name__}, not a source record model"]
    model = type(record)
    try:
        with warnings.catch_warnings():
            # A record built without validation can miss fields; pydantic then warns while
            # dumping. The missing field is reported below, so the warning adds nothing.
            warnings.simplefilter("ignore")
            payload = record.model_dump()
    except Exception as exc:  # a broken record can fail in any way; only the type is shown
        return [f"it could not be read back ({type(exc).__name__})"]
    try:
        model.model_validate(payload)
    except ValidationError as exc:
        fields = set(model.model_fields)
        problems: list[str] = []
        for error in exc.errors(include_url=False, include_context=False, include_input=False):
            first = error["loc"][0] if error["loc"] else None
            where = first if isinstance(first, str) and first in fields else _WHOLE_RECORD
            problems.append(f"{where} [{error['type']}]")
        return list(dict.fromkeys(problems))
    return []


def check_records_validate(case: RuleCase) -> str | None:
    """Rule 5: every record in the result validates against its own model. A parse that ends in
    an error has no result and passes this rule (rules 1 and 3 judge errors), and so does a
    result with no records. The message counts the failing records and names, for the first few,
    the record position, its model and the failing fields with their error kinds, for example
    `invalid records (1 of 4): record 0 (LiveStateRecord): minute [greater_than_equal]`. Never a
    value."""
    result = case.run_parser().result
    if result is None:
        return None
    failing: list[str] = []
    for index, record in enumerate(result.records):
        problems = _record_problems(record)
        if not problems:
            continue
        shown = ", ".join(problems[:_MAX_PROBLEMS_SHOWN])
        hidden = len(problems) - _MAX_PROBLEMS_SHOWN
        extra = f" and {hidden} more" if hidden > 0 else ""
        kind = type(record).__name__
        failing.append(f"record {index} ({kind}): {shown}{extra}")
    if not failing:
        return None
    total = len(result.records)
    head = f"invalid records ({len(failing)} of {total})"
    more = len(failing) - _MAX_RECORDS_SHOWN
    suffix = f" and {more} more record{'' if more == 1 else 's'}" if more > 0 else ""
    return f"{head}: {'; '.join(failing[:_MAX_RECORDS_SHOWN])}{suffix}"


RULES: tuple[Rule, ...] = (
    Rule(
        number=1,
        name="same-input-same-output",
        description="same input twice gives equal output",
        check=check_same_input_same_output,
    ),
    Rule(
        number=2,
        name="no-network",
        description="the parser never touches the network",
        check=check_no_network,
    ),
    Rule(
        number=3,
        name="malformed-input-is-changed-format",
        description="empty, truncated or wrong-type input raises the changed-format error",
        check=check_malformed_input_is_changed_format,
    ),
    Rule(
        number=4,
        name="no-naive-datetimes",
        description="no naive datetimes in the result",
        check=check_no_naive_datetimes,
    ),
    Rule(
        number=5,
        name="records-validate",
        description="every record validates against its model",
        check=check_records_validate,
    ),
)
