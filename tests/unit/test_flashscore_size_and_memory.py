"""Size and memory of `parse_fixtures` on the REAL Flashscore samples (A07b-4.2).

Only the two real HTML fixtures pages are chosen samples (one per league); the two JSON data
files hold no match, so `parse_fixtures` is not run on them. The real files are only read. Every
test that needs one skips with a reason when it is absent. Everything marked MADE UP is invented.

How the limits below were chosen (measured in this build, see docs/BUILD_LOG.md, "A07b part
4.2"; numbers differ per machine, which is why every limit is far from the measured value):

- Largest sample: `fixtures_na_20261129-091451.html`, 521,354 bytes, 110 fixtures.
  Measured: about 2.1 ms per parse and about 267 KB peak traced memory (median of 5 runs).
- PEAK_MEMORY_LIMIT_BYTES = 50 MB. That is about 190 times the measured peak (the task asks for
  at least 50 times and never above 100 MB) and a tenth of the 512 MB host. A parser that
  copied the page dozens of times would still trip it; normal variation between Python versions
  or machines cannot.
- TIME_LIMIT_SECONDS = 10. That is thousands of times the measured 2.1 ms (at least 50 times
  and never below 5 s was asked), so a slow or busy machine cannot make it fail, while a
  parser with a runaway loop still would.
- RETAINED_MARGIN_BYTES = 1 MiB. After 20 parses in a row, the traced memory still held (after
  `gc.collect()`) may exceed the value after run 1 by at most this much. Measured difference:
  about 1 KB (about 1,000 times smaller). Any real leak of the parse result (a tenth of the
  measured peak per run, about 27 KB or more, kept for 19 runs) would exceed the margin, so
  the test still has teeth, while the noise (interpreter caches, bookkeeping) is far below it.
"""

import gc
import hashlib
import os
import time
import tracemalloc
from collections.abc import Callable, Iterable
from functools import partial
from pathlib import Path
from typing import Final

import pytest

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.sample_listing import SampleFile, list_samples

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

# Limits: see the module text for the measurements and how each was chosen.
PEAK_MEMORY_LIMIT_BYTES: Final = 50 * 1000 * 1000
TIME_LIMIT_SECONDS: Final = 10.0
RETAINED_MARGIN_BYTES: Final = 1024 * 1024
SERIES_RUNS: Final = 20
# The facts measured on the largest sample (a changed sample would be noticed).
LARGEST_NAME: Final = "fixtures_na_20261129-091451.html"
LARGEST_BYTES: Final = 521_354
LARGEST_FIXTURES: Final = 110


def largest_name(sizes: Iterable[tuple[str, int]]) -> str:
    """The name with the most bytes. A tie is an error: the choice must be unambiguous."""
    ranked = sorted(sizes, key=lambda item: item[1], reverse=True)
    if not ranked:
        raise ValueError("no samples to choose from")
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        raise ValueError("two samples have the same largest size")
    return ranked[0][0]


def _sample(name: str) -> SampleFile:
    """The listed real sample with this file name, or a skip with the reason."""
    if not FLASHSCORE.is_dir():
        pytest.skip("tests/fixtures/flashscore is missing: no real samples to measure")
    for sample in list_samples(FIXTURES, Source.FLASHSCORE, what="fixtures"):
        if sample.name == name:
            return sample
    pytest.skip(f"the real sample {name} is not in tests/fixtures/flashscore (nothing to measure)")


def _raw(sample: SampleFile) -> RawResponse:
    """The sample as an answer. The body is loaded here, before any measurement. The URL is
    MADE UP (the parser does not use it)."""
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://flashscore.invalid/made-up-url",
        status=200,
        headers={"content-type": sample.content_type},
        body=sample.path.read_bytes(),
        fetched_at=sample.taken_at,
        elapsed_ms=0,
    )


def _chosen_sizes() -> list[tuple[str, int]]:
    """(name, bytes read from the file) of every chosen real sample present."""
    sizes: list[tuple[str, int]] = []
    for name in PAGES:
        sizes.append((name, len(_sample(name).path.read_bytes())))
    return sizes


def _largest() -> tuple[SampleFile, str]:
    name = largest_name(_chosen_sizes())
    return _sample(name), PAGES[name]


