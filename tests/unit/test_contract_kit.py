"""The contract test kit proves itself (A06b-2b parts 1 to 3).

EVERYTHING HERE IS MADE UP. The parsers below read an INVENTED format (`{"matches": [...]}`) that
no real source uses; the sample files are written into temporary folders with made-up bodies.
Nothing here says anything about a real source or a real sample, and no file under
tests/fixtures is read or written. The point is the kit itself: a good made-up parser passes
rules 1 to 5, and a deliberately broken made-up parser for each rule is caught by exactly its own
rule, with the rule and the sample file named in the message.
"""

import contextlib
import hashlib
import inspect
import itertools
import json
import socket
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated, Any

import pytest
from pydantic import BaseModel, ConfigDict, Field

from fanfeed.domain.common import DomainModel
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceEmptyResultError
from fanfeed.sources.fetch.curl_fetcher import CurlFetcher
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.fetch.resilient import ResilientFetcher
from fanfeed.sources.parsing import (
    Capability,
    Parser,
    ParseResult,
    build_result,
    changed_format,
    empty_result,
)
from fanfeed.sources.records import LiveStateRecord, MatchRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.sample_listing import SampleFile, list_samples
from tests.contract_kit import (
    RULES,
    ContractKitSetupError,
    ContractViolation,
    NetworkAccessError,
    Outcome,
    Rule,
    RuleCase,
    check_parser_contract,
    describe_difference,
    find_naive_datetimes,
    is_naive,
    network_blocked,
    run_parser,
)

SOURCE = Source.FLASHSCORE
CAPABILITY = Capability.LIVE_STATE
GOOD_BODY = b'{"MADE_UP": true, "matches": ["m1", "m2", "m3"]}'
TRICKY_BODY = b'{"MADE_UP": true, "TRICKY": true, "matches": ["t1", "t2"]}'
FIRST_NAME = "live_list_live_20261130-120000.json"
SECOND_NAME = "live_list_live_20261130-120100.json"

# The kit's own rules 1 and 2. Tests of part 1 that restrict the run to these two use them, so a
# rule added by a later part cannot change what they prove. Tests of the default run use RULES.
RULES_1_AND_2 = tuple(rule for rule in RULES if rule.number in (1, 2))

# Made up: a counter that never gives the same number twice.
_CALL_NUMBER = itertools.count(1)


# ---- made-up parsers (MADE UP: they read an invented format) ------------------------------------


def _matches(raw: RawResponse) -> list[str]:
    """MADE UP. What a careful made-up parser does first: check the content type (the made-up
    format is JSON), then read the made-up `matches` list. Bad JSON or a missing key raises
    ValueError or KeyError, which `parse_response` turns into the changed-format error."""
    media = raw.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media != "application/json":
        raise changed_format(raw.source, "made up: the content type is not JSON")
    matches: list[str] = json.loads(raw.body)["matches"]
    return matches


def _records(raw: RawResponse, suffix: str = "") -> ParseResult[LiveStateRecord]:
    return build_result(
        raw,
        [
            LiveStateRecord(
                source=raw.source,
                fetched_at=raw.fetched_at,
                match_id=f"{match}{suffix}",
                status=MatchStatus.LIVE,
            )
            for match in _matches(raw)
        ],
    )


