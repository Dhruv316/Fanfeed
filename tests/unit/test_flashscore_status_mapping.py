"""Flashscore status mapping (A07a part 1). Offline: nothing here touches the network.

Two kinds of input:
- the REAL samples in tests/fixtures/flashscore (read only, skipped with a reason when absent).
  The raw status values are read in two ways: through the A07 reader (the `fixtures` feed) and,
  for the feeds the reader does not read (`results` and the two `summary-*` feeds), by plain
  string methods in this file;
- values and entries MADE UP in this file (never saved under tests/fixtures). They prove how the
  mapping treats a value and say nothing about the real site.
"""

import hashlib
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY
from fanfeed.sources.flashscore.fixtures_reader import (
    RawFixtureEntry,
    read_raw_fixture_entries,
)
from fanfeed.sources.flashscore.status_mapping import (
    FIXTURE_STATUS_TABLE,
    SEEN_BUT_UNMAPPED_RAW_STATUSES,
    MappedStatus,
    map_raw_status,
)

TESTS = Path(__file__).resolve().parents[1]
SAMPLES = TESTS / "fixtures" / "flashscore"
BUILD_LOG = TESTS.parent / "docs" / "BUILD_LOG.md"
# Chosen sample per league (docs/BUILD_LOG.md, A07 step 1) and the entries of its `fixtures` feed.
CHOSEN = {
    PREMIER_LEAGUE_KEY: ("fixtures_na_20261129-091451.html", 110),
    LA_LIGA_KEY: ("fixtures_na_20261130-202219.html", 120),
}
REAL = [pytest.param(key, id=key) for key in sorted(CHOSEN)]
# Every feed of a page, with the quote style its name has in the samples.
ALL_FEED_MARKERS = (
    "cjs.initialFeeds['fixtures']",
    "cjs.initialFeeds['results']",
    'cjs.initialFeeds["summary-fixtures"]',
    'cjs.initialFeeds["summary-results"]',
)
DOC_SECTION_TITLE = "### A07a part 1: status table"
DOC_ROW = re.compile(r"^\| `([^`]*)` \|", re.MULTILINE)
FETCHED_AT = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)


def _sample_path(league_key: str) -> Path:
    return SAMPLES / CHOSEN[league_key][0]


def _skip_without_sample(league_key: str) -> None:
    if not _sample_path(league_key).is_file():
        pytest.skip(f"real sample {CHOSEN[league_key][0]} is absent from tests/fixtures/flashscore")


def _real_page(league_key: str) -> bytes:
    _skip_without_sample(league_key)
    return _sample_path(league_key).read_bytes()


