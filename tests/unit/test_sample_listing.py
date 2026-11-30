"""The sample-listing helper (A06b-2a). Every file here is MADE UP, in a temporary folder."""

import hashlib
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fanfeed.domain.enums import Source
from fanfeed.sources import sample_listing
from fanfeed.sources.sample_listing import (
    SampleFile,
    is_ignored_name,
    latest_sample,
    list_samples,
    parse_sample_name,
)
from fanfeed.tools.samples import constants as tool_constants
from fanfeed.tools.samples import naming as tool_naming

SOURCE = Source.FLASHSCORE


def put(fixtures: Path, source: Source, name: str, body: bytes = b"{}") -> Path:
    """Write one made-up file into `<fixtures>/<source>/`."""
    folder = fixtures / source.value
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(body)
    return path


def names(samples: tuple[SampleFile, ...]) -> list[str]:
    return [sample.name for sample in samples]


@pytest.fixture
def fixtures(tmp_path: Path) -> Path:
    folder = tmp_path / "fixtures"
    folder.mkdir()
    return folder


# ---- the naming rule ----------------------------------------------------------------------------


def test_a_name_is_split_into_its_parts_and_the_time_is_utc() -> None:
    parsed = parse_sample_name("match_detail_live_20261130-093005.json")
    assert parsed is not None
    assert (parsed.what, parsed.state, parsed.extension) == ("match_detail", "live", "json")
    assert parsed.taken_at == datetime(2026, 11, 30, 9, 30, 5, tzinfo=UTC)
    assert parsed.taken_at.utcoffset() is not None and parsed.sequence == 1


def test_the_tie_breaker_number_is_the_sequence() -> None:
    parsed = parse_sample_name("fixtures_na_20261130-093005-2.html")
    assert parsed is not None and parsed.sequence == 2 and parsed.extension == "html"
    again = parse_sample_name("fixtures_na_20261130-093005-17.txt")
    assert again is not None and again.sequence == 17


@pytest.mark.parametrize(
    "name",
    [
        "fixtures_na_20261130-093005.csv",  # extension not in the rule
        "fixtures_na_20261130-093005",  # no extension
        "standings_na_20261130-093005.json",  # unknown what
        "fixtures_started_20261130-093005.json",  # unknown state
        "fixtures_na_20261330-093005.json",  # month 13
        "fixtures_na_20261130-096005.json",  # minute 60
        "fixtures_na_20261130-0930.json",  # time too short
        "fixtures_na_20261130-093005-1234.json",  # tie-breaker too long
        "fixtures_na_20261130-093005-.json",  # empty tie-breaker
        "Fixtures_na_20261130-093005.json",  # upper case
        "fixtures_na_20261130-093005.json.bak",  # something after the extension
        "xfixtures_na_20261130-093005.json",  # something before the what
        "fixtures_na_20261130-093005.JSON",  # upper-case extension
        "fixtures_na_٢٠٢٦١١٣٠-٠٩٣٠٠٥.json",  # non-ASCII digits
        "notes.md",
        "",
    ],
)
def test_a_name_that_breaks_the_rule_is_not_a_sample(name: str) -> None:
    assert parse_sample_name(name) is None


@pytest.mark.parametrize(
    "name",
    [
        "HANDMADE_fixtures_na_20261130-093005.json",
        "HANDMADE_small.har",
        "_notes.md",
        "_poll_fixtures_20261130-093005.jsonl",
        "_fixtures_na_20261130-093005.json",
    ],
)
def test_made_up_files_and_underscore_files_are_ignored(name: str) -> None:
    assert is_ignored_name(name)
    assert parse_sample_name(name) is None


def test_a_real_looking_name_is_not_ignored() -> None:
    assert not is_ignored_name("fixtures_na_20261130-093005.json")
    assert not is_ignored_name("handmade_fixtures_na_20261130-093005.json")  # only HANDMADE_


def test_the_vocabulary_is_the_same_as_the_one_of_the_sample_tools() -> None:
    assert sample_listing.WHATS == tool_constants.WHATS
    assert sample_listing.STATES == tool_constants.STATES
    assert sample_listing.ALL_WHATS == tool_constants.ALL_WHATS
    assert sample_listing.ALL_STATES == tool_constants.ALL_STATES
    assert sample_listing.EXTENSIONS == tool_constants.EXTENSIONS
    assert sample_listing.POLL_STATE == tool_constants.POLL_STATE
    assert sample_listing.UNLABELED == tool_constants.UNLABELED
    assert sample_listing.TIMESTAMP_FORMAT == tool_constants.TIMESTAMP_FORMAT


