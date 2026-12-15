"""Flashscore field mapping (A07a part 3): match id, team names and ids, league key. Offline.

Two kinds of input:
- the REAL samples in tests/fixtures/flashscore (read only; every test that needs a sample skips
  with a reason when it is absent). Expected values were read by hand from the feed text with
  plain string methods (not with the reader and not with the code under test), see each comment;
- entries MADE UP in this file (labeled made up, never saved under tests/fixtures). They prove how
  the mapping treats values and say nothing about the real site.
"""

import ast
import copy
import hashlib
import pickle
import re
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.config import (
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    UnknownLeagueError,
)
from fanfeed.sources.flashscore.fields import FieldValueError, MappedFields, map_entry_fields
from fanfeed.sources.flashscore.fixtures_reader import (
    FEED_MARKER,
    RawFixtureEntry,
    read_raw_fixture_entries,
)

PROJECT = Path(__file__).resolve().parents[2]
SAMPLES = PROJECT / "tests" / "fixtures" / "flashscore"
SRC = PROJECT / "src"
FOLDER = SRC / "fanfeed" / "sources" / "flashscore"
LEAGUES = [PREMIER_LEAGUE_KEY, LA_LIGA_KEY]
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
# Entry count of each `fixtures` feed, counted by `str.count("~AA÷")` on the text of the feed
# (found with a plain `find`, not the reader). The tests count again and compare.
ENTRY_COUNT = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}
FETCHED_AT = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)

# (league, position, match id, home name, away name, home team id, away team id, round)
# READ BY HAND from the `fixtures` feed of each page: records split on `~`, each field
# `KEY÷value` between `¬`, keys AA (id), AE (home), AF (away), PX (home id), PY (away id) and
# ER (round). The position counts the records that start with `AA÷`, from 0. Boundary entries are
# the first and the last; `54` is a middle entry. The round is only checked as the raw text read,
# it is not mapped (the A06b record has no field for it).
HAND_READ = [
    (PREMIER_LEAGUE_KEY, 0, "U5EV20Ls", "Everton", "Liverpool", "KluSTr9s", "lId4TMwf", "Round 12"),
    (
        PREMIER_LEAGUE_KEY,
        1,
        "6TzEpJ5D",
        "Brighton",
        "Newcastle",
        "2XrRecc3",
        "p6ahwuwJ",
        "Round 12",
    ),
    (
        PREMIER_LEAGUE_KEY,
        2,
        "YZSa8McK",
        "Crystal Palace",
        "Hull",
        "AovF1Mia",
        "S66R0t75",
        "Round 12",
    ),
    (
        PREMIER_LEAGUE_KEY,
        54,
        "hdJHLojR",
        "Manchester Utd",
        "Nottingham",
        "ppjDR086",
        "UsushcZr",
        "Round 17",
    ),
    (
        PREMIER_LEAGUE_KEY,
        109,
        "Y7dcVAyq",
        "Chelsea",
        "Nottingham",
        "4fGZN2oK",
        "UsushcZr",
        "Round 23",
    ),
    (
        LA_LIGA_KEY,
        0,
        "SYXHE5ln",
        "Real Sociedad",
        "Real Madrid",
        "jNvak2f3",
        "W8mj7MDD",
        "Round 23",
    ),
    (LA_LIGA_KEY, 1, "4v9a9AC6", "Barcelona", "Atl. Madrid", "SKbpVP5K", "jaarqpLQ", "Round 23"),
    (LA_LIGA_KEY, 2, "UXKJEyE5", "Alaves", "Espanyol", "hxt57t2q", "QFfPdh1J", "Round 15"),
    (LA_LIGA_KEY, 54, "bNXeFNM6", "Betis", "Dep. A Coruna", "vJbTeCGP", "Q51ZzMS6", "Round 20"),
    (LA_LIGA_KEY, 119, "GWTmfgPh", "Real Sociedad", "Elche", "jNvak2f3", "4jl02tPF", "Round 26"),
]
HAND_READ_IDS = [pytest.param(*row, id=f"{row[0]}-{row[1]}") for row in HAND_READ]