def _response(body: bytes) -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/fixtures/",
        status=200,
        headers={"content-type": "text/html"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _made_up_entry(ab: str | None) -> RawFixtureEntry:
    """A MADE UP raw entry. Only `ab` matters here."""
    return RawFixtureEntry(
        position=0,
        aa="made-up-1",
        ad="1700000000",
        ade="1700000000",
        ab=ab,
        ac=ab,
        cr=ab,
        er="Round 1",
        ae="Made Up Home",
        fh="Made Up Home",
        cx="Made Up Home",
        px="pxA",
        wm="hom",
        wu="made-up-home",
        ja="ja1",
        af="Made Up Away",
        fk="Made Up Away",
        py="pyB",
        wn="awa",
        wv="made-up-away",
        jb="jb2",
    )


def _statuses_of_feed(feed_text: str) -> Counter[str | None]:
    """AB of every match record of one feed, with plain string methods (not the reader's way)."""
    counts: Counter[str | None] = Counter()
    for record in feed_text.split("~"):
        if not record.startswith("AA÷"):
            continue
        values = [part[3:] for part in record.split("¬") if part.startswith("AB÷")]
        counts[values[0] if values else None] += 1
    return counts


def _every_feed_status_count(page: bytes) -> Counter[str | None]:
    """AB of every match record in all four feeds of a real page (plain string methods)."""
    text = page.decode("utf-8")
    total: Counter[str | None] = Counter()
    for marker in ALL_FEED_MARKERS:
        assert marker in text, f"the sample has no feed {marker}"
        feed = text.split(marker, 1)[1].split("`")[1]
        total += _statuses_of_feed(feed)
    return total


def _real_fixtures_feed_values(league_key: str) -> Counter[str | None]:
    """The raw status values of the reader's entries (what A07a will see), counted."""
    entries = read_raw_fixture_entries(_response(_real_page(league_key))).entries
    return Counter(entry.ab for entry in entries)


# ----- the table: one test per mapped value, made up entries -----


def test_made_up_entry_with_status_1_maps_to_not_started() -> None:
    # MADE UP entry. The only mapped value (observed in the `fixtures` feed of both samples).
    result = map_raw_status(_made_up_entry("1").ab)
    assert result == MappedStatus(status=MatchStatus.NOT_STARTED, raw_status="1")
    assert result.is_known


def test_every_mapped_value_has_a_test_above() -> None:
    # If a row is added to the table, a one-value test must be added too: this list is the guard.
    assert set(FIXTURE_STATUS_TABLE) == {"1"}


def test_the_table_maps_only_to_real_match_statuses_and_cannot_be_changed() -> None:
    assert all(isinstance(status, MatchStatus) for status in FIXTURE_STATUS_TABLE.values())
    with pytest.raises(TypeError):
        FIXTURE_STATUS_TABLE["9"] = MatchStatus.LIVE  # type: ignore[index]


def test_the_table_and_the_seen_but_unmapped_values_do_not_overlap() -> None:
    assert not set(FIXTURE_STATUS_TABLE) & SEEN_BUT_UNMAPPED_RAW_STATUSES


# ----- unknown values: no crash, no guess -----


@pytest.mark.parametrize(
    "raw",
    [
        "3",  # seen in the `results` feed of the samples, deliberately not mapped
        "2",  # MADE UP: not seen anywhere
        "9",  # MADE UP
        "01",  # MADE UP: leading zero is not `1`
        " 1",  # MADE UP: a padded value is not trimmed and not guessed
        "1 ",  # MADE UP
        "LIVE",  # MADE UP: text status
        "live",  # MADE UP
        "1.0",  # MADE UP
        "١",  # MADE UP: an Arabic-Indic digit one is not `1`
    ],
)
def test_an_unknown_status_is_not_guessed_and_keeps_its_raw_text(raw: str) -> None:
    result = map_raw_status(_made_up_entry(raw).ab)
    assert result.status is None
    assert not result.is_known
    assert result.raw_status == raw


@pytest.mark.parametrize("raw", [None, "", " ", "\t\n"])
def test_no_usable_raw_text_gives_unknown_without_raw_text(raw: str | None) -> None:
    # MADE UP. A missing key (None) and an empty or blank value cannot be kept as raw text:
    # FixtureRecord.raw_status is NonEmptyStr.
    result = map_raw_status(raw)
    assert result == MappedStatus(status=None, raw_status=None)


def test_the_mapping_does_not_change_the_table_or_crash_on_odd_input() -> None:
    before = dict(FIXTURE_STATUS_TABLE)
    for raw in ("\x00", "1" * 10_000, "÷", "~", "¬", "None", "null"):
        assert map_raw_status(raw).status is None
    assert dict(FIXTURE_STATUS_TABLE) == before


def test_the_result_cannot_be_changed() -> None:
    result = map_raw_status("1")
    with pytest.raises(AttributeError):
        result.status = MatchStatus.LIVE  # type: ignore[misc]


# ----- the real samples, both leagues -----


@pytest.mark.parametrize("league_key", REAL)
def test_every_raw_status_in_the_reader_entries_is_mapped_or_deliberately_unknown(
    league_key: str,
) -> None:
    seen = _real_fixtures_feed_values(league_key)
    assert sum(seen.values()) == CHOSEN[league_key][1]
    assert None not in seen, "an entry without a status key"
    deliberately_unknown: set[str | None] = set(SEEN_BUT_UNMAPPED_RAW_STATUSES)
    for raw in seen:
        assert raw in FIXTURE_STATUS_TABLE or raw in deliberately_unknown, (
            f"raw status {raw!r} in the {league_key} sample is neither mapped nor listed"
        )


@pytest.mark.parametrize("league_key", REAL)
def test_the_reader_entries_of_a_real_sample_all_map_to_not_started(league_key: str) -> None:
    entries = read_raw_fixture_entries(_response(_real_page(league_key))).entries
    mapped = [map_raw_status(entry.ab) for entry in entries]
    assert len(mapped) == CHOSEN[league_key][1]
    assert all(item == MappedStatus(MatchStatus.NOT_STARTED, "1") for item in mapped)


@pytest.mark.parametrize("league_key", REAL)
def test_the_three_status_keys_agree_in_every_real_entry(league_key: str) -> None:
    entries = read_raw_fixture_entries(_response(_real_page(league_key))).entries
    assert all(entry.ab == entry.ac == entry.cr for entry in entries)


@pytest.mark.parametrize("league_key", REAL)
def test_every_status_in_every_feed_of_a_real_page_is_mapped_or_deliberately_unknown(
    league_key: str,
) -> None:
    seen = _every_feed_status_count(_real_page(league_key))
    listed: set[str | None] = {*FIXTURE_STATUS_TABLE, *SEEN_BUT_UNMAPPED_RAW_STATUSES}
    assert set(seen) == listed, f"{league_key}: seen {sorted(map(str, seen))} listed {listed}"


def test_the_real_samples_have_the_documented_counts_per_value() -> None:
    # `fixtures` 110 + `summary-fixtures` 22 and `results` 108 + `summary-results` 19 (EPL);
    # 120 + 16 and 107 + 15 (La Liga). Counted here by plain string methods, not by the reader.
    expected = {
        PREMIER_LEAGUE_KEY: Counter({"1": 110 + 22, "3": 108 + 19}),
        LA_LIGA_KEY: Counter({"1": 120 + 16, "3": 107 + 15}),
    }
    for league_key in sorted(CHOSEN):
        assert _every_feed_status_count(_real_page(league_key)) == expected[league_key]


# ----- the documented evidence cannot drift from the samples -----


def _documented_values() -> set[str]:
    text = BUILD_LOG.read_text(encoding="utf-8")
    assert DOC_SECTION_TITLE in text, f"docs/BUILD_LOG.md has no section {DOC_SECTION_TITLE!r}"
    section = text.split(DOC_SECTION_TITLE, 1)[1].split("\n### ", 1)[0]
    return set(DOC_ROW.findall(section))


def test_the_documented_status_values_equal_the_values_read_from_the_samples() -> None:
    seen: set[str] = set()
    for league_key in sorted(CHOSEN):
        counts = _every_feed_status_count(_real_page(league_key))
        seen |= {raw for raw in counts if raw is not None}
    assert _documented_values() == seen


def test_the_documented_values_equal_the_table_and_the_unmapped_list() -> None:
    assert _documented_values() == set(FIXTURE_STATUS_TABLE) | SEEN_BUT_UNMAPPED_RAW_STATUSES


# ----- the real samples are not changed by these tests -----


def _hashes() -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.glob("fixtures_*"))
        if path.is_file()
    }


def test_reading_the_real_samples_leaves_them_unchanged() -> None:
    before = _hashes()
    if not before:
        pytest.skip("no real fixtures_* samples in tests/fixtures/flashscore: nothing to compare")
    for league_key in sorted(CHOSEN):
        _every_feed_status_count(_real_page(league_key))
        for entry in read_raw_fixture_entries(_response(_real_page(league_key))).entries:
            map_raw_status(entry.ab)
    assert _hashes() == before
