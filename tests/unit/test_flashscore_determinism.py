"""Determinism of `parse_fixtures` on the REAL Flashscore samples (A07b-4.3).

Chosen samples: the two real HTML fixtures pages, one per league (the JSON data files hold no
match). The real files are only read; every test that needs one skips with a reason when it is
absent. Everything marked MADE UP is invented. The checks:

- the same raw response parsed twice gives equal results;
- parsing in another order (reversed, one fixed shuffle) gives the same result per sample;
- the result does not depend on the working directory, the `TZ` value, other environment values,
  the random seed or the clock;
- `fetched_at` is exactly the value of the response, and the response is not changed.
"""

import hashlib
import os
import random
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from typing import Any, Final

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord

FLASHSCORE: Final = Path(__file__).resolve().parents[1] / "fixtures" / "flashscore"

# The chosen real samples: file name -> the league the page belongs to.
PAGES: Final[dict[str, str]] = {
    "fixtures_na_20261129-091451.html": PREMIER_LEAGUE_KEY,
    "fixtures_na_20261130-202219.html": LA_LIGA_KEY,
}
ENTRY_COUNT: Final[dict[str, int]] = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}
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

# MADE UP times. The fixed one has microseconds, so "exactly that value" is a sharp check.
FIXED_FETCHED_AT: Final = datetime(2026, 12, 2, 3, 4, 5, 678901, tzinfo=UTC)
INDIA_OFFSET: Final = timezone(timedelta(hours=5, minutes=30))
INDIA_FETCHED_AT: Final = datetime(2026, 12, 2, 8, 34, 5, 678901, tzinfo=INDIA_OFFSET)
SHUFFLE_SEED: Final = 20261204
REPEATS: Final = 3

# `time.tzset` does not exist on Windows. The TZ sub-check cannot run there: it is stated here,
# with its reason, and the test reports it as NOT APPLICABLE (never a silent skip).
TZ_NOT_APPLICABLE_REASON: Final[str | None] = (
    None
    if hasattr(time, "tzset")
    else "NOT APPLICABLE on this platform: time.tzset does not exist (Windows), so the process "
    "time zone cannot be changed while the tests run"
)
# POSIX TZ rules that need no time zone database. Value -> time.timezone it must give (seconds
# WEST of UTC, so India is negative), proof that the change really took effect.
TZ_VALUES: Final[dict[str, int]] = {
    "UTC0": 0,
    "IST-5:30": -19800,
    "PST8PDT,M3.2.0,M11.1.0": 28800,
    "NZST-12NZDT,M9.5.0,M4.1.0/3": -43200,
}


@dataclass(frozen=True)
class Page:
    name: str
    league_key: str
    body: bytes
    taken_at: datetime


def _page(name: str) -> Page:
    path = FLASHSCORE / name
    if not path.is_file():
        pytest.skip(f"the real sample {name} is not in tests/fixtures/flashscore")
    stamp = name.split("_")[2].split(".")[0]
    taken_at = datetime.strptime(stamp, "%Y%m%d-%H%M%S").replace(tzinfo=UTC)
    return Page(name, PAGES[name], path.read_bytes(), taken_at)


def _raw(page: Page, fetched_at: datetime | None = None) -> RawResponse:
    """The page as an answer. The URL is MADE UP (the parser does not use it)."""
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://flashscore.invalid/made-up-url",
        status=200,
        headers={"content-type": "text/html"},
        body=page.body,
        fetched_at=page.taken_at if fetched_at is None else fetched_at,
        elapsed_ms=0,
    )


def _parse(raw: RawResponse, league_key: str) -> ParseResult[FixtureRecord]:
    return parse_fixtures(raw, league_key)


def _digest(result: ParseResult[FixtureRecord]) -> str:
    """One SHA-256 over everything the result says: records, counts, hash, warnings."""
    parts = [result.source.value, result.fetched_at.isoformat(), result.body_sha256]
    parts += [str(result.skipped), *result.warnings]
    parts += [record.model_dump_json() for record in result.records]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


