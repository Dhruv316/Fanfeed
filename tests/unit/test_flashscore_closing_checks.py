"""Closing checks of A07b for `parse_fixtures` (A07b-4.3). No new feature, only checks.

1. Every typed error the parser can raise is one of the contract's allowed types.
2. No error message and no warning holds body text. A unique MADE UP marker is put inside the raw
   body of a MADE UP response for each kind of error and warning, and must never show up.

Everything marked MADE UP is invented test data and proves nothing about the site.

The allowed types (A06b contract, `parsing.py`, `fetch_and_parse.py`): `SourceFormatError` (and
its subclasses) for data that cannot be understood, `SourceEmptyResultError` for an empty answer
where data is needed. Both are `SourceError`s, which `parse_response` passes through unchanged.
The one plain `ValueError` the parser can raise, `UnknownLeagueError` (a wiring mistake), becomes
a `SourceFormatError` in `parse_response` (it is in that function's list of parser failures).
"""

import ast
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Final

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceEmptyResultError, SourceError, SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.fetch_and_parse import parse_response
from fanfeed.sources.flashscore.config import PREMIER_LEAGUE_KEY, UnknownLeagueError
from fanfeed.sources.flashscore.fields import FieldValueError
from fanfeed.sources.flashscore.fixtures_parser import FixtureEntryError, parse_fixtures
from fanfeed.sources.flashscore.kickoff import KickoffValueError
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord

ALLOWED_ERROR_TYPES: Final = (SourceFormatError, SourceEmptyResultError)

# MADE UP. Longer than 30 characters on purpose: the parser shows at most 30 characters of the
# few short values it names (see the echo tests), so the WHOLE marker can never be shown.
MARKER: Final = "ZZ-MARKER-5c1f0e7a-9d42-4b8e-a3c6-MUSTNOTAPPEAR"
HEAD: Final = MARKER[:28]
FETCHED_AT: Final = datetime(2026, 12, 1, 8, 0, 0, tzinfo=UTC)  # MADE UP
KICKOFF: Final = str(int((FETCHED_AT + timedelta(days=30)).timestamp()))
HTML_HEADERS: Final = {"content-type": "text/html; charset=utf-8"}
SHOWN_LIMIT: Final = 30


def _raw(
    body: bytes,
    *,
    status: int = 200,
    headers: dict[str, str] | None = None,
    url: str = "https://example.invalid/fixtures/",
) -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url=url,
        status=status,
        headers=HTML_HEADERS if headers is None else headers,
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=1,
    )


def _entry(**fields: str | None) -> str:
    """MADE UP entry in the shape of the samples. `None` leaves a field out. The marker sits
    in the names and in the round, which no message may repeat."""
    values: dict[str, str | None] = {
        "AA": "MADEUP01",
        "AD": KICKOFF,
        "AB": "1",
        "AE": f"Home {MARKER}",
        "AF": f"Away {MARKER}",
        "PX": "HOMEID01",
        "PY": "AWAYID01",
        "ER": f"Round {MARKER}",
    }
    values.update(fields)
    return "".join(f"{key}÷{value}¬" for key, value in values.items() if value is not None)


def _page_text(feed: str, tail: str = "</html>") -> str:
    return (
        f"<html lang=\"en\"><body>{MARKER}<script>cjs.initialFeeds['fixtures'] = {{\n"
        f" data: `{feed}`,\n }}</script></body>{tail}"
    )


def _page(
    *entries: str, tail: str = "</html>", headers: dict[str, str] | None = None
) -> RawResponse:
    feed = f"SA÷1¬~ZA÷{MARKER}¬~" + "~".join(entries) + "~~"
    return _raw(_page_text(feed, tail).encode("utf-8"), headers=headers)


def _parse(raw: RawResponse, league_key: str = PREMIER_LEAGUE_KEY) -> ParseResult[FixtureRecord]:
    return parse_fixtures(raw, league_key)