def _traced[T](work: Callable[[], T]) -> tuple[T, int]:
    """Run `work` under tracemalloc and return (its result, the peak traced during it)."""
    if tracemalloc.is_tracing():
        pytest.skip("tracemalloc is already running (for example under a profiler)")
    gc.collect()
    tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        result = work()
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return result, peak


def test_the_largest_sample_stays_within_generous_time_and_memory_limits() -> None:
    sample, league_key = _largest()
    raw = _raw(sample)
    # Time without tracemalloc (it slows Python down), memory in a separate run.
    started = time.perf_counter()
    timed = parse_fixtures(raw, league_key)
    elapsed = time.perf_counter() - started
    result, peak = _traced(lambda: parse_fixtures(raw, league_key))
    assert len(result.records) == len(timed.records) > 0
    assert elapsed < TIME_LIMIT_SECONDS
    assert peak < PEAK_MEMORY_LIMIT_BYTES


def test_the_largest_sample_is_the_one_measured_in_the_build_log() -> None:
    sample, league_key = _largest()
    raw = _raw(sample)
    assert sample.name == LARGEST_NAME
    assert len(raw.body) == LARGEST_BYTES
    assert len(parse_fixtures(raw, league_key).records) == LARGEST_FIXTURES


def test_nothing_accumulates_between_20_runs_in_one_process() -> None:
    sample, league_key = _largest()
    raw = _raw(sample)
    held: dict[int, int] = {}

    def series() -> None:
        for run in range(1, SERIES_RUNS + 1):
            parse_fixtures(raw, league_key)
            if run in (1, SERIES_RUNS):
                gc.collect()
                held[run] = tracemalloc.get_traced_memory()[0]

    _, series_peak = _traced(series)
    assert held[SERIES_RUNS] - held[1] <= RETAINED_MARGIN_BYTES
    assert series_peak < PEAK_MEMORY_LIMIT_BYTES


def test_the_largest_choice_is_checked_against_an_independent_size_listing() -> None:
    chosen, _ = _largest()
    # Independent: the operating system's directory listing (stat), not reading the files.
    with os.scandir(FLASHSCORE) as entries:
        listed = {entry.name: entry.stat().st_size for entry in entries if entry.name in PAGES}
    assert set(listed) == set(PAGES)
    assert chosen.name == max(listed, key=lambda name: listed[name])
    assert listed[chosen.name] == max(listed.values())
    assert sum(size == listed[chosen.name] for size in listed.values()) == 1


def test_the_selection_function_picks_the_largest_of_made_up_files(tmp_path: Path) -> None:
    """MADE UP files of known sizes: the biggest wins, whatever the order."""
    sizes = {"MADE_UP_small": 10, "MADE_UP_big": 5000, "MADE_UP_middle": 300}
    for name, size in sizes.items():
        (tmp_path / name).write_bytes(b"x" * size)
    measured = [(path.name, len(path.read_bytes())) for path in tmp_path.iterdir()]
    assert largest_name(measured) == "MADE_UP_big"
    assert largest_name(reversed(measured)) == "MADE_UP_big"
    with pytest.raises(ValueError, match="no samples"):
        largest_name([])
    with pytest.raises(ValueError, match="same largest size"):
        largest_name([("a", 5), ("b", 5), ("c", 1)])


def _snapshot() -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted(FLASHSCORE.glob("fixtures_*")):
        with path.open("rb") as handle:
            result[path.name] = hashlib.file_digest(handle, "sha256").hexdigest()
    return result


def test_the_real_samples_are_unchanged_by_the_measurements() -> None:
    if not FLASHSCORE.is_dir() or not _snapshot():
        pytest.skip("no real fixtures_* samples in tests/fixtures/flashscore: nothing to compare")
    before = _snapshot()
    for name, league_key in PAGES.items():
        raw = _raw(_sample(name))
        parse_fixtures(raw, league_key)
        _traced(partial(parse_fixtures, raw, league_key))
    after = _snapshot()
    assert after == before
    for name, digest in REAL_HASHES.items():
        if name in after:
            assert after[name] == digest, f"the real sample {name} differs from its recorded hash"