@pytest.fixture(scope="module")
def baseline() -> dict[str, ParseResult[FixtureRecord]]:
    """Each real page parsed once, in the original order, with its own capture time."""
    result: dict[str, ParseResult[FixtureRecord]] = {}
    for name in PAGES:
        page = _page(name)
        result[name] = _parse(_raw(page), page.league_key)
    return result


# ---- the same input twice ----------------------------------------------------------------------


@pytest.mark.parametrize("name", list(PAGES))
def test_the_same_response_parsed_twice_gives_equal_results(
    name: str, baseline: dict[str, ParseResult[FixtureRecord]]
) -> None:
    page = _page(name)
    raw = _raw(page)
    first = _parse(raw, page.league_key)
    second = _parse(raw, page.league_key)
    assert first == second
    assert first == baseline[name]
    assert _digest(first) == _digest(second) == _digest(baseline[name])
    assert first is not second
    assert len(first.records) == ENTRY_COUNT[page.league_key]


@pytest.mark.parametrize("name", list(PAGES))
def test_a_second_response_object_with_the_same_content_gives_the_same_result(
    name: str, baseline: dict[str, ParseResult[FixtureRecord]]
) -> None:
    page = _page(name)
    copy = Page(name, page.league_key, bytes(bytearray(page.body)), page.taken_at)
    assert copy.body is not page.body
    assert _parse(_raw(copy), copy.league_key) == baseline[name]


def test_the_bound_parser_form_gives_the_same_result(
    baseline: dict[str, ParseResult[FixtureRecord]],
) -> None:
    for name in PAGES:
        page = _page(name)
        parser = partial(parse_fixtures, league_key=page.league_key)
        assert parser(_raw(page)) == baseline[name]


# ---- the order of the work ---------------------------------------------------------------------


def _jobs() -> list[str]:
    """Every sample REPEATS times, so that an order can really differ (MADE UP list)."""
    return [name for _ in range(REPEATS) for name in PAGES]


def _orders() -> dict[str, list[str]]:
    jobs = _jobs()
    return {
        "original": jobs,
        "reversed": list(reversed(jobs)),
        "shuffled": random.Random(SHUFFLE_SEED).sample(jobs, len(jobs)),
    }


def test_the_shuffled_order_is_a_real_change_of_order() -> None:
    orders = _orders()
    assert sorted(orders["shuffled"]) == sorted(orders["original"])
    assert orders["shuffled"] != orders["original"]
    assert orders["reversed"] != orders["original"]
    assert orders["shuffled"] != orders["reversed"]


@pytest.mark.parametrize("order", ["original", "reversed", "shuffled"])
def test_the_order_of_parsing_does_not_change_any_result(
    order: str, baseline: dict[str, ParseResult[FixtureRecord]]
) -> None:
    pages = {name: _page(name) for name in PAGES}
    results = [
        (name, _parse(_raw(pages[name]), pages[name].league_key)) for name in _orders()[order]
    ]
    assert len(results) == len(PAGES) * REPEATS
    for name, result in results:
        assert result == baseline[name]
        assert _digest(result) == _digest(baseline[name])


# ---- the working directory, the environment, the seed and the clock ------------------------------