def _through_contract(raw: RawResponse) -> ParseResult[FixtureRecord]:
    return parse_response(raw, partial(parse_fixtures, league_key=PREMIER_LEAGUE_KEY))


# ---- every kind of error the parser can raise ------------------------------------------------


@dataclass(frozen=True)
class ErrorCase:
    label: str
    make: Callable[[], RawResponse]
    expected: type[SourceError]
    # Optional detail the typed error must carry: ("field", name) or ("step", name).
    detail: tuple[str, str] | None = None


def _no_end() -> RawResponse:
    start = f"<html><script>cjs.initialFeeds['fixtures'] = {{\n data: `SA÷1¬~ZA÷x¬~{_entry()}"
    return _raw(start.encode("utf-8"))


def _not_utf8() -> RawResponse:
    page = _page(_entry())
    return _raw(page.body.replace(b"HOMEID01", b"\xff\xfe\xfd"))


ERROR_CASES: Final[tuple[ErrorCase, ...]] = (
    ErrorCase("HTTP 204", lambda: _raw(MARKER.encode(), status=204), SourceEmptyResultError),
    ErrorCase(
        "empty body",
        lambda: _raw(b"", url=f"https://example.invalid/{MARKER}"),
        SourceFormatError,
    ),
    ErrorCase("whitespace body", lambda: _raw(b" \r\n\t "), SourceFormatError),
    ErrorCase(
        "wrong content type",
        lambda: _page(_entry(), headers={"content-type": f"text/plain; note={MARKER}"}),
        SourceFormatError,
    ),
    ErrorCase(
        "marker not found",
        lambda: _raw(f"garbage {MARKER} garbage".encode()),
        SourceFormatError,
    ),
    ErrorCase(
        "does not start with data",
        lambda: _raw(f"cjs.initialFeeds['fixtures'] = {{ nothing {MARKER}".encode()),
        SourceFormatError,
    ),
    ErrorCase("feed has no end (cut)", _no_end, SourceFormatError),
    ErrorCase("feed is not UTF-8", _not_utf8, SourceFormatError),
    ErrorCase(
        "no KEY÷value field",
        lambda: _raw(_page_text(f"nothing-here-{MARKER}").encode("utf-8")),
        SourceFormatError,
    ),
    ErrorCase("page cut (no closing html)", lambda: _page(_entry(), tail=""), SourceFormatError),
    ErrorCase(
        "missing home name",
        lambda: _page(_entry(AE=None)),
        FieldValueError,
        ("field", "home_team_name"),
    ),
    ErrorCase(
        "missing away name",
        lambda: _page(_entry(AF=None)),
        FieldValueError,
        ("field", "away_team_name"),
    ),
    ErrorCase(
        "missing home team id",
        lambda: _page(_entry(PX=None)),
        FieldValueError,
        ("field", "home_source_team_id"),
    ),
    ErrorCase(
        "missing away team id",
        lambda: _page(_entry(PY=None)),
        FieldValueError,
        ("field", "away_source_team_id"),
    ),
    ErrorCase(
        "blank match id", lambda: _page(_entry(AA=" ")), FieldValueError, ("field", "match_id")
    ),
    ErrorCase(
        "missing status", lambda: _page(_entry(AB=None)), FixtureEntryError, ("step", "status")
    ),
    ErrorCase(
        "unknown status", lambda: _page(_entry(AB="99")), FixtureEntryError, ("step", "status")
    ),
    ErrorCase(
        "missing kickoff", lambda: _page(_entry(AD=None)), FixtureEntryError, ("step", "kickoff")
    ),
    ErrorCase(
        "kickoff not digits",
        lambda: _page(_entry(AD="tomorrow")),
        FixtureEntryError,
        ("step", "kickoff"),
    ),
    ErrorCase(
        "kickoff out of range",
        lambda: _page(_entry(AD="4102444800")),
        FixtureEntryError,
        ("step", "kickoff"),
    ),
    ErrorCase(
        "home equals away (name)",
        lambda: _page(_entry(AE=MARKER, AF=MARKER.lower())),
        FixtureEntryError,
        ("step", "record"),
    ),
    ErrorCase(
        "home equals away (team id)",
        lambda: _page(_entry(PY="HOMEID01")),
        FixtureEntryError,
        ("step", "record"),
    ),
)


