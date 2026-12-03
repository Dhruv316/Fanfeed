"""The A06b contract kit run on the Flashscore `parse_fixtures` with the REAL samples (A07b-4.1).

The kit (`tests/contract_kit`) is read only here: this file only calls `check_parser_contract`.
Chosen samples: the two real HTML fixtures pages, one per league (see docs/BUILD_LOG.md, "Build
20", for why the JSON data files are not fixtures pages: they hold no match). Everything marked
MADE UP is invented; the real files are only read and every test that needs one skips with a
reason when it is absent.
"""

import hashlib
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Final

import pytest

from fanfeed.domain.enums import Source
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.parsing import Capability, Parser
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.sample_listing import SampleFile, list_samples
from tests.contract_kit import RULES, ContractReport, Rule, RuleCase, check_parser_contract
from tests.contract_kit.rules import _damaged_responses

FIXTURES: Final = Path(__file__).resolve().parents[1] / "fixtures"
FLASHSCORE: Final = FIXTURES / "flashscore"

# The chosen real samples: file name -> the league the page belongs to.
PAGES: Final[dict[str, str]] = {
    "fixtures_na_20261129-091451.html": PREMIER_LEAGUE_KEY,
    "fixtures_na_20261130-202219.html": LA_LIGA_KEY,
}
# SHA-256 of every real `fixtures_*` file, as recorded in docs/BUILD_LOG.md (Build 20).
REAL_HASHES: Final[dict[str, str]] = {
    "fixtures_na_20261129-091451.html": (
        "4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076"
    ),
    "fixtures_na_20261129-091452.json": (
        "08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae"
    ),
    "fixtures_na_20261130-202219.html": (
        "a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74"
    ),
    "fixtures_na_20261130-202221.json": (
        "c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0"
    ),
}

# The kit's rules as they stand. A rule added to or dropped from `RULES` makes the test below
# fail, so the change has to be looked at: nothing is added or dropped silently.
EXPECTED_RULES: Final[tuple[tuple[int, str], ...]] = (
    (1, "same-input-same-output"),
    (2, "no-network"),
    (3, "malformed-input-is-changed-format"),
    (4, "no-naive-datetimes"),
    (5, "records-validate"),
)

# Rule 3 has three sub-cases. One cannot apply to an HTML page: the kit cuts only a `.json`
# sample in half ("truncated JSON"). The parser's own page-cut handling is tested in
# test_flashscore_fixtures_truncation.py. Keyed by (rule number, sub-case), with the reason.
NOT_APPLICABLE: Final[dict[tuple[int, str], str]] = {
    (3, "truncated JSON"): (
        "the chosen samples are HTML pages; the kit makes this sub-case only for a .json sample, "
        "and the JSON data files are not fixtures pages (they hold no match)"
    ),
}
RULE_3_SUB_CASES: Final = frozenset({"empty body", "truncated JSON", "wrong content type"})


def _real_sample(name: str) -> SampleFile:
    """The listed real sample with this file name, or a skip with the reason."""
    if not FLASHSCORE.is_dir():
        pytest.skip("tests/fixtures/flashscore is missing: no real samples to run the kit on")
    for sample in list_samples(FIXTURES, Source.FLASHSCORE, what="fixtures"):
        if sample.name == name:
            return sample
    pytest.skip(f"the real sample {name} is not in tests/fixtures/flashscore (nothing to run on)")


def _parser(league_key: str) -> Parser[FixtureRecord]:
    return partial(parse_fixtures, league_key=league_key)


@pytest.mark.parametrize("name", list(PAGES))
def test_the_kit_passes_on_each_real_sample(name: str) -> None:
    sample = _real_sample(name)
    report = check_parser_contract(_parser(PAGES[name]), Capability.FIXTURES, [sample])
    assert report.passed
    assert report.failures == ()
    assert report.sample_names == (name,)
    assert report.rule_numbers == tuple(rule.number for rule in RULES)
    assert report.checks == len(RULES)


