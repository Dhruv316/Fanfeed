"""The rating range over ALL the real Rubiscore samples (A15a step 1). Offline.

The observed minimum and maximum are found by a simple method that uses no parser: a regular
expression over the raw bytes of every file in tests/fixtures/rubiscore for `"rating":<number>`
(also in the escaped form `\\"rating\\":` that a page payload may use). `null` and `0` are not
ratings. The samples do NOT show the rating scale, so `RATING_RANGE` is unchanged (see
docs/BUILD_LOG.md, "A15a step 1"). The polling files are not in the project this build was made
from: when they are present, their ratings are checked to lie in the range and the numbers are
printed (`-s`), but the pinned minimum and maximum are those of the six non-polling samples.
"""

import hashlib
import re
from pathlib import Path

import pytest

from fanfeed.domain.models import RATING_RANGE

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "tests" / "fixtures" / "rubiscore"
BUILD_LOG = ROOT / "docs" / "BUILD_LOG.md"
TOKEN = re.compile(rb'\\?"rating\\?":(-?[0-9][0-9.eE+-]*)')

# Observed over the real samples that exist (non-zero values): see docs/BUILD_LOG.md.
OBSERVED_MINIMUM = 5.89  # match_detail_live_20261129-164103.json, Marc Guehi
OBSERVED_MAXIMUM = 6.95  # match_detail_live_20261129-164002.txt, motm Abdukodir Khusanov


def _is_poll(path: Path) -> bool:
    return "_poll_" in path.name


def _files() -> list[Path]:
    if not SAMPLES.is_dir():
        pytest.skip("tests/fixtures/rubiscore is absent")
    return sorted(p for p in SAMPLES.iterdir() if p.is_file())


def _values(paths: list[Path]) -> list[float]:
    found: list[float] = []
    for path in paths:
        for match in TOKEN.finditer(path.read_bytes()):
            number = float(match.group(1))
            if number != 0:
                found.append(number)
    return found


def test_every_real_rating_lies_in_the_range_constant() -> None:
    values = _values(_files())
    if not values:
        pytest.skip("no real sample holds a rating")
    low, high = RATING_RANGE
    assert all(low <= v <= high for v in values)
    print(f"ratings seen: {len(values)}, min {min(values)}, max {max(values)}")


def test_the_observed_minimum_and_maximum_of_the_non_polling_samples() -> None:
    files = [p for p in _files() if not _is_poll(p)]
    values = _values(files)
    if not values:
        pytest.skip("no real sample holds a rating")
    assert min(values) == OBSERVED_MINIMUM
    assert max(values) == OBSERVED_MAXIMUM
    # 2 files x (22 players + motm + highlights.topRated) non-zero tokens.
    assert len(values) == 48


def test_the_numbers_are_the_ones_in_the_build_log() -> None:
    text = BUILD_LOG.read_text(encoding="utf-8")
    start = text.find("## A15a step 1: mapping decisions, record fields, rating range")
    if start < 0:
        pytest.skip("the A15a step 1 section is not in docs/BUILD_LOG.md")
    end = text.find("\n## ", start + 1)
    section = text[start:] if end < 0 else text[start:end]
    assert str(OBSERVED_MINIMUM) in section
    assert str(OBSERVED_MAXIMUM) in section


def test_the_range_constant_is_unchanged_because_no_scale_is_shown() -> None:
    assert RATING_RANGE == (0.0, 10.0)


def test_reading_the_samples_does_not_change_them() -> None:
    files = _files()
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    _values(files)
    after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    assert before == after