def test_the_names_are_read_like_the_sample_tools_read_them() -> None:
    candidates = [
        "fixtures_na_20261130-093005.json",
        "fixtures_na_20261130-093005-2.json",
        "match_detail_lineup_unpublished_20260101-000000.html",
        "lineups_lineup_unpublished_20260101-000000.txt",
        "ratings_poll_20261130-235959-99.json",
        "live_list_unlabeled_20261130-093005.json",
        "unlabeled_unlabeled_20261130-093005.txt",
        "fixtures_na_20261330-093005.json",
        "fixtures_na_20261130-093005.csv",
        "notes.md",
        "_notes.md",
        "HANDMADE_fixtures_na_20261130-093005.json",
    ]
    for name in candidates:
        mine = parse_sample_name(name)
        theirs = tool_naming.parse_sample_name(name)
        if theirs is None:
            assert mine is None, name
            continue
        assert mine is not None, name
        assert (mine.what, mine.state, mine.extension) == (
            theirs.what,
            theirs.state,
            theirs.extension,
        )
        assert mine.taken_at.strftime(sample_listing.TIMESTAMP_FORMAT) == theirs.stamp
        assert mine.sequence == (theirs.discriminator or 1)


# ---- listing ------------------------------------------------------------------------------------


def test_samples_come_back_oldest_first_whatever_the_file_system_order(fixtures: Path) -> None:
    for name in (
        "fixtures_na_20261130-120000.json",
        "fixtures_na_20261128-090000.json",
        "fixtures_na_20261129-235959.json",
    ):
        put(fixtures, SOURCE, name)
    assert names(list_samples(fixtures, SOURCE)) == [
        "fixtures_na_20261128-090000.json",
        "fixtures_na_20261129-235959.json",
        "fixtures_na_20261130-120000.json",
    ]


def test_the_same_second_is_ordered_by_the_tie_breaker_number(fixtures: Path) -> None:
    for name in (
        "fixtures_na_20261130-120000-10.json",
        "fixtures_na_20261130-120000-2.json",
        "fixtures_na_20261130-120000.json",
        "fixtures_na_20261130-115959-3.json",
    ):
        put(fixtures, SOURCE, name)
    assert names(list_samples(fixtures, SOURCE)) == [
        "fixtures_na_20261130-115959-3.json",
        "fixtures_na_20261130-120000.json",
        "fixtures_na_20261130-120000-2.json",
        "fixtures_na_20261130-120000-10.json",
    ]


def test_the_order_is_the_time_in_the_name_and_not_the_file_time(fixtures: Path) -> None:
    older = put(fixtures, SOURCE, "fixtures_na_20261101-100000.json")
    newer = put(fixtures, SOURCE, "fixtures_na_20261102-100000.json")
    os.utime(older, (2_000_000_000, 2_000_000_000))  # the OLDER sample has the newest file time
    os.utime(newer, (1_000_000_000, 1_000_000_000))
    latest = latest_sample(fixtures, SOURCE)
    assert latest is not None and latest.name == newer.name


def test_ignored_files_never_show_up(fixtures: Path) -> None:
    keep = "fixtures_na_20261130-120000.json"
    put(fixtures, SOURCE, keep)
    for ignored in (
        "HANDMADE_fixtures_na_20261130-120001.json",
        "HANDMADE_note.txt",
        "_notes.md",
        "_poll_fixtures_20261130-120002.jsonl",
        "_fixtures_na_20261130-120003.json",  # looks like a sample but starts with `_`
        ".gitkeep",
        "fixtures_na_20261130-120004.csv",  # breaks the rule
        "readme.txt",
    ):
        put(fixtures, SOURCE, ignored)
    assert names(list_samples(fixtures, SOURCE)) == [keep]


def test_folders_are_never_entered_so_tool_tests_is_ignored(fixtures: Path) -> None:
    keep = "fixtures_na_20261130-120000.json"
    put(fixtures, SOURCE, keep)
    # the sample tools' own folder next to the source folders
    put(fixtures, Source.RUBISCORE, keep)
    tool_tests = fixtures / "tool_tests"
    tool_tests.mkdir()
    (tool_tests / "fixtures_na_20261130-130000.json").write_bytes(b"{}")
    # a tool_tests folder INSIDE a source folder, and a folder that is named like a sample
    nested = fixtures / SOURCE.value / "tool_tests"
    nested.mkdir()
    (nested / "fixtures_na_20261130-140000.json").write_bytes(b"{}")
    (fixtures / SOURCE.value / "fixtures_na_20261130-150000.json").mkdir()
    assert names(list_samples(fixtures, SOURCE)) == [keep]
    assert names(list_samples(fixtures, Source.RUBISCORE)) == [keep]
    assert list_samples(fixtures, Source.SCORES365) == ()


def test_polling_samples_are_left_out_unless_asked_for(fixtures: Path) -> None:
    normal = "match_detail_live_20261130-120000.json"
    poll_one = "match_detail_poll_20261130-120100.json"
    poll_two = "match_detail_poll_20261130-120200.json"
    for name in (poll_two, normal, poll_one):
        put(fixtures, SOURCE, name)
    assert names(list_samples(fixtures, SOURCE)) == [normal]
    assert names(list_samples(fixtures, SOURCE, state="live")) == [normal]
    assert names(list_samples(fixtures, SOURCE, include_polling=True)) == [
        normal,
        poll_one,
        poll_two,
    ]
    # asking for the state `poll` is asking for polling samples
    assert names(list_samples(fixtures, SOURCE, state="poll")) == [poll_one, poll_two]