# UNUSUAL values, found by a throwaway script over every entry of both feeds: names with a
# non-ASCII character, an HTML entity (`&`, `;`), surrounding or double spaces, or an empty name;
# ids that are not letters and digits or not 8 characters; rounds that are not `Round <number>`.
# Result: NONE in either sample. What does stand out is listed here and tested by position:
# - the longest names (by characters) and names with a dot (`Atl. Madrid`, `Dep. A Coruna`),
# - the first and the last entry (boundary positions),
# - La Liga entries 0 and 1 are `Round 23` while entry 2 is `Round 15` (round is not mapped).
# EPL has no name with a dot. La Liga has 23 entries with a dot in a name (positions below).
LONGEST_NAME_ENTRY = {
    PREMIER_LEAGUE_KEY: (5, "Arsenal", "Manchester City"),
    LA_LIGA_KEY: (3, "Racing Santander", "Dep. A Coruna"),
}
DOT_POSITIONS = {
    PREMIER_LEAGUE_KEY: [],
    LA_LIGA_KEY: [
        1,
        3,
        10,
        17,
        18,
        27,
        30,
        33,
        38,
        44,
        45,
        52,
        54,
        64,
        72,
        78,
        85,
        91,
        93,
        102,
        104,
        114,
        115,
    ],
}


def _skip_without_sample(league_key: str) -> None:
    if not (SAMPLES / PAGES[league_key]).is_file():
        pytest.skip(f"real sample {PAGES[league_key]} is absent from tests/fixtures/flashscore")


def _response(body: bytes) -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/fixtures/",
        status=200,
        headers={"content-type": "text/html"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=1,
    )


def _real_entries(league_key: str) -> tuple[RawFixtureEntry, ...]:
    _skip_without_sample(league_key)
    body = (SAMPLES / PAGES[league_key]).read_bytes()
    return read_raw_fixture_entries(_response(body)).entries


def _independent_count(league_key: str) -> int:
    """Count the entries without the reader: text of the `fixtures` feed, `~AA÷` occurrences."""
    _skip_without_sample(league_key)
    text = (SAMPLES / PAGES[league_key]).read_bytes().decode("utf-8")
    start = text.index(FEED_MARKER.decode("utf-8"))
    begin = text.index("`", start) + 1
    feed = text[begin : text.index("`", begin)]
    return feed.count("~AA÷")


def _made_up(**changes: Any) -> RawFixtureEntry:
    """A made up entry. Values are invented; `changes` replaces some (any type, on purpose)."""
    values: dict[str, Any] = {
        "position": 7,
        "aa": "MADEUP01",
        "ad": None,
        "ade": None,
        "ab": None,
        "ac": None,
        "cr": None,
        "er": "Round 99",
        "ae": "Made Up Home",
        "fh": None,
        "cx": None,
        "px": "HOMEID01",
        "wm": None,
        "wu": None,
        "ja": None,
        "af": "Made Up Away",
        "fk": None,
        "py": "AWAYID01",
        "wn": None,
        "wv": None,
        "jb": None,
    }
    values.update(changes)
    return RawFixtureEntry(**values)


# ---------------------------------------------------------------- real samples, by hand


@pytest.mark.parametrize(
    ("league_key", "position", "match_id", "home", "away", "home_id", "away_id", "raw_round"),
    HAND_READ_IDS,
)
def test_real_entry_maps_to_the_values_read_by_hand(
    league_key: str,
    position: int,
    match_id: str,
    home: str,
    away: str,
    home_id: str,
    away_id: str,
    raw_round: str,
) -> None:
    entries = _real_entries(league_key)
    entry = entries[position]
    assert entry.position == position
    assert entry.er == raw_round  # the round is read, not mapped
    assert map_entry_fields(entry, league_key) == MappedFields(
        match_id=match_id,
        home_team_name=home,
        away_team_name=away,
        home_source_team_id=home_id,
        away_source_team_id=away_id,
        league_key=league_key,
    )


def test_there_are_at_least_three_hand_read_entries_per_league() -> None:
    for league_key in LEAGUES:
        assert len([row for row in HAND_READ if row[0] == league_key]) >= 3


# ---------------------------------------------------------------- real samples, invariants


@pytest.mark.parametrize("league_key", LEAGUES)
def test_every_entry_maps_and_the_count_is_the_independent_count(league_key: str) -> None:
    entries = _real_entries(league_key)
    mapped = [map_entry_fields(entry, league_key) for entry in entries]
    assert len(mapped) == _independent_count(league_key) == ENTRY_COUNT[league_key]


