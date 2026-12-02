"""Flashscore kickoff conversion (A07a part 2, build 1). Offline: no network.

Two kinds of input:
- the REAL samples in tests/fixtures/flashscore (read only; tests skip with a reason when a
  sample is absent). Raw values were read by hand from the samples, and the expected UTC time was
  worked out separately with `date -u -d @<value>` (not with the code under test);
- values MADE UP in this file (never saved under tests/fixtures).
"""

import hashlib
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY
from fanfeed.sources.flashscore.fixtures_reader import read_raw_fixture_entries
from fanfeed.sources.flashscore.kickoff import kickoff_to_utc

SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "flashscore"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
# Capture time (UTC) of each page, from tests/fixtures/flashscore/_notes.md.
CAPTURED = {
    PREMIER_LEAGUE_KEY: datetime(2026, 11, 29, 9, 14, 51, tzinfo=UTC),
    LA_LIGA_KEY: datetime(2026, 11, 30, 20, 22, 19, tzinfo=UTC),
}
# Evidence documented in docs/BUILD_LOG.md: the page's own `tudate` (midnight UTC of the capture
# day) and the first `"from":` value (a server epoch a few seconds or minutes before capture).
PAGE_TUDATE = {PREMIER_LEAGUE_KEY: "1795910400", LA_LIGA_KEY: "1795996800"}
PAGE_FROM = {PREMIER_LEAGUE_KEY: "1795943505", LA_LIGA_KEY: "1796070141"}
# (league, match id AA, raw AD read by hand, expected UTC). Each id and value was read from the
# `fixtures` feed of the page above; expected values come from `date -u -d @<AD>`.
REAL_CASES = [
    (PREMIER_LEAGUE_KEY, "U5EV20Ls", "1795953600", datetime(2026, 11, 29, 12, 0, tzinfo=UTC)),
    (PREMIER_LEAGUE_KEY, "6TzEpJ5D", "1795961100", datetime(2026, 11, 29, 14, 5, tzinfo=UTC)),
    (PREMIER_LEAGUE_KEY, "Y7dcVAyq", "1801330200", datetime(2027, 1, 30, 17, 30, tzinfo=UTC)),
    (LA_LIGA_KEY, "SYXHE5ln", "1796234400", datetime(2026, 12, 2, 18, 0, tzinfo=UTC)),
    (LA_LIGA_KEY, "4v9a9AC6", "1796243400", datetime(2026, 12, 2, 20, 30, tzinfo=UTC)),
    (LA_LIGA_KEY, "GWTmfgPh", "1803830400", datetime(2027, 2, 28, 16, 0, tzinfo=UTC)),
]
CASE_PARAMS = [pytest.param(*case, id=f"{case[0]}-{case[1]}") for case in REAL_CASES]


def _page(league_key: str) -> Path:
    path = SAMPLES / PAGES[league_key]
    if not path.is_file():
        pytest.skip(f"real sample {PAGES[league_key]} is absent from tests/fixtures/flashscore")
    return path


def _entries_by_id(league_key: str) -> dict[str, str | None]:
    raw = RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/fixtures/",
        status=200,
        headers={},
        body=_page(league_key).read_bytes(),
        fetched_at=CAPTURED[league_key],
        elapsed_ms=0,
    )
    return {entry.aa: entry.ad for entry in read_raw_fixture_entries(raw).entries}


@pytest.mark.parametrize(("league_key", "match_id", "raw_ad", "expected"), CASE_PARAMS)
def test_real_entry_converts_to_hand_worked_utc(
    league_key: str, match_id: str, raw_ad: str, expected: datetime
) -> None:
    raw_from_reader = _entries_by_id(league_key)[match_id]
    assert raw_from_reader == raw_ad  # the hand-read raw value is what the reader returns
    assert raw_from_reader is not None
    assert kickoff_to_utc(raw_from_reader) == expected


@pytest.mark.parametrize(("league_key", "match_id", "raw_ad", "expected"), CASE_PARAMS)
def test_result_is_aware_and_utc(
    league_key: str, match_id: str, raw_ad: str, expected: datetime
) -> None:
    result = kickoff_to_utc(raw_ad)
    assert result.tzinfo is not None
    assert result.utcoffset() == timedelta(0)
    assert result.tzinfo is UTC


@pytest.mark.parametrize("league_key", [PREMIER_LEAGUE_KEY, LA_LIGA_KEY])
def test_documented_zone_evidence_matches_samples(league_key: str) -> None:
    text = _page(league_key).read_text(encoding="utf-8")
    assert f"tudate = {PAGE_TUDATE[league_key]};" in text
    assert re.findall(r'"from":(\d+)', text)[0] == PAGE_FROM[league_key]
    captured = CAPTURED[league_key]
    # tudate is midnight UTC of the capture day.
    tudate = kickoff_to_utc(PAGE_TUDATE[league_key])
    assert tudate == captured.replace(hour=0, minute=0, second=0)
    # `from` is a UTC epoch within a few minutes of the capture (EPL: 186 s before, La Liga: 2 s
    # after, as read from the samples).
    gap = abs((captured - kickoff_to_utc(PAGE_FROM[league_key])).total_seconds())
    assert gap < 600


@pytest.mark.parametrize("league_key", [PREMIER_LEAGUE_KEY, LA_LIGA_KEY])
def test_every_real_kickoff_is_after_the_capture(league_key: str) -> None:
    captured = CAPTURED[league_key]
    for raw_ad in _entries_by_id(league_key).values():
        assert raw_ad is not None
        assert kickoff_to_utc(raw_ad) > captured


# Made up: empty, letters, 9 digits, 11 digits, a trailing space, and ten non-ASCII digits.
OTHER_FORMS = ["", "abc", "179595360", "17959536000", "1795953600 ", "\u0661" * 10]


@pytest.mark.parametrize("raw_ad", OTHER_FORMS)
def test_made_up_values_in_another_form_are_not_guessed(raw_ad: str) -> None:
    with pytest.raises(ValueError, match="10 ASCII digits"):
        kickoff_to_utc(raw_ad)


def test_made_up_epoch_zero_is_utc_midnight_of_1970() -> None:
    assert kickoff_to_utc("0000000000") == datetime(1970, 1, 1, tzinfo=UTC)


def test_real_samples_are_unchanged() -> None:
    before = _hashes()
    for key in PAGES:
        _entries_by_id(key)
    assert _hashes() == before
    assert before, "no real sample found"


def _hashes() -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.glob("fixtures_*"))
        if path.is_file()
    }
