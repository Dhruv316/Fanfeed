"""The A06b contract kit run on `parse_player_ratings` with the REAL samples (A15b step 2).

The kit (`tests/contract_kit`) is read only here: this file calls `check_parser_contract` and,
for rule 3, passes a changed copy of that one rule (see `RULE_3_EMPTY_BODY` for why). Samples:
the browser-captured match data answer and an early, a middle and the last poll of the same match
(Arsenal v Manchester City). The parser needs the response alone, so no argument is bound. Every
test that needs a real file skips with a reason when it is absent; the files are only read.
"""

import hashlib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Final

import pytest

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import Capability
from fanfeed.sources.rubiscore.ratings_parser import parse_player_ratings
from fanfeed.sources.sample_listing import SampleFile, list_samples
from tests.contract_kit import (
    RULES,
    ContractViolation,
    Rule,
    RuleCase,
    check_parser_contract,
)
from tests.contract_kit.rules import (
    EMPTY_BODY_CASE,
    TRUNCATED_JSON_CASE,
    WRONG_CONTENT_TYPE_CASE,
    _damaged_responses,
)

FIXTURES: Final = Path(__file__).resolve().parents[1] / "fixtures"
RUBISCORE: Final = FIXTURES / "rubiscore"
BROWSER: Final = "match_detail_live_20261129-164103.json"
EARLY: Final = "match_detail_poll_20261129-165212.json"
MIDDLE: Final = "match_detail_poll_20261129-173512.json"
LAST: Final = "match_detail_poll_20261129-183037.json"
NAMES: Final = (BROWSER, EARLY, MIDDLE, LAST)
EXPECTED_RULES: Final[tuple[tuple[int, str], ...]] = (
    (1, "same-input-same-output"),
    (2, "no-network"),
    (3, "malformed-input-is-changed-format"),
    (4, "no-naive-datetimes"),
    (5, "records-validate"),
)
# Rule 3 sub-case that cannot apply to ratings, with the reason (docs/BUILD_LOG.md).
RULE_3_EMPTY_BODY: Final = (
    "the kit wants a SourceFormatError for an empty body on a 200 answer; the A06b table in "
    "parsing.py makes an empty answer a VALID EMPTY RESULT for ratings (ratings may not be "
    "published yet), and the A15b step 1 parser follows it"
)


def _real_sample(name: str) -> SampleFile:
    if not RUBISCORE.is_dir():
        pytest.skip("tests/fixtures/rubiscore is missing: no real samples to run the kit on")
    for state in ("live", "poll"):
        for sample in list_samples(FIXTURES, Source.RUBISCORE, what="match_detail", state=state):
            if sample.name == name:
                return sample
    pytest.skip(f"the real sample {name} is not in tests/fixtures/rubiscore (nothing to run on)")


def _rule_3_for_ratings(stock: Rule) -> Rule:
    """The kit's rule 3 with the empty-body sub-case turned around: an empty body must give a
    valid empty result and never an error or a crash. The other sub-cases are the kit's own."""

    def check(case: RuleCase) -> str | None:
        problems: list[str] = []
        for label, damaged in _damaged_responses(case):
            outcome = case.run_parser_on(damaged)
            if label == EMPTY_BODY_CASE:
                if outcome.result is None or outcome.result.records:
                    problems.append(f"{label}: the parser {outcome.summary()}")
            elif not outcome.format_error:
                problems.append(f"{label}: the parser {outcome.summary()}")
        return "; ".join(problems) or None

    return replace(stock, check=check)


def _rules() -> tuple[Rule, ...]:
    return tuple(_rule_3_for_ratings(rule) if rule.number == 3 else rule for rule in RULES)


@pytest.mark.parametrize("name", NAMES)
def test_the_kit_passes_on_each_real_sample(name: str) -> None:
    sample = _real_sample(name)
    report = check_parser_contract(
        parse_player_ratings, Capability.RATINGS, [sample], rules=_rules()
    )
    assert report.passed
    assert report.failures == ()
    assert report.sample_names == (name,)
    assert report.rule_numbers == tuple(rule.number for rule in RULES)
    assert report.checks == len(RULES)