@pytest.mark.parametrize("league_key", LEAGUES)
def test_every_match_id_is_non_empty_text_and_unique(league_key: str) -> None:
    mapped = [map_entry_fields(entry, league_key) for entry in _real_entries(league_key)]
    ids = [item.match_id for item in mapped]
    assert all(isinstance(value, str) and value.strip() for value in ids)
    # Observed: no duplicate id in either sample (duplicate handling would be A07b).
    assert len(set(ids)) == len(ids)
    # Observed: 8 letters and digits each.
    assert all(re.fullmatch(r"[A-Za-z0-9]{8}", value) for value in ids)


@pytest.mark.parametrize("league_key", LEAGUES)
def test_every_name_and_team_id_is_non_empty_text(league_key: str) -> None:
    for entry in _real_entries(league_key):
        item = map_entry_fields(entry, league_key)
        for value in (
            item.home_team_name,
            item.away_team_name,
            item.home_source_team_id,
            item.away_source_team_id,
        ):
            assert isinstance(value, str)
            assert value.strip()


@pytest.mark.parametrize("league_key", LEAGUES)
def test_the_league_key_is_the_expected_one_for_the_sample(league_key: str) -> None:
    mapped = [map_entry_fields(entry, league_key) for entry in _real_entries(league_key)]
    assert {item.league_key for item in mapped} == {league_key}


@pytest.mark.parametrize("league_key", LEAGUES)
def test_names_and_ids_are_kept_exactly_as_the_entry_has_them(league_key: str) -> None:
    for entry in _real_entries(league_key):
        item = map_entry_fields(entry, league_key)
        assert item.match_id == entry.aa
        assert item.home_team_name == entry.ae
        assert item.away_team_name == entry.af
        assert item.home_source_team_id == entry.px
        assert item.away_source_team_id == entry.py


@pytest.mark.parametrize("league_key", LEAGUES)
def test_the_other_name_fields_agree_with_the_ones_that_are_mapped(league_key: str) -> None:
    # Why `ae` and `af` are used: `fh` and `cx` equal `ae`, `fk` equals `af`, in every entry.
    for entry in _real_entries(league_key):
        assert entry.ae == entry.fh == entry.cx
        assert entry.af == entry.fk


@pytest.mark.parametrize("league_key", LEAGUES)
def test_no_sample_name_or_id_has_an_entity_extra_space_or_odd_character(league_key: str) -> None:
    for entry in _real_entries(league_key):
        item = map_entry_fields(entry, league_key)
        for name in (item.home_team_name, item.away_team_name):
            assert name.isascii()
            assert name == name.strip()
            assert "  " not in name
            assert "&" not in name
            assert ";" not in name
            assert name.isprintable()
        for value in (item.match_id, item.home_source_team_id, item.away_source_team_id):
            assert re.fullmatch(r"[A-Za-z0-9]{8}", value)


@pytest.mark.parametrize("league_key", LEAGUES)
def test_home_and_away_are_different_teams_and_ids(league_key: str) -> None:
    for entry in _real_entries(league_key):
        item = map_entry_fields(entry, league_key)
        assert item.home_team_name != item.away_team_name
        assert item.home_source_team_id != item.away_source_team_id


@pytest.mark.parametrize("league_key", LEAGUES)
def test_each_team_id_goes_with_exactly_one_name_and_each_league_has_20_teams(
    league_key: str,
) -> None:
    names_of: dict[str, set[str]] = {}
    for entry in _real_entries(league_key):
        item = map_entry_fields(entry, league_key)
        names_of.setdefault(item.home_source_team_id, set()).add(item.home_team_name)
        names_of.setdefault(item.away_source_team_id, set()).add(item.away_team_name)
    assert all(len(names) == 1 for names in names_of.values())
    assert len(names_of) == 20  # observed in A07 step 1: 20 distinct team ids per league


@pytest.mark.parametrize("league_key", LEAGUES)
def test_the_longest_names_are_kept_whole(league_key: str) -> None:
    position, home, away = LONGEST_NAME_ENTRY[league_key]
    item = map_entry_fields(_real_entries(league_key)[position], league_key)
    assert (item.home_team_name, item.away_team_name) == (home, away)
    longest = max(len(name) for e in _real_entries(league_key) for name in (e.ae, e.af) if name)
    assert longest == max(len(home), len(away))