def test_what_and_state_narrow_the_list(fixtures: Path) -> None:
    for name in (
        "fixtures_na_20261130-100000.json",
        "live_list_na_20261130-100001.json",
        "match_detail_live_20261130-100002.json",
        "match_detail_finished_20261130-100003.json",
        "lineups_live_20261130-100004.json",
    ):
        put(fixtures, SOURCE, name)
    assert [s.name for s in list_samples(fixtures, SOURCE, what="match_detail")] == [
        "match_detail_live_20261130-100002.json",
        "match_detail_finished_20261130-100003.json",
    ]
    assert [s.what for s in list_samples(fixtures, SOURCE, state="live")] == [
        "match_detail",
        "lineups",
    ]
    assert names(list_samples(fixtures, SOURCE, what="lineups", state="live")) == [
        "lineups_live_20261130-100004.json"
    ]
    assert list_samples(fixtures, SOURCE, what="ratings") == ()


def test_a_value_outside_the_vocabulary_is_an_error_not_an_empty_list(fixtures: Path) -> None:
    put(fixtures, SOURCE, "fixtures_na_20261130-100000.json")
    with pytest.raises(ValueError, match="sample kind"):
        list_samples(fixtures, SOURCE, what="fixture")
    with pytest.raises(ValueError, match="sample state"):
        list_samples(fixtures, SOURCE, state="started")


def test_each_source_has_its_own_folder(fixtures: Path) -> None:
    put(fixtures, Source.FLASHSCORE, "fixtures_na_20261130-100000.json")
    put(fixtures, Source.RUBISCORE, "ratings_live_20261130-100001.json")
    assert names(list_samples(fixtures, Source.FLASHSCORE)) == ["fixtures_na_20261130-100000.json"]
    assert names(list_samples(fixtures, Source.RUBISCORE)) == ["ratings_live_20261130-100001.json"]
    assert {s.source for s in list_samples(fixtures, Source.RUBISCORE)} == {Source.RUBISCORE}


def test_a_missing_or_empty_source_folder_is_an_empty_list(fixtures: Path) -> None:
    assert list_samples(fixtures, SOURCE) == ()  # no folder at all
    (fixtures / SOURCE.value).mkdir()
    put(fixtures, SOURCE, ".gitkeep", b"")
    assert list_samples(fixtures, SOURCE) == ()
    assert latest_sample(fixtures, SOURCE) is None


def test_a_wrong_fixtures_folder_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        list_samples(tmp_path / "nope", SOURCE)
    plain_file = tmp_path / "a_file"
    plain_file.write_bytes(b"")
    with pytest.raises(FileNotFoundError):
        list_samples(plain_file, SOURCE)


def test_a_listed_sample_knows_its_parts(fixtures: Path) -> None:
    path = put(fixtures, SOURCE, "match_detail_poll_20261130-093005-3.html")
    (sample,) = list_samples(fixtures, SOURCE, include_polling=True)
    assert sample.source is SOURCE and sample.path == path
    assert (sample.what, sample.state, sample.sequence) == ("match_detail", "poll", 3)
    assert sample.name == "match_detail_poll_20261130-093005-3.html"
    assert sample.taken_at == datetime(2026, 11, 30, 9, 30, 5, tzinfo=UTC)
    assert sample.content_type == "text/html" and sample.is_polling


@pytest.mark.parametrize(
    ("extension", "content_type"),
    [("json", "application/json"), ("html", "text/html"), ("txt", "text/plain")],
)
def test_the_content_type_follows_the_extension(
    fixtures: Path, extension: str, content_type: str
) -> None:
    put(fixtures, SOURCE, f"fixtures_na_20261130-100000.{extension}")
    (sample,) = list_samples(fixtures, SOURCE)
    assert sample.content_type == content_type


def test_the_latest_sample_is_the_newest_one(fixtures: Path) -> None:
    for name in (
        "fixtures_na_20261130-100000.json",
        "fixtures_na_20261130-100000-2.json",
        "fixtures_na_20261129-100000.json",
    ):
        put(fixtures, SOURCE, name)
    latest = latest_sample(fixtures, SOURCE)
    assert latest is not None and latest.name == "fixtures_na_20261130-100000-2.json"
    assert latest_sample(fixtures, SOURCE, what="ratings") is None


def test_listing_only_looks_at_names_and_never_changes_a_file(fixtures: Path) -> None:
    put(fixtures, SOURCE, "fixtures_na_20261130-100000.json", b"\xef\xbb\xbf{\r\n}\r\n")
    put(fixtures, SOURCE, "_notes.md", b"notes")
    before = _snapshot(fixtures)
    list_samples(fixtures, SOURCE)
    latest_sample(fixtures, SOURCE, state="na")
    list_samples(fixtures, SOURCE, include_polling=True)
    assert _snapshot(fixtures) == before


def _snapshot(folder: Path) -> dict[str, tuple[str, int, int]]:
    result: dict[str, tuple[str, int, int]] = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            stat = path.stat()
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            result[path.relative_to(folder).as_posix()] = (digest, stat.st_size, stat.st_mtime_ns)
    return result
