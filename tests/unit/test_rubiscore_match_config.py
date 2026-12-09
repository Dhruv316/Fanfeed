"""Rubiscore match data request configuration (A15 step 1). Offline: no test touches the network.

The URL tests read the REAL `_notes.md` (read only) and skip with a reason when it is absent.
The match id and page parts come from the real sample itself, read with plain json.
"""

import json
import re
from pathlib import Path

import pytest

from fanfeed.sources.fetch.request_headers import ForbiddenHeaderError, clean_request_headers
from fanfeed.sources.rubiscore.match_config import (
    MATCH_URL_PATTERN,
    RUBISCORE_MATCH_CONFIG,
    InvalidMatchIdError,
    InvalidMatchPageError,
    RubiscoreMatchConfig,
    build_match_page_url,
    build_match_url,
)

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "tests" / "fixtures" / "rubiscore"
NOTES = SAMPLES / "_notes.md"
MATCH_SAMPLE = SAMPLES / "match_detail_live_20261129-164103.json"
FORBIDDEN = {"cookie", "set-cookie", "authorization"}


def _need(*paths: Path) -> None:
    for path in paths:
        if not path.is_file():
            pytest.skip(f"real sample {path.name} is not in tests/fixtures/rubiscore")


def _notes_entry(sample_name: str) -> str:
    _need(NOTES)
    text = NOTES.read_text(encoding="utf-8")
    match = re.search(rf"^## {re.escape(sample_name)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert match, f"no entry for {sample_name} in _notes.md"
    return match.group(1)


def _notes_url_for(sample_name: str) -> str:
    found = re.search(r"^- URL: (\S+)$", _notes_entry(sample_name), re.MULTILINE)
    assert found
    return found.group(1)


def _sample_match() -> dict[str, object]:
    _need(MATCH_SAMPLE)
    data = json.loads(MATCH_SAMPLE.read_text(encoding="utf-8"))
    match: dict[str, object] = data["data"]["match"]
    return match


def test_built_url_equals_the_url_in_the_notes() -> None:
    match_id = str(_sample_match()["eventId"])
    assert build_match_url(match_id) == _notes_url_for(MATCH_SAMPLE.name)


def test_built_url_equals_the_url_of_the_polling_runs_in_the_notes() -> None:
    _need(NOTES)
    notes = NOTES.read_text(encoding="utf-8")
    urls = set(re.findall(r"^- Request URL: (\S+/api/match/\S+)$", notes, re.MULTILINE))
    assert urls == {build_match_url(str(_sample_match()["eventId"]))}


def test_the_match_id_is_the_event_id_of_the_list_entry() -> None:
    _need(SAMPLES / "fixtures_na_20261129-092201.json")
    lists = json.loads((SAMPLES / "fixtures_na_20261129-092201.json").read_text(encoding="utf-8"))
    entries = [m for league in lists["data"] for m in league["matches"]]
    entry = next(m for m in entries if m["slug"] == "arsenal-manchester-city")
    assert str(entry["eventId"]) == str(_sample_match()["eventId"])
    assert entry["customId"] == _sample_match()["shortcode"]


def test_the_page_url_equals_the_referer_in_the_notes() -> None:
    match = _sample_match()
    page = build_match_page_url(str(match["slug"]), str(match["shortcode"]))
    assert f"- referer: {page}\n" in _notes_entry(MATCH_SAMPLE.name)
    assert _notes_url_for("match_detail_live_20261129-164002.txt").startswith(page + "?")


def test_the_placeholders_are_filled() -> None:
    url = build_match_url("12345")
    assert "{" not in url
    assert "}" not in url
    assert url == "https://rubiscore.com/api/match/12345?locale=en-US"
    assert "{match_id}" in MATCH_URL_PATTERN


@pytest.mark.parametrize("bad", ["", "   ", "12 34", "12a34", "1000016731x", "-5", "１２３", "1.5"])
def test_a_bad_match_id_is_refused(bad: str) -> None:
    with pytest.raises(InvalidMatchIdError):
        build_match_url(bad)


@pytest.mark.parametrize(
    ("slug", "code"),
    [("", "laR"), ("arsenal city", "laR"), ("arsenal-city", ""), ("arsenal-city", "la-R")],
)
def test_a_bad_match_page_is_refused(slug: str, code: str) -> None:
    with pytest.raises(InvalidMatchPageError):
        build_match_page_url(slug, code)


def test_the_headers_hold_no_credentials() -> None:
    names = {name.lower() for name in RUBISCORE_MATCH_CONFIG.request_headers()}
    assert not names & FORBIDDEN
    assert not {n.lower() for n in RUBISCORE_MATCH_CONFIG.request_headers("https://x/")} & FORBIDDEN


def test_the_headers_pass_a06_cleaning_unchanged() -> None:
    page = build_match_page_url("arsenal-manchester-city", "laR")
    for headers in (
        RUBISCORE_MATCH_CONFIG.request_headers(),
        RUBISCORE_MATCH_CONFIG.request_headers(page),
    ):
        assert clean_request_headers(headers) == headers


def test_the_headers_are_a_fresh_copy() -> None:
    first = RUBISCORE_MATCH_CONFIG.request_headers()
    first["x-made-up"] = "1"
    assert "x-made-up" not in RUBISCORE_MATCH_CONFIG.request_headers()


def test_every_configured_header_is_in_the_notes_for_the_match_request() -> None:
    entry = _notes_entry(MATCH_SAMPLE.name)
    for name, value in RUBISCORE_MATCH_CONFIG.headers:
        assert f"  - {name}: {value}\n" in entry


def test_a_config_with_a_credential_header_is_refused() -> None:
    with pytest.raises(ForbiddenHeaderError):
        clean_request_headers({"Cookie": "MADE UP"})
    with pytest.raises(ValueError, match="headers must already be clean"):
        RubiscoreMatchConfig(
            base_url="https://rubiscore.com",
            locale="en-US",
            url_pattern=MATCH_URL_PATTERN,
            page_url_pattern=RUBISCORE_MATCH_CONFIG.page_url_pattern,
            headers=(("User-Agent", "MADE UP"),),
        )


def test_a_config_with_a_missing_placeholder_is_refused() -> None:
    with pytest.raises(ValueError, match="url_pattern must contain"):
        RubiscoreMatchConfig(
            base_url="https://rubiscore.com",
            locale="en-US",
            url_pattern="{base_url}/api/match?locale={locale}",
            page_url_pattern=RUBISCORE_MATCH_CONFIG.page_url_pattern,
            headers=(),
        )