@pytest.mark.parametrize("case", ERROR_CASES, ids=[case.label for case in ERROR_CASES])
def test_every_kind_of_parser_error_is_an_allowed_type(case: ErrorCase) -> None:
    raw = case.make()
    with pytest.raises(SourceError) as direct:
        _parse(raw)
    error = direct.value
    assert type(error) is case.expected
    assert isinstance(error, ALLOWED_ERROR_TYPES)
    assert isinstance(error, SourceError)
    assert error.source is Source.FLASHSCORE
    if case.detail is not None:
        kind, name = case.detail
        assert getattr(error, kind) == name
    # Through the one place that enforces the contract the type stays the same (a SourceError
    # passes through `parse_response` unchanged).
    with pytest.raises(SourceError) as through:
        _through_contract(raw)
    assert type(through.value) is case.expected
    assert isinstance(through.value, ALLOWED_ERROR_TYPES)


def test_the_kinds_of_error_cover_every_allowed_type_and_every_typed_error_class() -> None:
    raised = {case.expected for case in ERROR_CASES}
    assert raised == {SourceEmptyResultError, SourceFormatError, FieldValueError, FixtureEntryError}
    steps = {case.detail[1] for case in ERROR_CASES if case.detail and case.detail[0] == "step"}
    assert steps == {"status", "kickoff", "record"}
    assert all(issubclass(kind, ALLOWED_ERROR_TYPES) for kind in raised)


def test_the_utf8_error_carries_no_other_exception_and_so_no_body_bytes() -> None:
    # Regression (found by the closing checks, fixed in A07b-4.3): the decode error that holds
    # the feed bytes used to stay reachable as `__context__` of the typed error.
    with pytest.raises(SourceFormatError) as raised:
        _parse(_not_utf8())
    error = raised.value
    assert error.__cause__ is None
    assert error.__context__ is None
    assert "not valid UTF-8" in error.message
    assert MARKER not in _texts(error)


def test_a_kickoff_error_is_a_format_error_when_converted_alone() -> None:
    # `KickoffValueError` never leaves the parser (it becomes `FixtureEntryError`), but it is a
    # format error too, so even a direct use stays inside the allowed set.
    assert issubclass(KickoffValueError, SourceFormatError)
    with pytest.raises(FixtureEntryError) as raised:
        _parse(_page(_entry(AD="tomorrow")))
    assert isinstance(raised.value.__cause__, KickoffValueError)


def test_an_unknown_league_is_the_one_plain_value_error_and_becomes_a_format_error() -> None:
    raw = _page(_entry())
    with pytest.raises(UnknownLeagueError) as direct:
        parse_fixtures(raw, "made-up-league")
    assert isinstance(direct.value, ValueError)
    assert not isinstance(direct.value, SourceError)
    with pytest.raises(SourceFormatError) as through:
        parse_response(raw, partial(parse_fixtures, league_key="made-up-league"))
    assert type(through.value) is SourceFormatError
    assert MARKER not in str(through.value)


# ---- the raise statements of the parser modules (a documented, checked list) -------------