def test_the_kit_ran_five_rules_on_four_samples_that_is_twenty_checks() -> None:
    total = 0
    for name in NAMES:
        sample = _real_sample(name)
        report = check_parser_contract(
            parse_player_ratings, Capability.RATINGS, [sample], rules=_rules()
        )
        total += report.checks
    assert total == len(RULES) * len(NAMES) == 20


def test_one_kit_run_on_all_four_samples_gives_the_same_twenty_checks() -> None:
    samples = [_real_sample(name) for name in NAMES]
    report = check_parser_contract(
        parse_player_ratings, Capability.RATINGS, samples, rules=_rules()
    )
    assert report.passed
    assert report.sample_names == NAMES
    assert report.checks == 20


def test_the_rules_the_kit_defines_are_the_rules_this_test_expects() -> None:
    assert tuple((rule.number, rule.name) for rule in RULES) == EXPECTED_RULES


def test_the_stock_kit_fails_only_on_the_empty_body_sub_case_of_rule_3() -> None:
    """The stock rule 3 is not weakened for anyone else: run unchanged, it names exactly one
    problem, the empty body, which is the documented difference from the A06b table. The wrong
    content type and the truncated JSON sub-cases pass in the stock kit."""
    for name in NAMES:
        sample = _real_sample(name)
        with pytest.raises(ContractViolation) as caught:
            check_parser_contract(parse_player_ratings, Capability.RATINGS, [sample])
        failures = caught.value.report.failures
        assert [failure.rule.number for failure in failures] == [3]
        message = failures[0].message
        assert EMPTY_BODY_CASE in message
        assert WRONG_CONTENT_TYPE_CASE not in message
        assert TRUNCATED_JSON_CASE not in message
    assert RULE_3_EMPTY_BODY.strip()


@dataclass
class _Seen:
    labels: dict[str, list[str]]


@pytest.mark.parametrize("name", NAMES)
def test_rule_3_builds_all_three_sub_cases_for_these_json_samples(name: str) -> None:
    """Nothing is "not applicable" in the kit for these samples: all three sub-cases are built."""
    sample = _real_sample(name)
    seen = _Seen(labels={})
    stock = next(rule for rule in RULES if rule.number == 3)

    def recording(case: RuleCase) -> str | None:
        seen.labels[case.sample.name] = [label for label, _ in _damaged_responses(case)]
        return None

    check_parser_contract(
        parse_player_ratings,
        Capability.RATINGS,
        [sample],
        rules=(replace(stock, check=recording),),
    )
    assert seen.labels[name] == [EMPTY_BODY_CASE, TRUNCATED_JSON_CASE, WRONG_CONTENT_TYPE_CASE]


def test_the_kit_samples_really_hold_ratings() -> None:
    """The kit is not run on files with nothing in them: each sample gives rating records."""
    for name in NAMES:
        sample = _real_sample(name)
        raw = RawResponse(
            source=Source.RUBISCORE,
            url="https://made-up.invalid/sample",
            status=200,
            headers={"content-type": "application/json"},
            body=sample.path.read_bytes(),
            fetched_at=sample.taken_at,
            elapsed_ms=0,
        )
        result = parse_player_ratings(raw)
        assert len(result.records) > 0, name


def _snapshot() -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(RUBISCORE.iterdir())
        if path.is_file()
    }


def test_the_real_samples_are_unchanged_by_the_kit_run() -> None:
    if not RUBISCORE.is_dir() or not _snapshot():
        pytest.skip("no real samples in tests/fixtures/rubiscore: nothing to compare")
    before = _snapshot()
    for name in NAMES:
        sample = _real_sample(name)
        check_parser_contract(parse_player_ratings, Capability.RATINGS, [sample], rules=_rules())
    assert _snapshot() == before
