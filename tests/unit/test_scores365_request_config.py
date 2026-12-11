"""365Scores request configuration (A17 step 2). Offline: no test touches the network.

The URL tests read the REAL `_notes.md` (read only) and skip with a reason when it is absent.
"""

import ast
import dataclasses
import re
from datetime import date
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit, urlunsplit

import pytest

from fanfeed.sources.fetch.request_headers import clean_request_headers
from fanfeed.sources.scores365 import request_config
from fanfeed.sources.scores365.request_config import (
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    SCORES365_REQUEST_CONFIG,
    InvalidDayError,
    InvalidGameIdError,
    Scores365RequestConfig,
    SeasonBound,
    UnknownLeagueError,
    build_day_url,
    build_game_url,
    format_day,
)

ROOT = Path(__file__).resolve().parents[2]
NOTES = ROOT / "tests" / "fixtures" / "scores365" / "_notes.md"
DAY_SAMPLE = "fixtures_na_20261211-103835.json"
LIVE_GAME_SAMPLE = "match_detail_live_20261129-164915.json"
FINISHED_GAME_SAMPLE = "match_detail_finished_20261211-103835.json"
FORBIDDEN = {"cookie", "set-cookie", "authorization"}
# The domain's league keys, as seeded in the core tables migration.
MIGRATION = ROOT / "supabase" / "migrations" / "20261128120000_create_core_tables.sql"


def _notes_entry(sample_name: str) -> str:
    if not NOTES.is_file():
        pytest.skip("tests/fixtures/scores365/_notes.md is not in the project")
    text = NOTES.read_text(encoding="utf-8")
    match = re.search(rf"^## {re.escape(sample_name)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert match, f"no entry for {sample_name} in _notes.md"
    return match.group(1)


def _notes_url_for(sample_name: str) -> str:
    found = re.search(r"^- URL: (\S+)$", _notes_entry(sample_name), re.MULTILINE)
    assert found
    return found.group(1)


def _all_webws_header_sets() -> list[dict[str, str]]:
    if not NOTES.is_file():
        pytest.skip("tests/fixtures/scores365/_notes.md is not in the project")
    text = NOTES.read_text(encoding="utf-8")
    entries = re.split(r"(?m)^## ", text)[1:]
    sets = [
        dict(re.findall(r"^  - ([a-z-]+): (.*)$", entry, re.MULTILINE))
        for entry in entries
        if "- URL: https://webws.365scores.com/" in entry
    ]
    assert sets
    return sets


def _without_parameter(url: str, name: str) -> str:
    """The URL text with exactly one query parameter removed; the rest is left as written."""
    parts = urlsplit(url)
    kept = [piece for piece in parts.query.split("&") if piece.split("=")[0] != name]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "&".join(kept), parts.fragment))


# --- leagues -------------------------------------------------------------------------------------


def test_both_leagues_are_present_with_valid_domain_keys() -> None:
    config = SCORES365_REQUEST_CONFIG
    assert {league.league_key for league in config.leagues} == {PREMIER_LEAGUE_KEY, LA_LIGA_KEY}
    if MIGRATION.is_file():
        seeded = MIGRATION.read_text(encoding="utf-8")
        for league in config.leagues:
            assert f"('{league.league_key}'," in seeded
    for league in config.leagues:
        assert league.competition_id.strip()
        assert config.league(league.league_key) is league


def test_an_unknown_league_key_raises_a_clear_error() -> None:
    with pytest.raises(UnknownLeagueError, match="bundesliga"):
        SCORES365_REQUEST_CONFIG.league("bundesliga")
    with pytest.raises(UnknownLeagueError):
        SCORES365_REQUEST_CONFIG.season_for("")


def test_a_league_cannot_have_a_blank_key_or_a_non_digit_competition_id() -> None:
    league_type = type(SCORES365_REQUEST_CONFIG.leagues[0])
    with pytest.raises(ValueError, match="league_key"):
        league_type(league_key=" ", competition_id="7")
    with pytest.raises(ValueError, match="competition_id"):
        league_type(league_key="x", competition_id="")
    with pytest.raises(ValueError, match="competition_id"):
        league_type(league_key="x", competition_id="7a")


