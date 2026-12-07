"""Flashscore incidents request configuration (A13 step 1). Offline: no test touches the network.

The URL tests read the REAL `_notes.md` and the real samples (read only) and skip with a reason
when they are absent. The goal count checks the sample itself with a plain count, not any reader.
Files made in `tmp_path` are MADE UP.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from fanfeed.sources.fetch.request_headers import ForbiddenHeaderError, clean_request_headers
from fanfeed.sources.flashscore.incidents_config import (
    FLASHSCORE_INCIDENTS_CONFIG,
    INCIDENTS_QUERY_HASH,
    INCIDENTS_URL_PATTERN,
    FlashscoreIncidentsConfig,
    InvalidEventIdError,
    build_incidents_url,
)
from tests.unit.conftest import SampleHasher, hash_match_detail_samples

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
NOTES = SAMPLES / "_notes.md"
FINISHED_LINEUPS = SAMPLES / "lineups_finished_20261207-105333.json"
FINISHED_PAGE = SAMPLES / "match_detail_finished_20261207-105303.html"
LALIGA_FIXTURES_PAGE = SAMPLES / "fixtures_na_20261130-202219.html"
EPL_FIXTURES_PAGE = SAMPLES / "fixtures_na_20261129-091451.html"
FORBIDDEN = {"cookie", "set-cookie", "authorization"}
# (sample name in _notes.md, event id): the id comes from the sample's own URL, see the test below.
INCIDENT_SAMPLES = (
    ("lineups_finished_20261207-105333.json", "tUkaf7Sj"),
    ("match_detail_live_20261129-164504.json", "Y1N6nuy1"),
)


def _need(*paths: Path) -> None:
    for path in paths:
        if not path.is_file():
            pytest.skip(f"real sample {path.name} is not in tests/fixtures/flashscore")


def _notes_url_for(sample_name: str) -> str:
    _need(NOTES)
    text = NOTES.read_text(encoding="utf-8")
    match = re.search(rf"^## {re.escape(sample_name)}\n- URL: (\S+)$", text, re.MULTILINE)
    assert match, f"no entry for {sample_name} in _notes.md"
    return match.group(1)


@pytest.mark.parametrize(("sample_name", "event_id"), INCIDENT_SAMPLES)
def test_built_url_equals_the_url_in_the_notes(sample_name: str, event_id: str) -> None:
    assert build_incidents_url(event_id) == _notes_url_for(sample_name)


def test_the_event_id_is_the_one_in_the_notes_url_query() -> None:
    for sample_name, event_id in INCIDENT_SAMPLES:
        url = _notes_url_for(sample_name)
        assert re.search(r"[?&]eventId=([A-Za-z0-9]+)(&|$)", url)
        found = re.search(r"[?&]eventId=([A-Za-z0-9]+)", url)
        assert found is not None
        assert found.group(1) == event_id


def _fixture_entry_id(page: Path, home: str, away: str) -> str:
    """The AA (match id) of the fixtures entry that holds both team names. A plain text scan."""
    text = page.read_text(encoding="utf-8")
    found = [
        chunk[:8]
        for chunk in text.split("~AA÷")[1:]
        if f"¬AE÷{home}¬" in chunk and f"¬AF÷{away}¬" in chunk
    ]
    assert found, f"no entry for {home} v {away} in {page.name}"
    assert len(set(found)) == 1
    return found[0]


def test_event_id_equals_the_source_match_id_of_the_fixtures_page() -> None:
    _need(LALIGA_FIXTURES_PAGE, EPL_FIXTURES_PAGE)
    finished = _fixture_entry_id(LALIGA_FIXTURES_PAGE, "Atl. Madrid", "Betis")
    live = _fixture_entry_id(EPL_FIXTURES_PAGE, "Arsenal", "Manchester City")
    assert (finished, live) == tuple(event_id for _, event_id in INCIDENT_SAMPLES)
    for sample_name, event_id in INCIDENT_SAMPLES:
        assert f"eventId={event_id}&" in _notes_url_for(sample_name)


def test_the_placeholder_is_filled_and_the_hash_comes_from_the_one_place() -> None:
    url = build_incidents_url("AbCd1234")
    assert "{" not in url
    assert "eventId=AbCd1234&" in url
    assert f"_hash={INCIDENTS_QUERY_HASH}&" in url
    assert url.startswith("https://")
    assert "{event_id}" in INCIDENTS_URL_PATTERN


@pytest.mark.parametrize(
    "bad", ["", "   ", " tUkaf7Sj", "tUk af7Sj", "a&b=c", "id/../x", "é1234567"]
)
def test_an_unusable_event_id_is_refused_with_a_clear_error(bad: str) -> None:
    with pytest.raises(InvalidEventIdError, match="event id"):
        build_incidents_url(bad)


def test_a_made_up_config_with_another_hash_changes_the_url() -> None:
    other = FlashscoreIncidentsConfig(
        base_url="https://data.example.invalid",
        path="/q",
        query_hash="zzz9",
        project_id="1",
        url_pattern=INCIDENTS_URL_PATTERN,
        headers=(),
    )
    assert build_incidents_url("AbCd1234", other) == (
        "https://data.example.invalid/q?_hash=zzz9&eventId=AbCd1234&projectId=1"
    )


def test_a_config_without_the_event_placeholder_is_refused() -> None:
    with pytest.raises(ValueError, match="event_id"):
        FlashscoreIncidentsConfig(
            base_url="https://data.example.invalid",
            path="/q",
            query_hash="zzz9",
            project_id="1",
            url_pattern="{base_url}{path}?_hash={query_hash}&projectId={project_id}",
            headers=(),
        )


def test_headers_have_no_cookie_or_credentials_and_are_already_clean() -> None:
    headers = FLASHSCORE_INCIDENTS_CONFIG.request_headers()
    assert headers
    assert not {name.lower() for name in headers} & FORBIDDEN
    assert clean_request_headers(headers) == headers


def test_a_made_up_config_with_a_cookie_header_is_refused() -> None:
    with pytest.raises(ForbiddenHeaderError):
        FlashscoreIncidentsConfig(
            base_url="https://data.example.invalid",
            path="/q",
            query_hash="zzz9",
            project_id="1",
            url_pattern=INCIDENTS_URL_PATTERN,
            headers=(("Cookie", "MADE UP"),),
        )


def test_the_headers_are_a_copy() -> None:
    first = FLASHSCORE_INCIDENTS_CONFIG.request_headers()
    first["accept"] = "changed"
    assert FLASHSCORE_INCIDENTS_CONFIG.request_headers()["accept"] == "*/*"


def test_every_header_value_is_shown_in_both_sample_entries_of_the_notes() -> None:
    _need(NOTES)
    text = NOTES.read_text(encoding="utf-8")
    for sample_name, _ in INCIDENT_SAMPLES:
        entry = re.search(rf"^## {re.escape(sample_name)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
        assert entry
        for name, value in FLASHSCORE_INCIDENTS_CONFIG.headers:
            assert f"  - {name}: {value}\n" in entry.group(1)


def _count_goals(sample: dict[str, Any]) -> dict[str, int]:
    """Goals per side by a plain walk of the parsed sample. Not a reader."""
    counts = {"HOME": 0, "AWAY": 0}
    for participant in sample["data"]["findEventById"]["eventParticipants"]:
        side = participant["type"]["side"]
        for player in participant["lineup"]["players"]:
            counts[side] += sum(
                1 for i in player["incidents"] if i["__typename"] == "EventIncidentGoal"
            )
    return counts


def test_goal_incidents_per_team_equal_the_score_shown_in_the_sample() -> None:
    _need(FINISHED_LINEUPS, FINISHED_PAGE)
    page = FINISHED_PAGE.read_text(encoding="utf-8")
    title = re.search(r'<meta property="og:title" content="[^"]*? (\d+)-(\d+)">', page)
    assert title, "no score in the og:title of the finished match page"
    score = {"HOME": int(title.group(1)), "AWAY": int(title.group(2))}
    sample = json.loads(FINISHED_LINEUPS.read_text(encoding="utf-8"))
    assert _count_goals(sample) == score
    # Second, independent count: the whole file as text, no structure at all.
    text = FINISHED_LINEUPS.read_text(encoding="utf-8")
    assert text.count('"__typename":"EventIncidentGoal"') == sum(score.values())


def test_the_real_sample_guard_covers_the_match_detail_files(
    match_detail_sample_guard: dict[str, str],
) -> None:
    if not match_detail_sample_guard:
        pytest.skip("no match_detail_* or lineups_* samples in tests/fixtures/flashscore yet")
    assert "lineups_finished_20261207-105333.json" in match_detail_sample_guard
    assert all(len(digest) == 64 for digest in match_detail_sample_guard.values())


def test_the_hash_changes_when_a_made_up_match_detail_file_changes(tmp_path: Path) -> None:
    sample = tmp_path / "match_detail_finished_made_up.json"
    sample.write_text("MADE UP one", encoding="utf-8")
    (tmp_path / "lineups_made_up.json").write_text("MADE UP", encoding="utf-8")
    (tmp_path / "other_made_up.json").write_text("MADE UP", encoding="utf-8")
    before = hash_match_detail_samples(tmp_path)
    assert set(before) == {sample.name, "lineups_made_up.json"}
    sample.write_text("MADE UP two", encoding="utf-8")
    assert hash_match_detail_samples(tmp_path) != before
    assert hash_match_detail_samples(tmp_path / "missing") == {}


def test_the_older_guard_still_ignores_match_detail_files(
    tmp_path: Path, sample_hasher: SampleHasher
) -> None:
    (tmp_path / "match_detail_made_up.json").write_text("MADE UP", encoding="utf-8")
    assert sample_hasher(tmp_path) == {}
