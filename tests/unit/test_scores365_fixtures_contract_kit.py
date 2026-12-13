"""The A06b contract kit run on `parse_scores365_fixtures` with the REAL day lists (A17c step 1).

The kit is only called here. All five rules apply to both samples, including all three sub-cases
of rule 3 (the samples are JSON). The samples are read only.
"""

import hashlib
from typing import Final

import pytest

from fanfeed.domain.enums import Source
from fanfeed.sources.parsing import Capability
from fanfeed.sources.sample_listing import SampleFile, list_samples
from fanfeed.sources.scores365.fixtures_parser import parse_scores365_fixtures
from tests.contract_kit import RULES, check_parser_contract
from tests.unit.conftest import SCORES365_SAMPLES

# The two day lists. The other `fixtures_*` file is a standings table (A17 study).
DAY_LISTS: Final = ("live_list_na_20261129-092659.json", "fixtures_na_20261211-103835.json")


def _samples() -> list[SampleFile]:
    if not SCORES365_SAMPLES.is_dir():
        pytest.skip("tests/fixtures/scores365 is missing: no real samples to run the kit on")
    listed = {s.name: s for s in list_samples(SCORES365_SAMPLES.parent, Source.SCORES365)}
    missing = [name for name in DAY_LISTS if name not in listed]
    if missing:
        pytest.skip(f"real samples absent: {', '.join(missing)}")
    return [listed[name] for name in DAY_LISTS]


def _hashes() -> list[str]:
    return [hashlib.sha256(sample.path.read_bytes()).hexdigest() for sample in _samples()]


def test_the_contract_kit_passes_on_the_real_day_lists() -> None:
    before = _hashes()
    report = check_parser_contract(parse_scores365_fixtures, Capability.FIXTURES, _samples())
    assert report.passed
    assert report.sample_names == DAY_LISTS
    assert report.checks == len(RULES) * len(DAY_LISTS) == 10
    assert _hashes() == before
