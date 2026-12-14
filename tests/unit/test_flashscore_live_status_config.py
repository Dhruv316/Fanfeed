"""Flashscore day feed request configuration (A10 step 2). Offline: no test touches the network.

The URL tests read the REAL `_notes.md` and the A10 step 1 study in docs/BUILD_LOG.md (read only)
and skip with a reason when what they compare against is absent. Objects made in a test are
MADE UP.
"""

import dataclasses
import re
from pathlib import Path
from typing import Any

import pytest

from fanfeed.sources.fetch.request_headers import ForbiddenHeaderError, clean_request_headers
from fanfeed.sources.flashscore.live_status_config import (
    DAY_FEED_URL_PATTERN,
    FLASHSCORE_DAY_FEED_CONFIG,
    FlashscoreDayFeedConfig,
    InvalidDayOffsetError,
    InvalidSportError,
    build_day_feed_url,
    build_finished_tab_day_feed_url,
    build_live_tab_day_feed_url,
)
from tests.unit.conftest import SampleHasher

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
NOTES = SAMPLES / "_notes.md"
BUILD_LOG = ROOT / "docs" / "BUILD_LOG.md"
LIVE_SAMPLE = "live_list_live_20261213-153824.txt"
FINISHED_SAMPLE = "fixtures_finished_20261213-205701.txt"
FORBIDDEN = {"cookie", "set-cookie", "authorization"}
FEED_PREFIX = "/x/feed/"


def _notes_url_or_skip(sample_name: str) -> str:
    if not NOTES.is_file():
        pytest.skip("tests/fixtures/flashscore/_notes.md is not in this checkout")
    text = NOTES.read_text(encoding="utf-8")
    match = re.search(rf"^## {re.escape(sample_name)}\n- URL: (\S+)$", text, re.MULTILINE)
    if match is None:
        pytest.skip(
            f"_notes.md has no entry for {sample_name} (the 2026-12-13 day feed samples were "
            "added without notes in this checkout); the log-based test below still runs"
        )
    return match.group(1)


def _step_one_url(sample_name: str) -> str:
    """The request cell of the sample's row in the A10 step 1 table (the study's own record)."""
    if not BUILD_LOG.is_file():
        pytest.skip("docs/BUILD_LOG.md is not in this checkout")
    for line in BUILD_LOG.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"| `{sample_name}`"):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            found = re.search(r"`([^`]+)`", cells[2])
            assert found is not None, f"no URL in the row of {sample_name}"
            return found.group(1)
    pytest.skip(f"the A10 step 1 table has no row for {sample_name}")


def _tail(url: str) -> str:
    assert FEED_PREFIX in url, f"{url!r} is not a text feed URL"
    return url.split(FEED_PREFIX, 1)[1]


@pytest.mark.parametrize(
    ("sample_name", "builder"),
    [
        (LIVE_SAMPLE, build_live_tab_day_feed_url),
        (FINISHED_SAMPLE, build_finished_tab_day_feed_url),
    ],
)
def test_built_url_equals_the_url_in_the_notes(sample_name: str, builder: object) -> None:
    expected = _notes_url_or_skip(sample_name)
    assert callable(builder)
    assert builder() == expected


def test_live_form_matches_the_step_one_record_after_the_host() -> None:
    # The live sample's row gives only `.../x/feed/<tail>` (no notes entry): the host of the
    # live URL is therefore UNVERIFIED and only the tail is compared.
    assert _tail(build_live_tab_day_feed_url()) == _tail(_step_one_url(LIVE_SAMPLE))


def test_finished_form_matches_the_step_one_record_in_full() -> None:
    assert build_finished_tab_day_feed_url() == _step_one_url(FINISHED_SAMPLE)


def test_the_two_forms_differ_only_in_the_day_offset() -> None:
    live = build_live_tab_day_feed_url()
    finished = build_finished_tab_day_feed_url()
    assert live != finished
    assert live.replace("f_1_0_", "f_1_-1_") == finished


def test_the_general_builder_gives_the_same_urls_as_the_two_forms() -> None:
    assert build_day_feed_url("football", 0) == build_live_tab_day_feed_url()
    assert build_day_feed_url("football", "-1") == build_finished_tab_day_feed_url()
    assert build_day_feed_url(" Football ", " 0 ") == build_live_tab_day_feed_url()


def test_every_placeholder_is_filled() -> None:
    for offset in (0, -1):
        url = build_day_feed_url("football", offset)
        assert "{" not in url
        assert "}" not in url
        assert url.startswith("https://")
    assert DAY_FEED_URL_PATTERN.count("{") == 8