# --- URLs against the real notes -----------------------------------------------------------------


def test_the_day_url_equals_the_url_in_the_notes() -> None:
    # The notes URL is the 2026-12-07 day list (langId=1). It has no lastUpdateId, so nothing is
    # dropped from it.
    assert build_day_url("2026-12-07") == _notes_url_for(DAY_SAMPLE)
    assert build_day_url(date(2026, 12, 7)) == _notes_url_for(DAY_SAMPLE)


def test_the_game_url_equals_the_url_in_the_notes_for_both_game_samples() -> None:
    assert build_game_url("4750769") == _notes_url_for(FINISHED_GAME_SAMPLE)
    # The live sample was captured on 2026-11-29 with another accept-language only; the URL is
    # the same form.
    assert build_game_url("4741992") == _notes_url_for(LIVE_GAME_SAMPLE)


def test_no_notes_url_has_a_last_update_id_so_nothing_is_dropped() -> None:
    # The step 1 section decided: the adapter uses the form WITHOUT lastUpdateId. To keep the
    # comparison honest the test removes exactly that parameter from the notes URLs; the removal
    # changes nothing, because the notes have none.
    for sample in (DAY_SAMPLE, LIVE_GAME_SAMPLE, FINISHED_GAME_SAMPLE):
        url = _notes_url_for(sample)
        assert _without_parameter(url, "lastUpdateId") == url
    assert "lastUpdateId" not in build_day_url("2026-12-07")
    assert "lastUpdateId" not in build_game_url("4750769")


def test_the_notes_url_of_the_other_language_day_list_differs_only_by_lang_and_day() -> None:
    older = _notes_url_for("live_list_na_20261129-092659.json")
    built = build_day_url("2026-11-29")
    assert older.replace("langId=9", "langId=1") == built


def test_built_urls_have_the_placeholders_filled() -> None:
    for url in (build_day_url("2026-12-07"), build_game_url("4750769")):
        assert "{" not in url
        assert "}" not in url
        assert url.startswith("https://webws.365scores.com/web/")
    query = dict(parse_qsl(urlsplit(build_game_url("4750769")).query))
    assert query["gameId"] == "4750769"
    day_query = dict(parse_qsl(urlsplit(build_day_url("2026-12-07")).query))
    assert day_query["startDate"] == day_query["endDate"] == "07/12/2026"


# --- bad input -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "game_id", ["", "   ", "47 50769", "4750769 ", "abc", "-1", "47.5", "４７"]
)
def test_a_bad_game_id_raises_a_clear_error(game_id: str) -> None:
    with pytest.raises(InvalidGameIdError):
        build_game_url(game_id)


@pytest.mark.parametrize(
    "day",
    [
        "",
        " ",
        "07/12/2026",
        "7-12-2026",
        "2026/12/07",
        "20261207",
        "2026-12-7",
        "2026-13-01",
        "2026-02-30",
        " 2026-12-07",
        "2026-12-07\n",
    ],
)
def test_an_unknown_day_format_raises_a_clear_error(day: str) -> None:
    with pytest.raises(InvalidDayError):
        build_day_url(day)


def test_format_day_pads_and_orders_the_parts() -> None:
    assert format_day(date(2026, 1, 5)) == "05/01/2026"
    assert format_day("2026-12-31") == "31/12/2026"


# --- the one place for the season-bound parameters ----------------------------------------------


def test_season_bound_values_are_read_from_the_one_named_place() -> None:
    config = SCORES365_REQUEST_CONFIG
    assert config.season_bound is request_config.SEASON_BOUND_PARAMETERS
    assert config.season_for(PREMIER_LEAGUE_KEY) in request_config.SEASON_BOUND_PARAMETERS
    changed = dataclasses.replace(
        config,
        season_bound=(
            SeasonBound(PREMIER_LEAGUE_KEY, season_num=133, stage_num=1),
            SeasonBound(LA_LIGA_KEY, season_num=100, stage_num=2),
        ),
    )
    assert changed.season_for(PREMIER_LEAGUE_KEY).season_num == 133
    assert changed.season_for(LA_LIGA_KEY) == SeasonBound(LA_LIGA_KEY, 100, 2)
    # The original is untouched: the objects are immutable.
    assert config.season_for(PREMIER_LEAGUE_KEY).season_num != 133