SOURCES: Final = Path(__file__).resolve().parents[2] / "src" / "fanfeed" / "sources"
# module -> the names that appear as `raise Name(...)`, where a helper stands for the type it
# builds. Any other raise in these modules makes the test fail, so a new error type is noticed.
EXPECTED_RAISES: Final[dict[str, frozenset[str]]] = {
    "flashscore/fixtures_parser.py": frozenset(
        {"SourceEmptyResultError", "_entry_error", "changed_format"}
    ),
    "flashscore/fixtures_reader.py": frozenset({"changed_format"}),
    "flashscore/fields.py": frozenset({"FieldValueError"}),
    "flashscore/kickoff.py": frozenset({"_problem"}),
    "flashscore/status_mapping.py": frozenset(),
    "flashscore/config.py": frozenset({"UnknownLeagueError", "ValueError"}),
    "parsing.py": frozenset({"SourceEmptyResultError", "TypeError", "ValueError"}),
}
# What a helper builds.
HELPER_TYPES: Final[dict[str, type[BaseException]]] = {
    "_entry_error": FixtureEntryError,
    "changed_format": SourceFormatError,
    "_problem": KickoffValueError,
    "SourceEmptyResultError": SourceEmptyResultError,
    "FieldValueError": FieldValueError,
    "UnknownLeagueError": UnknownLeagueError,
    "ValueError": ValueError,
    "TypeError": TypeError,
}
# Raises that are not data errors: the league wiring mistake (above), the configuration checks
# that run when the module is imported, and the self-checks of `ParseResult` (a parser that
# builds a wrong result has a bug; the contract kit and `parse_response` guard that).
NOT_DATA_ERRORS: Final = frozenset({"flashscore/config.py", "parsing.py"})


def _raised_names(relative: str) -> set[str]:
    tree = ast.parse((SOURCES / relative).read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Raise) and node.exc is not None:
            target = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
            names.add(ast.unparse(target))
    return names


@pytest.mark.parametrize("relative", list(EXPECTED_RAISES))
def test_the_raise_statements_of_each_parser_module_are_the_listed_ones(relative: str) -> None:
    assert _raised_names(relative) == EXPECTED_RAISES[relative]


def test_every_listed_raise_in_a_data_module_is_an_allowed_type() -> None:
    for relative, names in EXPECTED_RAISES.items():
        if relative in NOT_DATA_ERRORS:
            continue
        for name in names:
            assert issubclass(HELPER_TYPES[name], ALLOWED_ERROR_TYPES), (relative, name)
    # parsing.py: the empty-answer error is an allowed type, the others are self-checks.
    assert issubclass(SourceEmptyResultError, ALLOWED_ERROR_TYPES)


# ---- no body text in any message or warning ------------------------------------------------------


def _texts(error: BaseException) -> str:
    """Everything an error can show: str, repr, args and the whole chain of causes."""
    parts: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        parts += [str(current), repr(current), *(str(arg) for arg in current.args)]
        message = getattr(current, "message", None)
        if isinstance(message, str):
            parts.append(message)
        current = current.__cause__ or current.__context__
    return "\n".join(parts)


def _carries_marker(raw: RawResponse) -> bool:
    return (
        MARKER.encode() in raw.body
        or MARKER in raw.url
        or any(MARKER in value for value in raw.headers.values())
    )


@pytest.mark.parametrize("case", ERROR_CASES, ids=[case.label for case in ERROR_CASES])
def test_no_error_message_holds_body_text(case: ErrorCase) -> None:
    raw = case.make()
    # The marker really is inside the response (only a whitespace body cannot hold it).
    assert _carries_marker(raw) or raw.body.isspace()
    with pytest.raises(SourceError) as raised:
        _parse(raw)
    shown = _texts(raised.value)
    assert MARKER not in shown
    assert HEAD not in shown
    assert MARKER.lower() not in shown.lower()
    assert "÷" not in shown.replace("KEY÷value", "")  # the fixed name of the format is no body
    assert "¬" not in shown
    assert "cjs.initialFeeds" not in shown
    assert "<script" not in shown


def test_the_messages_hold_only_positions_field_names_and_counts() -> None:
    expected = {
        "missing home name": (
            "entry 0, field home_team_name (raw AE) is missing (None); expected text"
        ),
        "missing status": (
            "entry 0, step status: the raw status None is not in the status table, and a fixture "
            "record cannot hold an unknown status"
        ),
        "home equals away (team id)": (
            "entry 0, step record: the home team and the away team are the same team"
        ),
    }
    by_label = {case.label: case for case in ERROR_CASES}
    for label, text in expected.items():
        with pytest.raises(SourceError) as raised:
            _parse(by_label[label].make())
        assert raised.value.message == text


