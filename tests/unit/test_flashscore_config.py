"""Flashscore league configuration (A07 step 2). Offline: no test touches the network.

The URL test reads the REAL `_notes.md` (read only) and compares. Everything else is MADE UP
or built in `tmp_path`.
"""

import re
from pathlib import Path

import pytest

from fanfeed.domain.models import League
from fanfeed.sources.fetch.request_headers import ForbiddenHeaderError, clean_request_headers
from fanfeed.sources.flashscore.config import (
    FLASHSCORE_FIXTURES_CONFIG,
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    FlashscoreFixturesConfig,
    FlashscoreLeague,
    UnknownLeagueError,
    build_fixtures_url,
)

ROOT = Path(__file__).resolve().parents[2]
NOTES = ROOT / "tests" / "fixtures" / "flashscore" / "_notes.md"
MIGRATION = ROOT / "supabase" / "migrations" / "20261128120000_create_core_tables.sql"
# Chosen sample per league (docs/BUILD_LOG.md, A07 step 1): the HTML fixtures page.
CHOSEN_SAMPLE = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
FORBIDDEN = {"cookie", "set-cookie", "authorization"}


def _notes_url_for(sample_name: str) -> str:
    text = NOTES.read_text(encoding="utf-8")
    match = re.search(rf"^## {re.escape(sample_name)}\n- URL: (\S+)$", text, re.MULTILINE)
    assert match, f"no entry for {sample_name} in _notes.md"
    return match.group(1)


def test_both_leagues_are_present() -> None:
    keys = {league.league_key for league in FLASHSCORE_FIXTURES_CONFIG.leagues}
    assert keys == {PREMIER_LEAGUE_KEY, LA_LIGA_KEY}


def test_league_keys_are_valid_domain_keys() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    for league in FLASHSCORE_FIXTURES_CONFIG.leagues:
        # Accepted by the domain model, and seeded in the database migration.
        assert League(id=league.league_key, name="made up name").id == league.league_key
        assert f"('{league.league_key}'," in sql


def test_identifiers_are_non_empty() -> None:
    for league in FLASHSCORE_FIXTURES_CONFIG.leagues:
        for value in (league.country_slug, league.league_slug, league.tournament_id):
            assert value.strip()
        assert league.stage_id.strip()


def test_an_empty_identifier_is_refused() -> None:
    with pytest.raises(ValueError, match="tournament_id"):
        FlashscoreLeague("k", "england", "epl", "", "stage")


def test_a_duplicate_league_key_is_refused() -> None:
    league = FlashscoreLeague("k", "england", "epl", "t", "s")
    with pytest.raises(ValueError, match="twice"):
        FlashscoreFixturesConfig("https://example.invalid", "/{country_slug}", (), (league, league))


@pytest.mark.skipif(not NOTES.is_file(), reason="tests/fixtures/flashscore/_notes.md is absent")
@pytest.mark.parametrize("league_key", sorted(CHOSEN_SAMPLE))
def test_built_url_equals_the_url_in_the_notes(league_key: str) -> None:
    assert build_fixtures_url(league_key) == _notes_url_for(CHOSEN_SAMPLE[league_key])


def test_unknown_league_key_raises_a_clear_error() -> None:
    with pytest.raises(UnknownLeagueError, match="bundesliga") as info:
        build_fixtures_url("bundesliga")
    assert "premier-league" in str(info.value)
    assert isinstance(info.value, ValueError)


def test_headers_have_no_credentials() -> None:
    names = {name.lower() for name, _ in FLASHSCORE_FIXTURES_CONFIG.headers}
    assert names
    assert not names & FORBIDDEN


def test_headers_pass_a06_cleaning_unchanged() -> None:
    headers = FLASHSCORE_FIXTURES_CONFIG.request_headers()
    assert clean_request_headers(headers) == headers


def test_headers_are_taken_from_the_notes_for_both_samples() -> None:
    if not NOTES.is_file():
        pytest.skip("tests/fixtures/flashscore/_notes.md is absent")
    text = NOTES.read_text(encoding="utf-8")
    for sample in CHOSEN_SAMPLE.values():
        entry = text.split(f"## {sample}\n", 1)[1].split("\n## ", 1)[0]
        for name, value in FLASHSCORE_FIXTURES_CONFIG.headers:
            assert f"  - {name}: {value}\n" in entry


def test_a_credential_header_is_refused_by_cleaning() -> None:
    # MADE UP header: proves the cleaning rule the configuration relies on.
    with pytest.raises(ForbiddenHeaderError):
        clean_request_headers({"Cookie": "made-up"})


def test_a_header_that_cleaning_would_change_is_refused() -> None:
    league = FlashscoreLeague("k", "england", "epl", "t", "s")
    with pytest.raises(ValueError, match="clean"):
        FlashscoreFixturesConfig("https://example.invalid", "/x", (("User-Agent", "x"),), (league,))


def test_returned_headers_are_a_copy() -> None:
    first = FLASHSCORE_FIXTURES_CONFIG.request_headers()
    first["accept"] = "changed"
    assert FLASHSCORE_FIXTURES_CONFIG.request_headers()["accept"] != "changed"