def test_the_kit_covers_both_leagues_with_a_check_for_every_rule_and_sample() -> None:
    # Each page needs its own league key, so the samples are run one after the other.
    reports: list[ContractReport] = []
    for name, league_key in PAGES.items():
        sample = _real_sample(name)
        reports.append(check_parser_contract(_parser(league_key), Capability.FIXTURES, [sample]))
    assert sum(report.checks for report in reports) == len(RULES) * len(PAGES)
    assert all(report.source is Source.FLASHSCORE for report in reports)
    assert all(report.capability is Capability.FIXTURES for report in reports)


def test_the_rules_the_kit_defines_are_the_rules_this_test_expects() -> None:
    assert tuple((rule.number, rule.name) for rule in RULES) == EXPECTED_RULES


@dataclass
class _Seen:
    """What the recording rules saw. Bookkeeping only: no parser or sample data."""

    runs: list[tuple[int, str]]
    rule_3_cases: dict[str, list[str]]


def _recording(rule: Rule, seen: _Seen) -> Rule:
    """The same rule, which also writes down each (rule number, sample) it is run on. For rule
    3 it also writes down the sub-cases the kit builds for that sample. The check result is
    returned unchanged."""

    def check(case: RuleCase) -> str | None:
        seen.runs.append((rule.number, case.sample.name))
        if rule.number == 3:
            seen.rule_3_cases[case.sample.name] = [label for label, _ in _damaged_responses(case)]
        return rule.check(case)

    return replace(rule, check=check)


@pytest.mark.parametrize("name", list(PAGES))
def test_every_defined_rule_runs_and_the_not_applicable_case_is_listed(name: str) -> None:
    sample = _real_sample(name)
    seen = _Seen(runs=[], rule_3_cases={})
    recording = tuple(_recording(rule, seen) for rule in RULES)
    report = check_parser_contract(
        _parser(PAGES[name]), Capability.FIXTURES, [sample], rules=recording
    )
    assert report.passed
    # Every rule the kit defines ran, exactly once, on this sample.
    assert sorted(seen.runs) == sorted((rule.number, name) for rule in RULES)
    # Rule 3: the sub-cases the kit built are the three it knows, minus the listed
    # not-applicable ones. Nothing else is missing, and every listed one has a reason.
    not_applicable_here = {case for (number, case) in NOT_APPLICABLE if number == 3}
    assert set(seen.rule_3_cases[name]) == RULE_3_SUB_CASES - not_applicable_here
    assert sample.extension == "html"
    assert all(reason.strip() for reason in NOT_APPLICABLE.values())


def test_a_run_with_a_rule_dropped_is_noticed() -> None:
    """MADE UP check of the check: a recording run with one rule fewer does not cover RULES."""
    seen = _Seen(runs=[], rule_3_cases={})
    fewer = tuple(_recording(rule, seen) for rule in RULES[:-1])
    name = next(iter(PAGES))
    sample = _real_sample(name)
    check_parser_contract(_parser(PAGES[name]), Capability.FIXTURES, [sample], rules=fewer)
    assert {number for number, _ in seen.runs} != {rule.number for rule in RULES}


def _snapshot() -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted(FLASHSCORE.glob("fixtures_*")):
        with path.open("rb") as handle:
            result[path.name] = hashlib.file_digest(handle, "sha256").hexdigest()
    return result


def test_the_real_samples_are_unchanged_by_the_kit_run() -> None:
    if not FLASHSCORE.is_dir() or not _snapshot():
        pytest.skip("no real fixtures_* samples in tests/fixtures/flashscore: nothing to compare")
    before = _snapshot()
    for name, league_key in PAGES.items():
        sample = _real_sample(name)
        check_parser_contract(_parser(league_key), Capability.FIXTURES, [sample])
    after = _snapshot()
    assert after == before
    for name, digest in REAL_HASHES.items():
        if name in after:
            assert after[name] == digest, f"the real sample {name} differs from its recorded hash"