@pytest.mark.parametrize("sport", ["", "   ", "tennis", "1", "football;"])
def test_an_empty_or_unknown_sport_is_refused(sport: str) -> None:
    with pytest.raises(InvalidSportError):
        build_day_feed_url(sport, 0)


@pytest.mark.parametrize("offset", ["", "  ", "today", "0.5", "1", 1, 2, -2, 99, True, False])
def test_an_empty_or_unknown_day_offset_is_refused(offset: int | str) -> None:
    with pytest.raises(InvalidDayOffsetError):
        build_day_feed_url("football", offset)


def test_the_error_message_names_what_is_allowed() -> None:
    with pytest.raises(InvalidDayOffsetError, match="-1"):
        build_day_feed_url("football", 5)
    with pytest.raises(InvalidSportError, match="football"):
        build_day_feed_url("tennis", 0)


@pytest.mark.parametrize(
    ("field", "value", "expected_piece"),
    [
        ("project_id", "27", "/27/x/feed/"),
        ("version_segment", "y", "/26/y/feed/"),
        ("timezone_like", "6", "_6_en-india_"),
        ("locale", "en-gb", "_5_en-gb_"),
        ("last_segment", "2", "_en-india_2"),
    ],
)
def test_version_bound_values_are_read_from_the_one_configuration(
    field: str, value: str, expected_piece: str
) -> None:
    changes: dict[str, Any] = {field: value}
    changed = dataclasses.replace(FLASHSCORE_DAY_FEED_CONFIG, **changes)
    original = build_live_tab_day_feed_url()
    url = build_live_tab_day_feed_url(config=changed)
    assert url != original
    assert expected_piece in url
    assert expected_piece not in original
    # the module-level configuration is untouched by building a copy
    assert build_live_tab_day_feed_url() == original


def test_the_configuration_is_immutable() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        FLASHSCORE_DAY_FEED_CONFIG.project_id = "99"  # type: ignore[misc]


def test_the_configuration_refuses_a_broken_value() -> None:
    with pytest.raises(ValueError, match="base_url"):
        dataclasses.replace(FLASHSCORE_DAY_FEED_CONFIG, base_url="http://example.test")
    with pytest.raises(ValueError, match="project_id"):
        dataclasses.replace(FLASHSCORE_DAY_FEED_CONFIG, project_id="")
    with pytest.raises(ValueError, match="url_pattern"):
        dataclasses.replace(FLASHSCORE_DAY_FEED_CONFIG, url_pattern="{base_url}/feed")


def test_headers_hold_no_cookie_or_credential_and_pass_the_cleaning_unchanged() -> None:
    headers = FLASHSCORE_DAY_FEED_CONFIG.request_headers()
    assert headers
    assert not {name.lower() for name in headers} & FORBIDDEN
    assert clean_request_headers(headers) == headers
    assert all(name == name.lower() for name in headers)


def test_headers_hold_no_token_like_value() -> None:
    names = set(FLASHSCORE_DAY_FEED_CONFIG.request_headers())
    assert not names & {"x-fsign", "x-signature", "if-none-match"}


def test_the_headers_copy_is_fresh() -> None:
    first = FLASHSCORE_DAY_FEED_CONFIG.request_headers()
    first["accept"] = "changed"
    assert FLASHSCORE_DAY_FEED_CONFIG.request_headers()["accept"] == "*/*"


def test_a_config_with_a_cookie_or_an_unclean_header_is_refused() -> None:
    with pytest.raises(ForbiddenHeaderError):
        dataclasses.replace(FLASHSCORE_DAY_FEED_CONFIG, headers=(("Cookie", "MADE UP"),))
    with pytest.raises(ValueError, match="clean"):
        dataclasses.replace(FLASHSCORE_DAY_FEED_CONFIG, headers=(("user-agent", "MADE UP"),))


def test_building_urls_leaves_the_real_samples_unchanged(
    sample_hasher: SampleHasher, tmp_path: Path
) -> None:
    if not SAMPLES.is_dir():
        pytest.skip("tests/fixtures/flashscore is not in this checkout")
    before = {p.name: p.read_bytes() for p in SAMPLES.iterdir() if p.is_file()}
    build_live_tab_day_feed_url()
    build_finished_tab_day_feed_url()
    after = {p.name: p.read_bytes() for p in SAMPLES.iterdir() if p.is_file()}
    assert before == after
    # the helper of the older tests still ignores a made-up folder (nothing to hash there)
    assert sample_hasher(tmp_path) == {}


def test_a_copy_of_the_configuration_is_a_new_object_of_the_same_type() -> None:
    copy = dataclasses.replace(FLASHSCORE_DAY_FEED_CONFIG)
    assert isinstance(copy, FlashscoreDayFeedConfig)
    assert copy == FLASHSCORE_DAY_FEED_CONFIG