def made_up_good_parser(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """MADE UP. Pure: the records depend only on the body."""
    return _records(raw)


def made_up_nondeterministic_parser(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """MADE UP and BROKEN on purpose (rule 1): the output changes with every call."""
    return _records(raw, suffix=f"-{next(_CALL_NUMBER)}")


def made_up_flaky_on_tricky_samples_parser(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """MADE UP and BROKEN on purpose (rule 1), but only on bodies that contain TRICKY."""
    return _records(raw, suffix=f"-{next(_CALL_NUMBER)}" if b"TRICKY" in raw.body else "")


def made_up_network_parser(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """MADE UP and BROKEN on purpose (rule 2): it opens a connection. The kit's guard stops it
    (and `.invalid` never resolves), so no packet is ever sent. It reads its input first, so
    damaged input still ends in the changed-format error and only rule 2 is broken."""
    result = _records(raw)
    socket.create_connection(("example.invalid", 80), timeout=1)
    return result


def made_up_error_swallowing_network_parser(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """MADE UP and BROKEN on purpose (rule 2): it uses the network, hides the failure and goes
    on. Its output is fine and the same every time, so only the attempt gives it away."""
    with contextlib.suppress(Exception):
        urllib.request.urlopen("http://example.invalid/", timeout=1)
    return _records(raw)


def made_up_fetching_parser(fetcher: ReplayFetcher) -> Parser[LiveStateRecord]:
    """MADE UP and BROKEN on purpose (rule 2): a parser that calls a fetcher it was handed."""

    def parse(raw: RawResponse) -> ParseResult[LiveStateRecord]:
        result = _records(raw)  # damaged input ends here, in the changed-format error
        # The guard makes this call fail at once; the line after it is never reached.
        pending = fetcher.fetch(FetchRequest(source=raw.source, url="https://example.invalid/more"))
        pending.close()
        return result

    return parse


def made_up_empty_parser(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """MADE UP. A parse that ends in a valid result with no records."""
    return empty_result(raw)


def made_up_steady_error_parser(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """MADE UP. It never understands the data and says so the same way every time."""
    raise changed_format(raw.source, "made up: no 'matches' list")


def made_up_changing_error_parser(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """MADE UP and BROKEN on purpose (rule 1): the error text changes with every call."""
    raise changed_format(raw.source, f"made up complaint number {next(_CALL_NUMBER)}")


def made_up_crashing_parser(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """MADE UP. A bug: it fails with an exception that is not a typed source error, every time.
    It also crashes on damaged input, so rule 3 (and only rule 3) finds it."""
    raise ZeroDivisionError("made up bug")


def made_up_silent_on_empty_parser(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """MADE UP and BROKEN on purpose (rule 3, empty body): an empty body is a silent success
    with no records. Every other input is handled like the good parser does."""
    if not raw.body:
        return empty_result(raw)
    return _records(raw)


def made_up_silent_on_truncated_parser(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """MADE UP and BROKEN on purpose (rule 3, truncated JSON): a body that is not valid JSON is
    swallowed and gives an empty result. An empty body and a wrong type still raise."""
    if raw.body:
        try:
            json.loads(raw.body)
        except ValueError:
            return empty_result(raw)
    return _records(raw)


def made_up_ignores_content_type_parser(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """MADE UP and BROKEN on purpose (rule 3, wrong content type): it never looks at the content
    type. Bad JSON and an empty body still raise (through `json.loads`)."""
    matches = json.loads(raw.body)["matches"]
    return build_result(
        raw,
        [
            LiveStateRecord(
                source=raw.source,
                fetched_at=raw.fetched_at,
                match_id=str(match),
                status=MatchStatus.LIVE,
            )
            for match in matches
        ],
    )


def made_up_empty_result_error_parser(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """MADE UP and BROKEN on purpose (rule 3): an empty body raises a typed source error, but the
    wrong one (`SourceEmptyResultError`, not the changed-format error)."""
    if not raw.body:
        raise SourceEmptyResultError(raw.source, "made up: nothing to read")
    return _records(raw)


class MadeUpInner(DomainModel):
    """MADE UP. A nested model whose time is a plain `datetime`, so it ALLOWS a naive one (the
    real records reject it). It exists only to hide a time one level down."""

    at: datetime


class MadeUpTimedRecord(MatchRecord):
    """MADE UP. A record with times nested in a model and in a tuple."""

    inner: MadeUpInner
    others: tuple[datetime, ...] = ()


def _timed_records(
    raw: RawResponse, inner_time: datetime, other_time: datetime
) -> ParseResult[MadeUpTimedRecord]:
    return build_result(
        raw,
        [
            MadeUpTimedRecord(
                source=raw.source,
                fetched_at=raw.fetched_at,
                match_id=match,
                inner=MadeUpInner(at=inner_time),
                others=(other_time,),
            )
            for match in _matches(raw)
        ],
    )


def made_up_naive_datetime_parser(raw: RawResponse) -> ParseResult[MadeUpTimedRecord]:
    """MADE UP and BROKEN on purpose (rule 4): a naive time inside a nested model, and another
    one in a tuple. The result header and the records' `fetched_at` are fine."""
    return _timed_records(raw, datetime(2026, 11, 30, 12, 0), datetime(2026, 11, 30, 13, 0))


def made_up_nested_aware_parser(raw: RawResponse) -> ParseResult[MadeUpTimedRecord]:
    """MADE UP and GOOD: the same nested shape, with every time timezone-aware."""
    return _timed_records(
        raw, datetime(2026, 11, 30, 12, 0, tzinfo=UTC), datetime(2026, 11, 30, 13, 0, tzinfo=UTC)
    )


class MadeUpCounter(DomainModel):
    """MADE UP. A nested model with a rule (`count` is zero or more), to hide a bad value one
    level down in a record."""

    count: Annotated[int, Field(strict=True, ge=0)]


class MadeUpCountedRecord(MatchRecord):
    """MADE UP. A record whose nested model holds the number."""

    inner: MadeUpCounter


def _invalid_live_state(raw: RawResponse, number: int, **fields: Any) -> LiveStateRecord:
    """MADE UP. A `LiveStateRecord` that skipped validation (`model_construct`), so a value the
    real model rejects can be put in. Such a record is the only way to get an invalid one."""
    return LiveStateRecord.model_construct(
        source=raw.source,
        fetched_at=raw.fetched_at,
        match_id=f"bad{number}",
        status=MatchStatus.LIVE,
        **fields,
    )


def made_up_invalid_record_parser(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """MADE UP and BROKEN on purpose (rule 5): the first record skipped validation and holds a
    minute below zero. It reads its input first, so damaged input still ends in the
    changed-format error; it is steady, offline and timezone-aware, so only rule 5 is broken."""
    good = _records(raw).records
    return build_result(raw, [_invalid_live_state(raw, 0, minute=-7), *good])


def made_up_invalid_records_parser(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """MADE UP and BROKEN on purpose (rule 5): five invalid records of three different kinds
    (a field rule, a rule about two fields together, a rule about three fields), to show how
    the failure line is cut. Damaged input still ends in the changed-format error."""
    _matches(raw)
    bad = [
        _invalid_live_state(raw, 0, minute=-7),
        _invalid_live_state(raw, 1, home_score=2),
        _invalid_live_state(raw, 2, added_time=3),
        _invalid_live_state(raw, 3, minute=-8, home_score=2),
        _invalid_live_state(raw, 4, minute=-9, home_score=1, away_score=-2),
    ]
    return build_result(raw, bad)


def made_up_invalid_nested_parser(raw: RawResponse) -> ParseResult[MadeUpCountedRecord]:
    """MADE UP and BROKEN on purpose (rule 5): the bad value is inside a nested model that
    skipped validation. The outer record accepts the inner model as it is, so only a second
    look at the whole record finds it."""
    return build_result(
        raw,
        [
            MadeUpCountedRecord(
                source=raw.source,
                fetched_at=raw.fetched_at,
                match_id=match,
                inner=MadeUpCounter.model_construct(count=-3),
            )
            for match in _matches(raw)
        ],
    )


def made_up_not_a_record_parser(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """MADE UP and BROKEN on purpose (rule 5): the result holds an object that is not a record
    model at all (it only has the two fields `ParseResult` looks at)."""
    _matches(raw)
    impostor: Any = SimpleNamespace(source=raw.source, fetched_at=raw.fetched_at)
    return build_result(raw, [impostor])


def made_up_two_rules_broken_parser(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """MADE UP and BROKEN on purpose (rules 1 AND 5): the output changes with every call and
    one record is invalid, to show that the report lists every failure."""
    good = _records(raw, suffix=f"-{next(_CALL_NUMBER)}").records
    return build_result(raw, [_invalid_live_state(raw, 0, minute=-7), *good])


# ---- made-up sample files in a temporary folder -------------------------------------------------


def put(fixtures: Path, name: str, body: bytes, source: Source = SOURCE) -> Path:
    folder = fixtures / source.value
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(body)
    return path


def snapshot(folder: Path) -> dict[str, tuple[str, int, int]]:
    result: dict[str, tuple[str, int, int]] = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            stat = path.stat()
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            result[path.relative_to(folder).as_posix()] = (digest, stat.st_size, stat.st_mtime_ns)
    return result


@pytest.fixture
def samples(fixtures_dir: Path) -> tuple[SampleFile, ...]:
    """Two made-up samples of one made-up source."""
    put(fixtures_dir, FIRST_NAME, GOOD_BODY)
    put(fixtures_dir, SECOND_NAME, GOOD_BODY)
    return list_samples(fixtures_dir, SOURCE)


def failed_numbers(violation: ContractViolation) -> set[int]:
    return {failure.rule.number for failure in violation.failures}


# ---- the rule list ------------------------------------------------------------------------------


def test_the_rules_are_numbered_named_and_unique() -> None:
    numbers = [rule.number for rule in RULES]
    assert numbers == [1, 2, 3, 4, 5]
    assert len(set(numbers)) == len(numbers)
    assert len({rule.name for rule in RULES}) == len(RULES)
    assert all(rule.name and rule.description for rule in RULES)
    assert [rule.name for rule in RULES_1_AND_2] == ["same-input-same-output", "no-network"]
    assert [rule.name for rule in RULES[2:4]] == [
        "malformed-input-is-changed-format",
        "no-naive-datetimes",
    ]
    assert RULES[4].name == "records-validate"


def test_a_rule_needs_a_positive_number_a_name_and_a_description() -> None:
    def check(case: RuleCase) -> str | None:
        return None

    with pytest.raises(ValueError, match="number"):
        Rule(number=0, name="x", description="x", check=check)
    with pytest.raises(ValueError, match="name"):
        Rule(number=5, name=" ", description="x", check=check)
    with pytest.raises(ValueError, match="description"):
        Rule(number=5, name="x", description="", check=check)


# ---- the good made-up parser --------------------------------------------------------------------


def test_the_good_parser_passes_every_rule_on_every_sample(
    samples: tuple[SampleFile, ...],
) -> None:
    report = check_parser_contract(made_up_good_parser, CAPABILITY, samples)
    assert report.passed and report.failures == ()
    assert report.source is SOURCE and report.capability is CAPABILITY
    assert report.sample_names == (FIRST_NAME, SECOND_NAME)
    assert report.rule_numbers == tuple(rule.number for rule in RULES)
    assert {1, 2, 3, 4, 5} <= set(report.rule_numbers)
    assert report.checks == len(RULES) * 2


def test_the_samples_reach_the_parser_unchanged_and_stay_unchanged(
    fixtures_dir: Path, samples: tuple[SampleFile, ...]
) -> None:
    seen: list[RawResponse] = []

    def spy(raw: RawResponse) -> ParseResult[LiveStateRecord]:
        seen.append(raw)
        return _records(raw)

    before = snapshot(fixtures_dir)
    # Rules 1 and 2 give the parser the sample as it is. Rule 3 gives it damaged copies: the
    # next test covers that.
    check_parser_contract(spy, CAPABILITY, samples, rules=RULES_1_AND_2)
    assert snapshot(fixtures_dir) == before
    assert seen, "the parser was never called"
    by_time = {sample.taken_at: sample for sample in samples}
    for raw in seen:
        sample = by_time[raw.fetched_at]
        assert raw.body == sample.path.read_bytes() == GOOD_BODY
        assert raw.source is SOURCE and raw.status == 200
        assert raw.headers == {"content-type": "application/json"}


# ---- rule 1 -------------------------------------------------------------------------------------


def test_a_nondeterministic_parser_is_caught_by_rule_1_and_only_rule_1(
    samples: tuple[SampleFile, ...],
) -> None:
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(
            made_up_nondeterministic_parser, CAPABILITY, samples, rules=RULES_1_AND_2
        )
    assert failed_numbers(caught.value) == {1}
    assert len(caught.value.failures) == len(samples)


def test_the_message_names_the_rule_the_sample_file_and_the_field_but_no_value(
    samples: tuple[SampleFile, ...],
) -> None:
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(
            made_up_nondeterministic_parser, CAPABILITY, samples, rules=RULES_1_AND_2
        )
    text = str(caught.value)
    assert "rule 1 (same input twice gives equal output)" in text
    assert f"flashscore/{FIRST_NAME}" in text and f"flashscore/{SECOND_NAME}" in text
    assert "record 0 differs between the two calls in: match_id" in text
    assert "m1-" not in text  # the message shows field names, never a value from the data
    assert "2 of 4 checks failed" in text


def test_only_the_samples_that_break_a_rule_are_named(fixtures_dir: Path) -> None:
    put(fixtures_dir, FIRST_NAME, GOOD_BODY)
    put(fixtures_dir, SECOND_NAME, TRICKY_BODY)
    found = list_samples(fixtures_dir, SOURCE)
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(
            made_up_flaky_on_tricky_samples_parser, CAPABILITY, found, rules=RULES_1_AND_2
        )
    assert [(f.rule.number, f.sample_name) for f in caught.value.failures] == [(1, SECOND_NAME)]
    assert FIRST_NAME not in str(caught.value)


def test_a_typed_error_is_an_output_too(samples: tuple[SampleFile, ...]) -> None:
    # The same error every time is equal output (these two rules do not judge success).
    report = check_parser_contract(
        made_up_steady_error_parser, CAPABILITY, samples, rules=RULES_1_AND_2
    )
    assert report.passed
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(
            made_up_changing_error_parser, CAPABILITY, samples, rules=RULES_1_AND_2
        )
    assert failed_numbers(caught.value) == {1}
    assert "raised SourceFormatError" in str(caught.value)


def test_a_crash_is_the_same_output_when_it_repeats_and_its_message_is_never_shown(
    samples: tuple[SampleFile, ...],
) -> None:
    # Whether a parser may crash is not rule 1 or 2; a later rule can judge it.
    report = check_parser_contract(
        made_up_crashing_parser, CAPABILITY, samples, rules=RULES_1_AND_2
    )
    assert report.passed
    outcome = run_parser(made_up_crashing_parser, _one_response())
    assert outcome.crashed and outcome.error_type == "ZeroDivisionError"
    assert outcome.error_text is None and "made up bug" not in outcome.summary()


# ---- rule 2 -------------------------------------------------------------------------------------


def test_a_parser_that_uses_the_network_is_caught_by_rule_2_and_only_rule_2(
    samples: tuple[SampleFile, ...],
) -> None:
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(made_up_network_parser, CAPABILITY, samples, rules=RULES_1_AND_2)
    assert failed_numbers(caught.value) == {2}
    text = str(caught.value)
    assert "rule 2 (the parser never touches the network)" in text
    assert "socket.create_connection" in text and FIRST_NAME in text


def test_a_parser_that_hides_the_network_failure_is_still_caught_by_rule_2(
    samples: tuple[SampleFile, ...],
) -> None:
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(
            made_up_error_swallowing_network_parser, CAPABILITY, samples, rules=RULES_1_AND_2
        )
    assert failed_numbers(caught.value) == {2}


def test_a_parser_that_calls_a_fetcher_is_caught_by_rule_2_and_only_rule_2(
    fixtures_dir: Path, samples: tuple[SampleFile, ...]
) -> None:
    handed_over = ReplayFetcher(fixtures_dir, SOURCE, ReplaySelection(what="live_list"))
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(
            made_up_fetching_parser(handed_over), CAPABILITY, samples, rules=RULES_1_AND_2
        )
    assert failed_numbers(caught.value) == {2}
    assert "ReplayFetcher.fetch" in str(caught.value)
    assert handed_over.requests == ()  # the call never got through


# ---- rule 3 -------------------------------------------------------------------------------------


def test_rule_3_gives_the_parser_three_damaged_copies_and_leaves_the_files_alone(
    fixtures_dir: Path, samples: tuple[SampleFile, ...]
) -> None:
    seen: list[RawResponse] = []

    def spy(raw: RawResponse) -> ParseResult[LiveStateRecord]:
        seen.append(raw)
        return _records(raw)

    before = snapshot(fixtures_dir)
    report = check_parser_contract(spy, CAPABILITY, samples)
    assert report.passed
    assert snapshot(fixtures_dir) == before
    empty = [raw for raw in seen if raw.body == b""]
    cut = [raw for raw in seen if raw.body and raw.body != GOOD_BODY]
    wrong_type = [raw for raw in seen if raw.headers["content-type"] != "application/json"]
    assert len(empty) == len(cut) == len(wrong_type) == len(samples)
    for raw in empty + cut + wrong_type:  # only the named thing is changed
        assert raw.status == 200 and raw.source is SOURCE
        assert raw.url == "https://replay.invalid/contract-kit"
        assert raw.fetched_at in {sample.taken_at for sample in samples}
    assert all(raw.body == GOOD_BODY[: len(GOOD_BODY) // 2] for raw in cut)
    assert all(raw.body == GOOD_BODY for raw in wrong_type)
    assert all(raw.headers == {"content-type": "image/png"} for raw in wrong_type)
    assert all(raw.headers == {"content-type": "application/json"} for raw in empty + cut)


@pytest.mark.parametrize(
    ("name", "body"),
    [
        ("fixtures_na_20261130-120000.html", b"<html>made up</html>"),
        ("fixtures_na_20261130-120000.json", b"1234"),  # half of it, 12, is valid JSON too
    ],
    ids=["html sample", "bare json value"],
)
def test_the_truncated_json_case_is_left_out_when_it_does_not_apply(
    fixtures_dir: Path, name: str, body: bytes
) -> None:
    put(fixtures_dir, name, body)
    found = list_samples(fixtures_dir, SOURCE)
    assert [sample.name for sample in found] == [name]
    seen: list[RawResponse] = []

    def spy(raw: RawResponse) -> ParseResult[LiveStateRecord]:
        seen.append(raw)
        return made_up_steady_error_parser(raw)

    assert check_parser_contract(spy, CAPABILITY, found).passed
    # rule 1 twice, rule 2 once, rule 3 twice (empty body, wrong type), rule 4 once, rule 5 once
    assert len(seen) == 7
    assert not any(raw.body and raw.body != body for raw in seen)


def test_a_parser_that_is_silent_on_an_empty_body_is_caught_by_rule_3_and_only_rule_3(
    samples: tuple[SampleFile, ...],
) -> None:
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(made_up_silent_on_empty_parser, CAPABILITY, samples)
    assert failed_numbers(caught.value) == {3}
    assert len(caught.value.failures) == len(samples)
    text = str(caught.value)
    assert "rule 3 (empty, truncated or wrong-type input raises the changed-format error)" in text
    assert f"flashscore/{FIRST_NAME}" in text and f"flashscore/{SECOND_NAME}" in text
    assert "empty body: the parser gave a result with 0 records" in text
    assert "truncated JSON:" not in text and "wrong content type:" not in text


def test_a_parser_that_swallows_truncated_json_fails_only_that_sub_case(
    samples: tuple[SampleFile, ...],
) -> None:
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(made_up_silent_on_truncated_parser, CAPABILITY, samples)
    assert failed_numbers(caught.value) == {3}
    text = str(caught.value)
    assert "truncated JSON: the parser gave a result with 0 records" in text
    assert "empty body:" not in text and "wrong content type:" not in text


def test_a_parser_that_ignores_the_content_type_fails_only_that_sub_case(
    samples: tuple[SampleFile, ...],
) -> None:
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(made_up_ignores_content_type_parser, CAPABILITY, samples)
    assert failed_numbers(caught.value) == {3}
    text = str(caught.value)
    assert "wrong content type: the parser gave a result with 3 records" in text
    assert "empty body:" not in text and "truncated JSON:" not in text


def test_a_typed_error_that_is_not_the_changed_format_error_fails_rule_3(
    samples: tuple[SampleFile, ...],
) -> None:
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(made_up_empty_result_error_parser, CAPABILITY, samples)
    assert failed_numbers(caught.value) == {3}
    assert "empty body: the parser raised SourceEmptyResultError" in str(caught.value)
    assert "made up: nothing to read" in str(caught.value)  # the error text is safe, so it is shown


def test_a_crash_on_damaged_input_fails_rule_3_and_names_the_type_only(
    samples: tuple[SampleFile, ...],
) -> None:
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(made_up_crashing_parser, CAPABILITY, samples)
    assert failed_numbers(caught.value) == {3}
    text = str(caught.value)
    for label in ("empty body", "truncated JSON", "wrong content type"):
        assert f"{label}: the parser crashed with ZeroDivisionError" in text
    assert "made up bug" not in text


def test_a_parser_that_always_raises_the_changed_format_error_passes_rule_3_and_rule_4(
    samples: tuple[SampleFile, ...],
) -> None:
    assert check_parser_contract(made_up_steady_error_parser, CAPABILITY, samples).passed


# ---- rule 4 -------------------------------------------------------------------------------------


def test_a_naive_datetime_in_a_nested_record_is_caught_by_rule_4_and_only_rule_4(
    samples: tuple[SampleFile, ...],
) -> None:
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(made_up_naive_datetime_parser, CAPABILITY, samples)
    assert failed_numbers(caught.value) == {4}
    assert len(caught.value.failures) == len(samples)
    text = str(caught.value)
    assert "rule 4 (no naive datetimes in the result) failed on flashscore/" in text
    assert f"flashscore/{FIRST_NAME}" in text and f"flashscore/{SECOND_NAME}" in text
    assert (
        "6 naive datetimes in the result, at: result.records[0].inner.at, "
        "result.records[0].others[0], result.records[1].inner.at and 3 more"
    ) in text
    assert "2026-11-30" not in text and "12:00" not in text  # paths only, never a value


def test_nested_times_that_are_all_aware_pass_every_rule(samples: tuple[SampleFile, ...]) -> None:
    report = check_parser_contract(made_up_nested_aware_parser, CAPABILITY, samples)
    assert report.passed and report.rule_numbers == tuple(rule.number for rule in RULES)


class _NoOffset(tzinfo):
    """MADE UP. A time zone that gives no offset: a datetime with it is still naive."""

    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        return None

    def dst(self, dt: datetime | None) -> timedelta | None:
        return None

    def tzname(self, dt: datetime | None) -> str | None:
        return None


@dataclass
class _Holder:
    when: datetime
    items: list[Any]


class _Loose(BaseModel):
    model_config = ConfigDict(extra="allow")
    at: datetime


def test_the_finder_walks_dataclasses_dicts_lists_tuples_sets_and_extra_fields() -> None:
    naive = datetime(2026, 1, 1)
    aware = datetime(2026, 1, 1, tzinfo=UTC)
    holder = _Holder(when=naive, items=[aware, {"k": naive}, (naive, aware), {naive}])
    assert find_naive_datetimes(holder, "x") == [
        "x.when",
        "x.items[1]{value}",
        "x.items[2][0]",
        "x.items[3][]",
    ]
    assert find_naive_datetimes(_Loose(at=aware, spare=naive)) == ["result.spare"]
    assert find_naive_datetimes(_Loose(at=aware)) == []
    assert find_naive_datetimes({naive: aware}) == ["result{key}"]
    assert find_naive_datetimes("2026-01-01") == [] and find_naive_datetimes(None) == []


def test_the_finder_treats_a_zone_without_an_offset_as_naive_and_survives_a_cycle() -> None:
    odd = datetime(2026, 1, 1, tzinfo=_NoOffset())
    assert is_naive(odd) and not is_naive(datetime(2026, 1, 1, tzinfo=UTC))
    assert find_naive_datetimes(odd) == ["result"]
    loop: list[Any] = []
    loop.append(loop)
    loop.append(datetime(2026, 1, 1))
    assert find_naive_datetimes(loop) == ["result[1]"]


# ---- rule 5 -------------------------------------------------------------------------------------


def test_an_invalid_record_is_caught_by_rule_5_and_only_rule_5(
    samples: tuple[SampleFile, ...],
) -> None:
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(made_up_invalid_record_parser, CAPABILITY, samples)
    assert failed_numbers(caught.value) == {5}
    assert len(caught.value.failures) == len(samples)
    text = str(caught.value)
    assert "rule 5 (every record validates against its model) failed on flashscore/" in text
    assert f"flashscore/{FIRST_NAME}" in text and f"flashscore/{SECOND_NAME}" in text
    assert (
        "invalid records (1 of 4): record 0 (LiveStateRecord): minute [greater_than_equal]"
    ) in text
    assert "-7" not in text  # the failing field and the error kind are shown, never the value


def test_rule_5_names_the_field_inside_a_nested_model_that_skipped_validation(
    samples: tuple[SampleFile, ...],
) -> None:
    # The outer record accepts the inner model as it is, so the real constructor does not look
    # inside it again. Rule 5 reads the whole record back and does.
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(made_up_invalid_nested_parser, CAPABILITY, samples)
    assert failed_numbers(caught.value) == {5}
    text = str(caught.value)
    assert "invalid records (3 of 3): record 0 (MadeUpCountedRecord): " in text
    assert "inner [greater_than_equal]" in text
    assert "count" not in text and "-3" not in text  # only the top-level field is named


def test_rule_5_cuts_a_long_failure_line_and_labels_a_whole_record_error(
    samples: tuple[SampleFile, ...],
) -> None:
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(made_up_invalid_records_parser, CAPABILITY, samples)
    assert failed_numbers(caught.value) == {5}
    text = str(caught.value)
    assert "invalid records (5 of 5): " in text
    assert "record 0 (LiveStateRecord): minute [greater_than_equal]" in text
    # a rule about two fields together belongs to no single field
    assert "record 1 (LiveStateRecord): (the whole record) [value_error]" in text
    assert "record 2 (LiveStateRecord): (the whole record) [value_error]" in text
    assert "record 3" not in text and "record 4" not in text
    assert "and 2 more records" in text
    assert "-8" not in text and "-9" not in text and "-2" not in text


def test_rule_5_names_every_failing_field_of_a_record_but_shows_three(
    samples: tuple[SampleFile, ...],
) -> None:
    def parse(raw: RawResponse) -> ParseResult[LiveStateRecord]:
        _matches(raw)
        bad = _invalid_live_state(raw, 0, minute=-1, added_time=0, home_score=-1, away_score=-1)
        return build_result(raw, [bad])

    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(parse, CAPABILITY, samples)
    assert failed_numbers(caught.value) == {5}
    assert (
        "invalid records (1 of 1): record 0 (LiveStateRecord): minute [greater_than_equal], "
        "added_time [greater_than_equal], home_score [greater_than_equal] and 1 more"
    ) in str(caught.value)


def test_a_result_object_that_is_not_a_record_model_fails_rule_5(
    samples: tuple[SampleFile, ...],
) -> None:
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(made_up_not_a_record_parser, CAPABILITY, samples)
    assert failed_numbers(caught.value) == {5}
    text = str(caught.value)
    assert "record 0 (SimpleNamespace): it is a SimpleNamespace, not a source record model" in text


def test_rule_5_passes_valid_records_an_empty_result_and_an_error_ending(
    samples: tuple[SampleFile, ...],
) -> None:
    only_rule_5 = tuple(rule for rule in RULES if rule.number == 5)
    assert check_parser_contract(made_up_good_parser, CAPABILITY, samples, rules=only_rule_5).passed
    assert check_parser_contract(
        made_up_nested_aware_parser, CAPABILITY, samples, rules=only_rule_5
    ).passed
    # A parse that ends in an error has no result, and a result with no records has nothing to
    # check: rule 5 passes both (rules 1 and 3 judge errors).
    assert check_parser_contract(
        made_up_steady_error_parser, CAPABILITY, samples, rules=only_rule_5
    ).passed
    assert check_parser_contract(
        made_up_empty_parser, CAPABILITY, samples, rules=only_rule_5
    ).passed


# ---- the full five-rule run ---------------------------------------------------------------------


def test_the_entry_point_is_called_exactly_as_in_part_1() -> None:
    parameters = inspect.signature(check_parser_contract).parameters
    assert list(parameters) == ["parser", "capability", "samples", "rules", "url"]
    assert [name for name, p in parameters.items() if p.kind is p.KEYWORD_ONLY] == ["rules", "url"]
    assert parameters["rules"].default is RULES


def test_the_full_five_rule_run_passes_the_good_parser_and_each_broken_one_fails_only_its_rule(
    samples: tuple[SampleFile, ...],
) -> None:
    broken: tuple[tuple[int, Parser[Any]], ...] = (
        (1, made_up_nondeterministic_parser),
        (2, made_up_network_parser),
        (3, made_up_silent_on_empty_parser),
        (4, made_up_naive_datetime_parser),
        (5, made_up_invalid_record_parser),
    )
    assert [number for number, _ in broken] == [rule.number for rule in RULES] == [1, 2, 3, 4, 5]

    report = check_parser_contract(made_up_good_parser, CAPABILITY, samples)
    assert report.passed and report.failures == ()
    assert report.rule_numbers == (1, 2, 3, 4, 5)
    assert report.checks == 5 * len(samples)

    for number, parser in broken:
        with pytest.raises(ContractViolation) as caught:
            check_parser_contract(parser, CAPABILITY, samples)
        violation = caught.value
        assert failed_numbers(violation) == {number}
        assert violation.report.rule_numbers == (1, 2, 3, 4, 5)
        assert [failure.sample_name for failure in violation.failures] == [
            sample.name for sample in samples
        ]  # the rule fails on every sample here, and each one is named
        for sample in samples:
            assert f"rule {number} (" in str(violation)
            assert f"failed on flashscore/{sample.name}" in str(violation)


def test_the_report_lists_every_failure_not_only_the_first(
    samples: tuple[SampleFile, ...],
) -> None:
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(made_up_two_rules_broken_parser, CAPABILITY, samples)
    violation = caught.value
    assert failed_numbers(violation) == {1, 5}
    # rule 1 and rule 5, each on both samples: 4 of the 10 checks (5 rules, 2 samples)
    assert [(f.rule.number, f.sample_name) for f in violation.failures] == [
        (1, FIRST_NAME),
        (1, SECOND_NAME),
        (5, FIRST_NAME),
        (5, SECOND_NAME),
    ]
    lines = str(violation).splitlines()
    assert lines[0] == "parser contract: 4 of 10 checks failed (flashscore, live_state)"
    assert len(lines) == 5
    assert all(line.startswith("  rule ") for line in lines[1:])


# ---- the earlier broken parsers, now against all the rules --------------------------------------


@pytest.mark.parametrize(
    ("parser", "rule_number"),
    [
        (made_up_nondeterministic_parser, 1),
        (made_up_changing_error_parser, 1),
        (made_up_network_parser, 2),
        (made_up_error_swallowing_network_parser, 2),
    ],
    ids=["nondeterministic", "changing error", "network", "hidden network failure"],
)
def test_each_part_1_broken_parser_is_still_caught_by_exactly_its_own_rule(
    samples: tuple[SampleFile, ...], parser: Parser[LiveStateRecord], rule_number: int
) -> None:
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(parser, CAPABILITY, samples)  # the default run: rules 1 to 5
    assert failed_numbers(caught.value) == {rule_number}


def test_the_fetching_parser_is_caught_by_exactly_rule_2_in_the_full_run(
    fixtures_dir: Path, samples: tuple[SampleFile, ...]
) -> None:
    handed_over = ReplayFetcher(fixtures_dir, SOURCE, ReplaySelection(what="live_list"))
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(made_up_fetching_parser(handed_over), CAPABILITY, samples)
    assert failed_numbers(caught.value) == {2}
    assert handed_over.requests == ()


def test_the_broken_parsers_of_every_rule_are_each_caught_by_exactly_one_rule(
    samples: tuple[SampleFile, ...],
) -> None:
    broken: dict[int, Parser[Any]] = {
        1: made_up_nondeterministic_parser,
        2: made_up_network_parser,
        3: made_up_silent_on_empty_parser,
        4: made_up_naive_datetime_parser,
        5: made_up_invalid_record_parser,
    }
    assert set(broken) == {rule.number for rule in RULES}  # a new rule needs a broken parser here
    for number, parser in broken.items():
        with pytest.raises(ContractViolation) as caught:
            check_parser_contract(parser, CAPABILITY, samples)
        assert failed_numbers(caught.value) == {number}
    assert check_parser_contract(made_up_good_parser, CAPABILITY, samples).passed


# ---- adding a rule, setup mistakes, where the kit can be called from ----------------------------


def test_a_new_rule_runs_without_any_change_to_the_call(samples: tuple[SampleFile, ...]) -> None:
    def at_least_four_records(case: RuleCase) -> str | None:
        outcome = case.run_parser()
        count = 0 if outcome.result is None else len(outcome.result.records)
        assert case.capability is CAPABILITY and case.source is SOURCE
        return None if count >= 4 else f"made up rule: wanted at least 4 records, got {count}"

    extra = Rule(
        number=99,
        name="made-up-extra",
        description="made up: four records",
        check=at_least_four_records,
    )
    with pytest.raises(ContractViolation) as caught:
        check_parser_contract(made_up_good_parser, CAPABILITY, samples, rules=(*RULES, extra))
    assert failed_numbers(caught.value) == {99}
    assert "rule 99 (made up: four records) failed on" in str(caught.value)
    assert "got 3" in str(caught.value)


def test_no_samples_is_a_setup_error_and_not_a_pass() -> None:
    with pytest.raises(ContractKitSetupError, match="no sample files"):
        check_parser_contract(made_up_good_parser, CAPABILITY, ())


def test_samples_of_two_sources_a_repeated_sample_and_bad_rule_lists_are_setup_errors(
    fixtures_dir: Path, samples: tuple[SampleFile, ...]
) -> None:
    put(fixtures_dir, FIRST_NAME, GOOD_BODY, source=Source.RUBISCORE)
    other = list_samples(fixtures_dir, Source.RUBISCORE)
    with pytest.raises(ContractKitSetupError, match="one source"):
        check_parser_contract(made_up_good_parser, CAPABILITY, (*samples, *other))
    with pytest.raises(ContractKitSetupError, match="twice"):
        check_parser_contract(made_up_good_parser, CAPABILITY, (samples[0], samples[0]))
    with pytest.raises(ContractKitSetupError, match="no rules"):
        check_parser_contract(made_up_good_parser, CAPABILITY, samples, rules=())
    with pytest.raises(ContractKitSetupError, match="same number"):
        check_parser_contract(made_up_good_parser, CAPABILITY, samples, rules=(RULES[0], RULES[0]))
    renamed = Rule(number=50, name=RULES[0].name, description="x", check=RULES[0].check)
    with pytest.raises(ContractKitSetupError, match="same name"):
        check_parser_contract(made_up_good_parser, CAPABILITY, samples, rules=(RULES[0], renamed))


async def test_the_kit_can_be_called_from_inside_a_running_event_loop(
    samples: tuple[SampleFile, ...],
) -> None:
    assert check_parser_contract(made_up_good_parser, CAPABILITY, samples).passed
    with pytest.raises(ContractViolation):
        check_parser_contract(made_up_network_parser, CAPABILITY, samples)


# ---- the network guard --------------------------------------------------------------------------


def test_the_guard_blocks_sockets_and_fetchers_and_records_each_attempt(
    fixtures_dir: Path, samples: tuple[SampleFile, ...]
) -> None:
    replayer = ReplayFetcher(fixtures_dir, SOURCE, ReplaySelection(what="live_list"))
    request = FetchRequest(source=SOURCE, url="https://example.invalid/made-up")
    with network_blocked() as guard:
        with pytest.raises(NetworkAccessError):
            socket.create_connection(("example.invalid", 80))
        with pytest.raises(NetworkAccessError):
            socket.getaddrinfo("example.invalid", 80)
        with pytest.raises(NetworkAccessError):
            socket.gethostbyname("example.invalid")
        with socket.socket() as plain, pytest.raises(NetworkAccessError):
            plain.connect(("127.0.0.1", 9))
        with pytest.raises(NetworkAccessError):
            _ = replayer.fetch(request)
    assert guard.was_used
    assert guard.attempts == [
        "socket.create_connection",
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.socket.connect",
        "ReplayFetcher.fetch",
    ]


def test_the_guard_covers_every_fetcher_class_and_puts_everything_back() -> None:
    saved = (
        CurlFetcher.fetch,
        ResilientFetcher.fetch,
        ReplayFetcher.fetch,
        socket.create_connection,
        socket.getaddrinfo,
        socket.socket.connect,
    )
    with network_blocked():
        assert CurlFetcher.fetch is not saved[0]
        assert ResilientFetcher.fetch is not saved[1]
        assert ReplayFetcher.fetch is not saved[2]
    after = (
        CurlFetcher.fetch,
        ResilientFetcher.fetch,
        ReplayFetcher.fetch,
        socket.create_connection,
        socket.getaddrinfo,
        socket.socket.connect,
    )
    assert after == saved
    with pytest.raises(KeyError), network_blocked():
        raise KeyError("made up")
    assert (ReplayFetcher.fetch, socket.getaddrinfo) == (saved[2], saved[4])


def test_a_guard_sees_only_its_own_attempts_and_a_quiet_guard_stays_quiet() -> None:
    with network_blocked() as quiet:
        pass
    assert not quiet.was_used
    with network_blocked() as outer:
        with network_blocked() as inner, pytest.raises(NetworkAccessError):
            socket.getaddrinfo("example.invalid", 80)
        assert inner.attempts == ["socket.getaddrinfo"]
    assert outer.attempts == []


def test_the_kit_leaves_nothing_patched_even_when_a_parser_fails(
    samples: tuple[SampleFile, ...],
) -> None:
    saved = (ReplayFetcher.fetch, socket.create_connection, socket.socket.connect)
    with pytest.raises(ContractViolation):
        check_parser_contract(made_up_network_parser, CAPABILITY, samples)
    assert (ReplayFetcher.fetch, socket.create_connection, socket.socket.connect) == saved


# ---- outcomes -----------------------------------------------------------------------------------


def _one_response() -> RawResponse:
    return RawResponse(
        source=SOURCE,
        url="https://example.invalid/made-up",
        status=200,
        headers={"content-type": "application/json"},  # the made-up parsers check the type
        body=GOOD_BODY,
        fetched_at=datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
        elapsed_ms=0,
    )


def test_equal_outcomes_have_no_difference_and_different_ones_say_how() -> None:
    raw = _one_response()
    good = run_parser(made_up_good_parser, raw)
    assert describe_difference(good, run_parser(made_up_good_parser, raw)) is None
    error = run_parser(made_up_steady_error_parser, raw)
    assert describe_difference(error, run_parser(made_up_steady_error_parser, raw)) is None
    assert describe_difference(good, error) == (
        "the first call gave a result with 3 records; the second call raised SourceFormatError: "
        "flashscore: the response format changed or is not understood: made up: no 'matches' list"
    )
    fewer = run_parser(lambda r: build_result(r, list(_records(r).records)[:1]), raw)
    assert describe_difference(good, fewer) == (
        "the first call gave 3 records; the second call gave 1"
    )
    assert isinstance(good, Outcome) and good.result is not None