@pytest.mark.parametrize("name", list(PAGES))
def test_the_working_directory_does_not_matter(
    name: str,
    baseline: dict[str, ParseResult[FixtureRecord]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _page(name)
    raw = _raw(page)
    monkeypatch.chdir(tmp_path)
    assert Path.cwd().resolve() == tmp_path.resolve()
    assert _parse(raw, page.league_key) == baseline[name]
    other = tmp_path / "another" / "folder"
    other.mkdir(parents=True)
    monkeypatch.chdir(other)
    assert _parse(raw, page.league_key) == baseline[name]


@pytest.fixture
def restored_time_zone(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    """Gives the monkeypatch and, afterwards, puts `TZ` and the process time zone back."""
    yield monkeypatch
    monkeypatch.undo()
    tzset: Any = getattr(time, "tzset", None)
    if tzset is not None:
        tzset()


@pytest.mark.parametrize("name", list(PAGES))
def test_the_time_zone_setting_does_not_matter(
    name: str,
    baseline: dict[str, ParseResult[FixtureRecord]],
    restored_time_zone: pytest.MonkeyPatch,
) -> None:
    tzset: Any = getattr(time, "tzset", None)
    if TZ_NOT_APPLICABLE_REASON is not None or tzset is None:
        pytest.skip(TZ_NOT_APPLICABLE_REASON or "NOT APPLICABLE: time.tzset is missing")
    page = _page(name)
    raw = _raw(page)
    for value, seconds_west in TZ_VALUES.items():
        restored_time_zone.setenv("TZ", value)
        tzset()
        assert time.timezone == seconds_west  # the change really took effect
        result = _parse(raw, page.league_key)
        assert result == baseline[name]
        assert result.fetched_at.utcoffset() == timedelta(0)
        for record in result.records:
            assert record.kickoff.utcoffset() == timedelta(0)
            assert record.fetched_at.utcoffset() == timedelta(0)


def test_the_time_zone_sub_check_is_never_dropped_silently() -> None:
    assert (TZ_NOT_APPLICABLE_REASON is None) == hasattr(time, "tzset")
    if TZ_NOT_APPLICABLE_REASON is not None:
        assert "NOT APPLICABLE" in TZ_NOT_APPLICABLE_REASON
        assert "tzset" in TZ_NOT_APPLICABLE_REASON


@pytest.mark.parametrize("name", list(PAGES))
def test_other_environment_values_do_not_matter(
    name: str,
    baseline: dict[str, ParseResult[FixtureRecord]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _page(name)
    raw = _raw(page)
    values = {
        "LANG": "tr_TR.ISO-8859-9",
        "LC_ALL": "C",
        "LC_TIME": "de_DE.UTF-8",
        "PYTHONHASHSEED": "12345",
        "PYTHONIOENCODING": "latin-1",
        "PYTHONUTF8": "0",
        "FANFEED_MADE_UP_SETTING": "1",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    assert _parse(raw, page.league_key) == baseline[name]
    before = dict(os.environ)
    _parse(raw, page.league_key)
    assert dict(os.environ) == before  # parsing does not write the environment either


@pytest.mark.parametrize("name", list(PAGES))
def test_the_random_seed_does_not_matter(
    name: str, baseline: dict[str, ParseResult[FixtureRecord]]
) -> None:
    page = _page(name)
    raw = _raw(page)
    state = random.getstate()
    try:
        for seed in (0, 1, 987654321):
            random.seed(seed)
            assert _parse(raw, page.league_key) == baseline[name]
        # Parsing does not use the global generator at all: its state is the same after it.
        random.seed(42)
        expected = random.getstate()
        _parse(raw, page.league_key)
        assert random.getstate() == expected
    finally:
        random.setstate(state)


@pytest.mark.parametrize("name", list(PAGES))
def test_the_clock_does_not_matter(
    name: str,
    baseline: dict[str, ParseResult[FixtureRecord]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _page(name)
    raw = _raw(page)
    # MADE UP clocks: the year 2100 and the year 1970. The parser reads neither.
    for moment in (4102444800.0, 0.0):
        monkeypatch.setattr(time, "time", lambda moment=moment: moment)
        monkeypatch.setattr(time, "monotonic", lambda moment=moment: moment)
        monkeypatch.setattr(time, "perf_counter", lambda moment=moment: moment)
        result = _parse(raw, page.league_key)
        assert result == baseline[name]
        assert result.warnings == baseline[name].warnings == ()
        monkeypatch.undo()


# ---- fetched_at ------------------------------------------------------------------------------


@pytest.mark.parametrize("fetched_at", [FIXED_FETCHED_AT, INDIA_FETCHED_AT])
@pytest.mark.parametrize("name", list(PAGES))
def test_the_result_carries_exactly_the_fetched_at_it_was_given(
    name: str, fetched_at: datetime
) -> None:
    page = _page(name)
    result = _parse(_raw(page, fetched_at), page.league_key)
    assert result.fetched_at == fetched_at
    assert result.fetched_at is fetched_at  # the very value of the response, not a copy
    assert result.fetched_at.microsecond == 678901
    assert len(result.records) == ENTRY_COUNT[page.league_key]
    for record in result.records:
        assert record.fetched_at == fetched_at  # the same instant, stored in UTC
        assert record.fetched_at.utcoffset() == timedelta(0)
        assert record.fetched_at.microsecond == 678901
    # The records differ from the baseline only in fetched_at: the same instant gives equal
    # results whatever offset it is written with.
    assert result.warnings == ()


def test_two_different_fetched_at_values_give_results_that_differ_only_by_that_value() -> None:
    page = _page(next(iter(PAGES)))
    first = _parse(_raw(page, FIXED_FETCHED_AT), page.league_key)
    second = _parse(_raw(page, FIXED_FETCHED_AT + timedelta(seconds=1)), page.league_key)
    assert first != second
    assert first.body_sha256 == second.body_sha256
    assert [r.match_id for r in first.records] == [r.match_id for r in second.records]
    assert [r.kickoff for r in first.records] == [r.kickoff for r in second.records]
    assert first.skipped == second.skipped
    assert first.warnings == second.warnings


def test_the_same_instant_in_two_offsets_gives_equal_results() -> None:
    page = _page(next(iter(PAGES)))
    assert FIXED_FETCHED_AT == INDIA_FETCHED_AT
    first = _parse(_raw(page, FIXED_FETCHED_AT), page.league_key)
    second = _parse(_raw(page, INDIA_FETCHED_AT), page.league_key)
    assert first.records == second.records
    assert first.body_sha256 == second.body_sha256
    assert first.warnings == second.warnings


# ---- the response is not changed -------------------------------------------------------------


def _fingerprint(raw: RawResponse) -> tuple[Any, ...]:
    return (
        raw.source,
        raw.url,
        raw.status,
        dict(raw.headers),
        hashlib.sha256(raw.body).hexdigest(),
        len(raw.body),
        raw.fetched_at,
        raw.elapsed_ms,
        raw.redirects,
    )


@pytest.mark.parametrize("name", list(PAGES))
def test_parsing_does_not_change_the_response(name: str) -> None:
    page = _page(name)
    headers = {"content-type": "text/html; charset=utf-8", "etag": "MADE-UP"}
    raw = RawResponse(
        source=Source.FLASHSCORE,
        url="https://flashscore.invalid/made-up-url",
        status=200,
        headers=headers,
        body=page.body,
        fetched_at=page.taken_at,
        elapsed_ms=7,
        redirects=1,
    )
    body = raw.body
    before = _fingerprint(raw)
    _parse(raw, page.league_key)
    assert _fingerprint(raw) == before
    assert raw.body is body
    assert raw.headers is headers
    assert headers == {"content-type": "text/html; charset=utf-8", "etag": "MADE-UP"}
    assert hashlib.sha256(raw.body).hexdigest() == hashlib.sha256(page.body).hexdigest()


def test_a_failing_parse_does_not_change_the_response_either() -> None:
    page = _page(next(iter(PAGES)))
    cut = RawResponse(
        source=Source.FLASHSCORE,
        url="https://flashscore.invalid/made-up-url",
        status=200,
        headers={"content-type": "text/html"},
        body=page.body[: len(page.body) // 2],  # MADE UP: a cut page, it must raise
        fetched_at=page.taken_at,
        elapsed_ms=0,
    )
    before = _fingerprint(cut)
    with pytest.raises(SourceFormatError):
        _parse(cut, page.league_key)
    assert _fingerprint(cut) == before


# ---- the real files ------------------------------------------------------------------------


def _snapshot() -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(FLASHSCORE.glob("fixtures_*"))
        if path.is_file()
    }


def test_the_real_samples_are_unchanged_by_the_determinism_runs() -> None:
    if not FLASHSCORE.is_dir() or not _snapshot():
        pytest.skip("no real fixtures_* samples in tests/fixtures/flashscore: nothing to compare")
    before = _snapshot()
    for name in PAGES:
        page = _page(name)
        _parse(_raw(page), page.league_key)
        _parse(_raw(page, FIXED_FETCHED_AT), page.league_key)
    after = _snapshot()
    assert after == before
    for name, digest in REAL_HASHES.items():
        if name in after:
            assert after[name] == digest, f"the real sample {name} differs from its recorded hash"
