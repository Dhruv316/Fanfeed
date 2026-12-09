"""The A06b contract kit run on `parse_match_events` with the REAL samples (A13c step 2).

The kit (`tests/contract_kit`) is read only here: this file calls `check_parser_contract` and,
for rule 3, passes a changed copy of that one rule (see `RULE_3_EMPTY_BODY` for why). Samples:
the finished match (Atletico Madrid v Betis) and the in-play match (Arsenal v Manchester City),
both the `dlie2` answer. Team names are as Flashscore writes them in those answers. Everything
marked MADE UP is invented; the real files are only read and every test that needs one skips with
a reason when it is absent.
"""

import hashlib
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Final

import pytest

from fanfeed.domain.enums import Source
from fanfeed.sources.flashscore.events_parser import parse_match_events
from fanfeed.sources.parsing import Capability, Parser
from fanfeed.sources.records import EventRecord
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
FLASHSCORE: Final = FIXTURES / "flashscore"
FINISHED: Final = "lineups_finished_20261207-105333.json"
LIVE: Final = "match_detail_live_20261129-164504.json"
# file name -> (event id, home name, away name), as in the A13 table and the parser tests.
MATCHES: Final[dict[str, tuple[str, str, str]]] = {
    FINISHED: ("tUkaf7Sj", "Atl. Madrid", "Betis"),
    LIVE: ("Y1N6nuy1", "Arsenal", "Manchester City"),
}
EXPECTED_RULES: Final[tuple[tuple[int, str], ...]] = (
    (1, "same-input-same-output"),
    (2, "no-network"),
    (3, "malformed-input-is-changed-format"),
    (4, "no-naive-datetimes"),
    (5, "records-validate"),
)
# Rule 3 sub-case that cannot apply to match detail, with the reason (docs/BUILD_LOG.md).
RULE_3_EMPTY_BODY: Final = (
    "the kit wants a SourceFormatError for an empty body on a 200 answer; the A06b table in "
    "parsing.py makes an empty answer a VALID EMPTY RESULT for match detail (a match can have no "
    "events yet, and Flashscore answers 204 when nothing changed), and A13c step 1 follows it"
)


def _real_sample(name: str) -> SampleFile:
    if not FLASHSCORE.is_dir():
        pytest.skip("tests/fixtures/flashscore is missing: no real samples to run the kit on")
    for sample in list_samples(FIXTURES, Source.FLASHSCORE):
        if sample.name == name:
            return sample
    pytest.skip(f"the real sample {name} is not in tests/fixtures/flashscore (nothing to run on)")


def _parser(name: str) -> Parser[EventRecord]:
    match_id, home, away = MATCHES[name]
    return partial(parse_match_events, match_id=match_id, home_team_name=home, away_team_name=away)


def _rule_3_for_match_detail(stock: Rule) -> Rule:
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
    return tuple(_rule_3_for_match_detail(rule) if rule.number == 3 else rule for rule in RULES)


@pytest.mark.parametrize("name", list(MATCHES))
def test_the_kit_passes_on_each_real_sample(name: str) -> None:
    sample = _real_sample(name)
    report = check_parser_contract(_parser(name), Capability.MATCH_DETAIL, [sample], rules=_rules())
    assert report.passed
    assert report.failures == ()
    assert report.sample_names == (name,)
    assert report.rule_numbers == tuple(rule.number for rule in RULES)
    assert report.checks == len(RULES)


def test_the_kit_ran_five_rules_on_two_samples_that_is_ten_checks() -> None:
    total = 0
    for name in MATCHES:
        sample = _real_sample(name)
        report = check_parser_contract(
            _parser(name), Capability.MATCH_DETAIL, [sample], rules=_rules()
        )
        total += report.checks
    assert total == len(RULES) * len(MATCHES) == 10


def test_the_rules_the_kit_defines_are_the_rules_this_test_expects() -> None:
    assert tuple((rule.number, rule.name) for rule in RULES) == EXPECTED_RULES


def test_the_stock_kit_fails_only_on_the_empty_body_sub_case_of_rule_3() -> None:
    """The stock rule 3 is not weakened for anyone else: run unchanged, it names exactly one
    problem, the empty body, which is the documented difference from the A06b table."""
    for name in MATCHES:
        sample = _real_sample(name)
        with pytest.raises(ContractViolation) as caught:
            check_parser_contract(_parser(name), Capability.MATCH_DETAIL, [sample])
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


@pytest.mark.parametrize("name", list(MATCHES))
def test_rule_3_builds_all_three_sub_cases_for_these_json_samples(name: str) -> None:
    sample = _real_sample(name)
    seen = _Seen(labels={})
    stock = next(rule for rule in RULES if rule.number == 3)

    def recording(case: RuleCase) -> str | None:
        seen.labels[case.sample.name] = [label for label, _ in _damaged_responses(case)]
        return None

    check_parser_contract(
        _parser(name),
        Capability.MATCH_DETAIL,
        [sample],
        rules=(replace(stock, check=recording),),
    )
    assert seen.labels[name] == [EMPTY_BODY_CASE, TRUNCATED_JSON_CASE, WRONG_CONTENT_TYPE_CASE]


def _snapshot() -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(FLASHSCORE.iterdir())
        if path.is_file()
    }


def test_the_real_samples_are_unchanged_by_the_kit_run() -> None:
    if not FLASHSCORE.is_dir() or not _snapshot():
        pytest.skip("no real samples in tests/fixtures/flashscore: nothing to compare")
    before = _snapshot()
    for name in MATCHES:
        sample = _real_sample(name)
        check_parser_contract(_parser(name), Capability.MATCH_DETAIL, [sample], rules=_rules())
    assert _snapshot() == before