@pytest.mark.parametrize("league_key", LEAGUES)
def test_the_entries_with_a_dot_in_a_name_are_exactly_the_listed_positions(
    league_key: str,
) -> None:
    found = [
        entry.position
        for entry in _real_entries(league_key)
        if "." in (map_entry_fields(entry, league_key).home_team_name)
        or "." in (map_entry_fields(entry, league_key).away_team_name)
    ]
    assert found == DOT_POSITIONS[league_key]


@pytest.mark.parametrize("league_key", LEAGUES)
def test_the_first_and_the_last_entry_are_mapped(league_key: str) -> None:
    entries = _real_entries(league_key)
    last = ENTRY_COUNT[league_key] - 1
    assert entries[0].position == 0
    assert entries[-1].position == last
    assert map_entry_fields(entries[0], league_key).match_id == entries[0].aa
    assert map_entry_fields(entries[-1], league_key).match_id == entries[-1].aa


def test_the_two_samples_share_no_match_id() -> None:
    first = {map_entry_fields(e, PREMIER_LEAGUE_KEY).match_id for e in _real_entries(LEAGUES[0])}
    second = {map_entry_fields(e, LA_LIGA_KEY).match_id for e in _real_entries(LEAGUES[1])}
    assert first.isdisjoint(second)


# ---------------------------------------------------------------- made up entries


def test_made_up_entry_maps_all_fields() -> None:
    assert map_entry_fields(_made_up(), PREMIER_LEAGUE_KEY) == MappedFields(
        match_id="MADEUP01",
        home_team_name="Made Up Home",
        away_team_name="Made Up Away",
        home_source_team_id="HOMEID01",
        away_source_team_id="AWAYID01",
        league_key="premier-league",
    )


def test_the_league_key_comes_from_the_configuration_not_from_the_entry() -> None:
    entry = _made_up(ae="la-liga", af="premier-league", er="la-liga")
    assert map_entry_fields(entry, LA_LIGA_KEY).league_key == "la-liga"
    assert map_entry_fields(entry, PREMIER_LEAGUE_KEY).league_key == "premier-league"


def test_an_unknown_league_key_is_refused() -> None:
    with pytest.raises(UnknownLeagueError, match="bundesliga"):
        map_entry_fields(_made_up(), "bundesliga")


@pytest.mark.parametrize(
    "name",
    [
        "  Padded Name  ",
        "Double  Space",
        "Tab\tName",
        "Man City &amp; Friends",
        "Atlético de Ñoño",
        "ÅÄÖ-日本-😀",
        "UPPER lower MiXeD",
        "Name; with ¬ odd ÷ marks",
        "x" * 500,
        "0",
        "123",
    ],
)
def test_made_up_names_are_kept_exactly(name: str) -> None:
    item = map_entry_fields(_made_up(ae=name, af=name + "!"), LA_LIGA_KEY)
    assert item.home_team_name == name
    assert item.away_team_name == name + "!"


def test_a_made_up_match_id_is_kept_exactly_including_spaces_and_leading_zeros() -> None:
    assert map_entry_fields(_made_up(aa="007"), LA_LIGA_KEY).match_id == "007"
    assert map_entry_fields(_made_up(aa=" ab "), LA_LIGA_KEY).match_id == " ab "


def test_a_match_id_given_as_a_number_is_refused_because_the_samples_show_text_only() -> None:
    # No sample shows a number: every real match id is 8 letters and digits (and none is all
    # digits), so there is no number form to convert. A number is refused, not turned into text.
    with pytest.raises(FieldValueError) as caught:
        map_entry_fields(_made_up(aa=12345678), LA_LIGA_KEY)
    assert caught.value.field == "match_id"
    assert caught.value.reason == "wrong_type"
    assert "int" in str(caught.value)


FIELD_ATTRIBUTES = [
    ("match_id", "aa"),
    ("home_team_name", "ae"),
    ("away_team_name", "af"),
    ("home_source_team_id", "px"),
    ("away_source_team_id", "py"),
]