def test_no_built_request_url_carries_a_season_or_stage_parameter() -> None:
    # Observed in the samples: the day list and game data URLs have none. If this ever changes,
    # the season-bound place must be used by the builders and this test must be rewritten.
    for url in (build_day_url("2026-12-07"), build_game_url("4750769")):
        names = {name for name, _ in parse_qsl(urlsplit(url).query)}
        assert not names & {"seasonNum", "stageNum", "competitions", "matchupId"}


def test_the_season_numbers_are_written_in_one_module_only() -> None:
    package = ROOT / "src" / "fanfeed" / "sources" / "scores365"
    config = SCORES365_REQUEST_CONFIG
    numbers = {str(bound.season_num) for bound in config.season_bound}
    holders: set[str] = set()
    for path in package.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        for number in numbers:
            if re.search(rf"season_num={number}\b", text):
                holders.add(path.name)
    assert holders == {"request_config.py"}


def test_a_config_must_have_one_season_entry_per_league() -> None:
    config = SCORES365_REQUEST_CONFIG
    with pytest.raises(ValueError, match="season-bound"):
        dataclasses.replace(config, season_bound=config.season_bound[:1])
    with pytest.raises(ValueError, match="positive"):
        SeasonBound(PREMIER_LEAGUE_KEY, season_num=0, stage_num=1)


def test_a_config_rejects_a_pattern_without_its_placeholder() -> None:
    config = SCORES365_REQUEST_CONFIG
    with pytest.raises(ValueError, match="day_url_pattern"):
        dataclasses.replace(config, day_url_pattern="{base_url}/x?{common_query}")
    with pytest.raises(ValueError, match="game_url_pattern"):
        dataclasses.replace(config, game_url_pattern="{base_url}/x?{common_query}")
    with pytest.raises(ValueError, match="base_url"):
        dataclasses.replace(config, base_url="http://webws.365scores.com")


def test_changing_the_language_in_a_copy_changes_the_built_urls() -> None:
    other = dataclasses.replace(SCORES365_REQUEST_CONFIG, lang_id="9")
    assert "langId=9" in build_game_url("4750769", other)
    assert "langId=9" in build_day_url("2026-11-29", other)
    assert isinstance(other, Scores365RequestConfig)


# --- headers -------------------------------------------------------------------------------------


def test_headers_have_no_cookie_set_cookie_or_authorization() -> None:
    names = {name.lower() for name, _ in SCORES365_REQUEST_CONFIG.headers}
    assert not names & FORBIDDEN
    assert names


def test_headers_pass_the_a06_cleaning_unchanged() -> None:
    headers = SCORES365_REQUEST_CONFIG.request_headers()
    assert clean_request_headers(headers) == headers
    headers["x-test"] = "changed"
    assert "x-test" not in SCORES365_REQUEST_CONFIG.request_headers()


def test_every_configured_header_is_the_same_in_all_webws_notes_entries() -> None:
    entries = _all_webws_header_sets()
    for name, value in SCORES365_REQUEST_CONFIG.headers:
        for entry in entries:
            assert entry.get(name) == value, f"{name} differs in a notes entry"


def test_headers_left_out_really_differ_or_are_dropped_by_cleaning() -> None:
    entries = _all_webws_header_sets()
    configured = {name for name, _ in SCORES365_REQUEST_CONFIG.headers}
    for name in set(entries[0]) - configured:
        values = {entry.get(name) for entry in entries}
        cleaned_away = name not in clean_request_headers({name: "x"})
        assert cleaned_away or len(values) > 1, f"{name} is constant but not configured"


# --- the samples ---------------------------------------------------------------------------------


def test_the_configuration_module_imports_nothing_that_does_io_or_network() -> None:
    path = ROOT / "src" / "fanfeed" / "sources" / "scores365" / "request_config.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert imported == {
        "re",
        "dataclasses",
        "datetime",
        "urllib.parse",
        "fanfeed.sources.fetch.request_headers",
    }
    calls = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert "open" not in calls