# ---- warnings and the skipped count ------------------------------------------------------------


def _far(days: int) -> str:
    return str(int((FETCHED_AT + timedelta(days=days)).timestamp()))


def test_no_warning_holds_body_text_for_each_kind_of_warning() -> None:
    raw = _page(
        _entry(AA="DUPLICAT"),
        _entry(AA="DUPLICAT", AE=f"Other {MARKER}"),  # a duplicate id: a warning
        _entry(AA="FARAWAY1", AD=_far(400)),  # a far kickoff: a warning
        _entry(AA="FARBEFOR", AD=_far(-400)),  # a far kickoff in the past: a warning
        f"ZB÷{MARKER}¬",  # a skipped record: counted, not a warning
        f"SA÷{MARKER}¬",  # a skipped record: counted, not a warning
    )
    assert _carries_marker(raw)
    result = _parse(raw)
    assert result.skipped == 4  # SA÷1 and ZA÷ of the page plus the two added
    assert len(result.records) == 3
    assert len(result.warnings) == 3
    assert result.warnings == (
        "duplicate match id 'DUPLICAT': kept the entry at position 0, "
        "dropped the entry at position 1",
        "kickoff far from fetch time: entry 2 is 400 days after fetched_at (limit 365 days)",
        "kickoff far from fetch time: entry 3 is 400 days before fetched_at (limit 365 days)",
    )
    for line in result.warnings:
        assert MARKER not in line
        assert HEAD not in line
        assert "÷" not in line
        assert "¬" not in line
    for record in result.records:
        assert record.match_id != MARKER
    assert MARKER not in repr(result.warnings)
    assert MARKER not in repr(result.skipped)
    assert result.skipped == _parse(raw).skipped


# ---- the values the parser does show: at most 30 characters, never the whole marker ----------


def test_the_match_id_shown_in_a_duplicate_warning_is_cut_and_never_the_whole_marker() -> None:
    result = _parse(_page(_entry(AA=MARKER), _entry(AA=MARKER)))
    assert len(result.warnings) == 1
    line = result.warnings[0]
    match = re.fullmatch(
        r"duplicate match id (.*): kept the entry at position 0, dropped the entry at position 1",
        line,
    )
    assert match is not None
    assert len(match.group(1)) <= SHOWN_LIMIT
    assert MARKER not in line
    assert HEAD not in line


def test_the_raw_status_shown_in_a_status_error_is_cut_and_never_the_whole_marker() -> None:
    with pytest.raises(FixtureEntryError) as raised:
        _parse(_page(_entry(AB=MARKER)))
    shown = _texts(raised.value)
    match = re.search(r"the raw status (.*) is not in the status table", raised.value.message)
    assert match is not None
    assert len(match.group(1)) <= SHOWN_LIMIT
    assert MARKER not in shown
    assert HEAD not in shown


def test_the_kickoff_value_shown_in_a_kickoff_error_is_cut_and_never_the_whole_marker() -> None:
    with pytest.raises(FixtureEntryError) as raised:
        _parse(_page(_entry(AD=MARKER)))
    shown = _texts(raised.value)  # also the cause, which names the same value
    match = re.search(r"kickoff value (.*) is not 10 ASCII digits", raised.value.message)
    assert match is not None
    assert len(match.group(1)) <= SHOWN_LIMIT
    assert MARKER not in shown
    assert HEAD not in shown


def test_a_marker_in_every_field_at_once_never_reaches_a_message() -> None:
    fields = {key: MARKER for key in ("AB", "AD", "AE", "AF", "PX", "PY", "ER", "ADE", "CX")}
    with pytest.raises(SourceError) as raised:
        _parse(_page(_entry(AA=MARKER, **fields)))
    assert MARKER not in _texts(raised.value)