@pytest.mark.parametrize(("field", "attribute"), FIELD_ATTRIBUTES)
@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        (None, "missing"),
        ("", "empty"),
        ("   ", "empty"),
        ("\t\n", "empty"),
        (5, "wrong_type"),
        (1.5, "wrong_type"),
        (True, "wrong_type"),
        (b"bytes", "wrong_type"),
        (["Everton"], "wrong_type"),
    ],
)
def test_a_missing_empty_or_wrongly_typed_field_raises_a_typed_error_naming_the_field(
    field: str, attribute: str, bad: object, reason: str
) -> None:
    entry = _made_up(**{attribute: bad}, position=42)
    with pytest.raises(FieldValueError) as caught:
        map_entry_fields(entry, PREMIER_LEAGUE_KEY)
    error = caught.value
    assert error.field == field
    assert error.position == 42
    assert error.reason == reason
    assert error.source is Source.FLASHSCORE
    message = str(error)
    assert field in message
    assert "entry 42" in message
    assert attribute.upper() in message
    if reason == "missing":
        assert "missing" in message
    elif reason == "empty":
        assert "empty" in message
    else:
        assert "must be text" in message
        assert type(bad).__name__ in message


def test_the_error_is_a_source_format_error_and_a_value_error() -> None:
    with pytest.raises(FieldValueError) as caught:
        map_entry_fields(_made_up(ae=None), LA_LIGA_KEY)
    assert isinstance(caught.value, SourceFormatError)
    assert isinstance(caught.value, ValueError)


def test_the_first_problem_found_is_reported_in_the_documented_order() -> None:
    entry = _made_up(aa=None, ae="", af=None, px=None, py=None)
    with pytest.raises(FieldValueError) as caught:
        map_entry_fields(entry, LA_LIGA_KEY)
    assert caught.value.field == "match_id"
    entry = _made_up(px="", py=None)
    with pytest.raises(FieldValueError) as caught:
        map_entry_fields(entry, LA_LIGA_KEY)
    assert caught.value.field == "home_source_team_id"


def test_a_long_bad_value_is_cut_in_the_message() -> None:
    with pytest.raises(FieldValueError) as caught:
        map_entry_fields(_made_up(ae=" " * 500), LA_LIGA_KEY)
    assert len(str(caught.value)) < 200
    assert "..." in str(caught.value)


def test_the_error_can_be_copied_and_pickled() -> None:
    with pytest.raises(FieldValueError) as caught:
        map_entry_fields(_made_up(af=None, position=3), LA_LIGA_KEY)
    for clone in (copy.copy(caught.value), pickle.loads(pickle.dumps(caught.value))):
        assert isinstance(clone, FieldValueError)
        assert (clone.field, clone.position, clone.reason) == ("away_team_name", 3, "missing")
        assert str(clone) == str(caught.value)


def test_the_round_is_not_checked_or_mapped() -> None:
    # The A06b `FixtureRecord` has no round field, so a missing or odd round is not this
    # function's business (and is not an error here).
    assert map_entry_fields(_made_up(er=None), LA_LIGA_KEY).match_id == "MADEUP01"
    assert map_entry_fields(_made_up(er="whatever"), LA_LIGA_KEY).match_id == "MADEUP01"
    assert "round" not in MappedFields.__dataclass_fields__


def test_the_result_is_frozen_and_has_exactly_these_fields() -> None:
    item = map_entry_fields(_made_up(), LA_LIGA_KEY)
    with pytest.raises(FrozenInstanceError):
        item.match_id = "other"  # type: ignore[misc]
    assert list(MappedFields.__dataclass_fields__) == [
        "match_id",
        "home_team_name",
        "away_team_name",
        "home_source_team_id",
        "away_source_team_id",
        "league_key",
    ]


def test_the_entry_is_not_changed_by_the_mapping() -> None:
    entry = _made_up(ae="  Keep  ")
    before = repr(entry)
    map_entry_fields(entry, LA_LIGA_KEY)
    assert repr(entry) == before


# ---------------------------------------------------------------- closing checks


def _module_files() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


def _syntax(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _relative(path: Path) -> str:
    return path.relative_to(SRC).as_posix()


def _fanfeed_imports(path: Path) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(_syntax(path)):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module)
            modules.update(f"{node.module}.{alias.name}" for alias in node.names)
    return {name for name in modules if name == "fanfeed" or name.startswith("fanfeed.")}


def _module_path(name: str) -> Path | None:
    base = SRC.joinpath(*name.split("."))
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


def _reachable(start: Path) -> set[str]:
    """Every fanfeed module the file imports, directly or through other fanfeed modules."""
    seen: set[str] = set()
    todo = [start]
    while todo:
        for name in _fanfeed_imports(todo.pop()):
            path = _module_path(name)
            if path is not None and name not in seen:
                seen.add(name)
                todo.append(path)
    return seen


def test_the_field_mapping_does_not_import_or_reach_the_status_or_kickoff_modules() -> None:
    reached = _reachable(FOLDER / "fields.py")
    assert "fanfeed.sources.flashscore.fixtures_reader" in reached
    assert "fanfeed.sources.flashscore.config" in reached
    assert "fanfeed.sources.flashscore.status_mapping" not in reached
    assert "fanfeed.sources.flashscore.kickoff" not in reached
    assert "fanfeed.sources.flashscore" not in reached  # the package itself is not imported


def test_the_status_and_kickoff_modules_do_not_reach_the_field_mapping() -> None:
    for name in ("status_mapping.py", "kickoff.py"):
        assert "fanfeed.sources.flashscore.fields" not in _reachable(FOLDER / name)


def test_nothing_else_in_src_reads_these_raw_fields_or_keys() -> None:
    attributes = {"aa", "ae", "af", "px", "py"}
    keys = {"AA", "AE", "AF", "PX", "PY"}
    by_attribute: set[tuple[str, str]] = set()
    by_key: set[str] = set()
    for path in _module_files():
        for node in ast.walk(_syntax(path)):
            if isinstance(node, ast.Attribute) and node.attr in attributes:
                by_attribute.add((_relative(path), node.attr))
            if isinstance(node, ast.Constant) and node.value in keys:
                by_key.add(_relative(path))
    # The reader holds the keys (`values["AA"]`); only the mapping reads the fields. The raw
    # attribute names are written in `fields.py` as strings for `getattr`, not as attributes.
    # A10 step 3 added the day feed reader, a second reader of its OWN feed (a different record
    # layout), which holds the same key names; it is the only other module allowed to.
    assert by_key == {
        "fanfeed/sources/flashscore/day_feed_reader.py",
        "fanfeed/sources/flashscore/fixtures_reader.py",
    }
    # A10a step 2: the day feed live state parser reads the match id of the day feed reader's
    # entry (`entry.aa`). Only that one file and that one attribute are allowed.
    # A10b step 1 (owner accepted): exactly two pairs are added. `live_state_checks.py` may read the
    # attributes `ae` and `af` (the home and away team names of a raw day feed entry), and only
    # for the "home equal to away" warning. Nothing else is allowed: not `px`, `py`, any other
    # module, and the raw KEYS `AE`/`AF` stay reserved to the two readers (the key guard above).
    assert by_attribute == {
        ("fanfeed/sources/flashscore/live_state_parser.py", "aa"),
        ("fanfeed/sources/flashscore/live_state_checks.py", "ae"),
        ("fanfeed/sources/flashscore/live_state_checks.py", "af"),
    }


def test_the_mapping_function_is_defined_in_one_place_only() -> None:
    defined: set[str] = set()
    for path in _module_files():
        for node in ast.walk(_syntax(path)):
            if isinstance(node, ast.FunctionDef) and node.name == "map_entry_fields":
                defined.add(_relative(path))
    assert defined == {"fanfeed/sources/flashscore/fields.py"}


def test_the_mapping_makes_no_network_call_and_adds_no_dependency() -> None:
    imports = {
        alias.name.split(".")[0]
        for node in ast.walk(_syntax(FOLDER / "fields.py"))
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module.split(".")[0]
        for node in ast.walk(_syntax(FOLDER / "fields.py"))
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert imports <= {"dataclasses", "typing", "fanfeed"}


# ---------------------------------------------------------------- samples unchanged


def _hashes() -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.iterdir())
        if path.is_file()
    }


def test_the_real_samples_are_unchanged_by_the_mapping() -> None:
    if not SAMPLES.is_dir() or not list(SAMPLES.glob("fixtures_*")):
        pytest.skip("tests/fixtures/flashscore holds no real samples")
    before = _hashes()
    for league_key in LEAGUES:
        for entry in _real_entries(league_key):
            map_entry_fields(entry, league_key)
    assert _hashes() == before
