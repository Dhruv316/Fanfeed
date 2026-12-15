"""Flashscore kickoff conversion, build 3: invariants over EVERY chosen real sample. Offline.

The inputs are the REAL samples in tests/fixtures/flashscore (read only; every test that needs a
sample skips with a reason when it is absent). The chosen samples are the two `fixtures_*.html`
pages (one per league); the `.json` files hold no match (docs/BUILD_LOG.md, A07). Values written
into this file were worked out separately from the code under test (`date -u -d @<value>`,
`grep`/`str.count` on the feed text and a small throwaway script), and each says how.

The only made-up thing here is the test code itself: no value is invented.
"""

import ast
import calendar
import hashlib
import json
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY
from fanfeed.sources.flashscore.fixtures_reader import (
    FEED_MARKER,
    RawFixtureEntry,
    read_raw_fixture_entries,
)
from fanfeed.sources.flashscore.kickoff import kickoff_to_utc

PROJECT = Path(__file__).resolve().parents[2]
SAMPLES = PROJECT / "tests" / "fixtures" / "flashscore"
SRC = PROJECT / "src"
LEAGUES = [PREMIER_LEAGUE_KEY, LA_LIGA_KEY]
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
JSON_FILES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091452.json",
    LA_LIGA_KEY: "fixtures_na_20261130-202221.json",
}
# Capture time (UTC) of each page, read from tests/fixtures/flashscore/_notes.md ("Captured").
CAPTURED = {
    PREMIER_LEAGUE_KEY: datetime(2026, 11, 29, 9, 14, 51, tzinfo=UTC),
    LA_LIGA_KEY: datetime(2026, 11, 30, 20, 22, 19, tzinfo=UTC),
}

# Entry count of each `fixtures` feed. How it was counted: `str.count("~AA÷")` and
# `str.count("¬AD÷")` on the text of the feed, and 110 and 120 records with an `AA` key, done by
# hand in A07 step 1 (docs/BUILD_LOG.md, "Number of fixtures in each chosen sample"). The tests
# below count again, separately from the reader, and compare with these numbers.
ENTRY_COUNT = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}

# Date range. The notes (`_notes.md`) and the A07 section of BUILD_LOG state NO date range (only
# rounds: EPL 12 to 23, La Liga 15 to 26). The outer window is read from the JSON data files of
# the same leagues (`data.getTournamentSeasons.requested.tournamentStages.requested.
# tournamentStage.stageStartEstimated` and `stageEndEstimated`, UTC epoch seconds), and
# `test_the_stage_window_is_what_the_json_samples_say` re-reads them. The window is the whole
# season stage, so the fixtures must lie inside it.
STAGE_WINDOW = {
    PREMIER_LEAGUE_KEY: (1787338800, 1811689200),  # 2026-08-21 19:00 to 2027-05-30 15:00 UTC
    LA_LIGA_KEY: (1786815000, 1811689200),  # 2026-08-15 17:30 to 2027-05-30 15:00 UTC
}
# WORKED OUT (not stated anywhere): the smallest and the largest raw `AD` of each feed, found
# with a throwaway script and turned into dates with `date -u -d @<value>`. The smallest is
# entry 0 and the largest is the last entry (La Liga: entries 110 to 119 share it); both are the
# values BUILD_LOG records for those entries in A07 step 4 and A07a part 2.1.
WORKED_OUT_RANGE = {
    PREMIER_LEAGUE_KEY: (
        ("1795953600", datetime(2026, 11, 29, 12, 0, tzinfo=UTC)),
        ("1801330200", datetime(2027, 1, 30, 17, 30, tzinfo=UTC)),
    ),
    LA_LIGA_KEY: (
        ("1796234400", datetime(2026, 12, 2, 18, 0, tzinfo=UTC)),
        ("1803830400", datetime(2027, 2, 28, 16, 0, tzinfo=UTC)),
    ),
}
# WORKED OUT: the number of different raw values in each feed (`len(set(...))` in a throwaway
# script). 110 EPL entries share 62 kickoff times, 120 La Liga entries share 41.
DISTINCT_RAW = {PREMIER_LEAGUE_KEY: 62, LA_LIGA_KEY: 41}

# UNUSUAL VALUES found (a throwaway script listed every entry whose kickoff is not on :00 or
# :30, whose hour is before 04 or from 22 UTC, which is at midnight, or which is on a European
# clock-change day). Result: entries with minute :05 or :15 exist; there is no other unusual
# value. All hours are 12 to 20 UTC, none is at midnight, none is on a clock-change day.
# (league, position, raw AD, expected UTC from `date -u -d @<raw>`)
ODD_MINUTE_ENTRIES = [
    (PREMIER_LEAGUE_KEY, 1, "1795961100", datetime(2026, 11, 29, 14, 5, tzinfo=UTC)),
    (PREMIER_LEAGUE_KEY, 2, "1795961100", datetime(2026, 11, 29, 14, 5, tzinfo=UTC)),
    (PREMIER_LEAGUE_KEY, 3, "1795961100", datetime(2026, 11, 29, 14, 5, tzinfo=UTC)),
    (PREMIER_LEAGUE_KEY, 4, "1795961100", datetime(2026, 11, 29, 14, 5, tzinfo=UTC)),
    (PREMIER_LEAGUE_KEY, 11, "1796242500", datetime(2026, 12, 2, 20, 15, tzinfo=UTC)),
    (PREMIER_LEAGUE_KEY, 12, "1796242500", datetime(2026, 12, 2, 20, 15, tzinfo=UTC)),
    (PREMIER_LEAGUE_KEY, 13, "1796242500", datetime(2026, 12, 2, 20, 15, tzinfo=UTC)),
    (PREMIER_LEAGUE_KEY, 14, "1796242500", datetime(2026, 12, 2, 20, 15, tzinfo=UTC)),
    (PREMIER_LEAGUE_KEY, 58, "1798575300", datetime(2026, 12, 29, 20, 15, tzinfo=UTC)),
    (PREMIER_LEAGUE_KEY, 64, "1798661700", datetime(2026, 12, 30, 20, 15, tzinfo=UTC)),
    (PREMIER_LEAGUE_KEY, 65, "1798661700", datetime(2026, 12, 30, 20, 15, tzinfo=UTC)),
    (PREMIER_LEAGUE_KEY, 80, "1799180100", datetime(2027, 1, 5, 20, 15, tzinfo=UTC)),
    (PREMIER_LEAGUE_KEY, 84, "1799266500", datetime(2027, 1, 6, 20, 15, tzinfo=UTC)),
    (LA_LIGA_KEY, 4, "1796483700", datetime(2026, 12, 5, 15, 15, tzinfo=UTC)),
    (LA_LIGA_KEY, 8, "1796570100", datetime(2026, 12, 6, 15, 15, tzinfo=UTC)),
    (LA_LIGA_KEY, 14, "1797088500", datetime(2026, 12, 12, 15, 15, tzinfo=UTC)),
    (LA_LIGA_KEY, 18, "1797174900", datetime(2026, 12, 13, 15, 15, tzinfo=UTC)),
    (LA_LIGA_KEY, 23, "1797693300", datetime(2026, 12, 19, 15, 15, tzinfo=UTC)),
    (LA_LIGA_KEY, 27, "1797779700", datetime(2026, 12, 20, 15, 15, tzinfo=UTC)),
]
ODD_MINUTE_POSITIONS = {
    league: [position for key, position, _, _ in ODD_MINUTE_ENTRIES if key == league]
    for league in LEAGUES
}
# WORKED OUT: the positions that hold the largest raw value of each feed.
LATEST_POSITIONS = {PREMIER_LEAGUE_KEY: [109], LA_LIGA_KEY: list(range(110, 120))}
# The hour range (UTC) of all kickoffs of each feed, worked out the same way (lowest, highest).
HOUR_RANGE = {PREMIER_LEAGUE_KEY: (12, 20), LA_LIGA_KEY: (13, 20)}
CLOCK_CHANGE_DAYS = [
    date(2026, 3, 29),
    date(2026, 10, 25),
    date(2027, 3, 28),
    date(2027, 10, 31),
]  # last Sundays of March and October (checked in test_flashscore_kickoff_hardening.py)

SAMPLE_TUDATE = {PREMIER_LEAGUE_KEY: 1795910400, LA_LIGA_KEY: 1795996800}  # midnight UTC of capture
LEAGUE_PARAMS = [pytest.param(key, id=key) for key in LEAGUES]
ODD_PARAMS = [pytest.param(*case, id=f"{case[0]}-{case[1]}") for case in ODD_MINUTE_ENTRIES]


def _page(league_key: str) -> Path:
    path = SAMPLES / PAGES[league_key]
    if not path.is_file():
        pytest.skip(f"real sample {PAGES[league_key]} is absent from tests/fixtures/flashscore")
    return path


def _entries(league_key: str) -> tuple[RawFixtureEntry, ...]:
    raw = RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/fixtures/",
        status=200,
        headers={},
        body=_page(league_key).read_bytes(),
        fetched_at=CAPTURED[league_key],
        elapsed_ms=0,
    )
    return read_raw_fixture_entries(raw).entries


def _raw_values(league_key: str) -> list[str]:
    """The raw `AD` of each entry in source order. Fails if one is missing (a missing `AD`)."""
    values = [entry.ad for entry in _entries(league_key)]
    assert None not in values
    return [value for value in values if value is not None]


def _independent_feed_text(league_key: str) -> str:
    """The text of the `fixtures` feed, found without the reader (plain `find`)."""
    text = _page(league_key).read_text(encoding="utf-8")
    start = text.index(FEED_MARKER.decode("ascii"))
    first = text.index("`", start) + 1
    return text[first : text.index("`", first)]


def _converted(league_key: str) -> list[datetime]:
    return [kickoff_to_utc(value) for value in _raw_values(league_key)]


def _hashes() -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.iterdir())
        if path.is_file()
    }


# 1. Every raw value converts, and the numbers agree with independent counts.


@pytest.mark.parametrize("league_key", LEAGUE_PARAMS)
def test_every_entry_converts_and_the_count_is_the_independent_count(league_key: str) -> None:
    raw_values = _raw_values(league_key)
    converted = _converted(league_key)  # raises on the first value that does not convert
    feed = _independent_feed_text(league_key)
    # Counted without the reader: records that start a match, and `AD` fields, in the feed text.
    assert feed.count("~AA÷") + feed.startswith("AA÷") == ENTRY_COUNT[league_key]
    assert len(re.findall("¬AD÷", feed)) == ENTRY_COUNT[league_key]
    assert re.findall(r"¬AD÷([^¬~]*)", feed) == raw_values
    assert len(raw_values) == len(converted) == ENTRY_COUNT[league_key]


@pytest.mark.parametrize("league_key", LEAGUE_PARAMS)
def test_every_converted_value_is_aware_with_zero_utc_offset(league_key: str) -> None:
    for position, moment in enumerate(_converted(league_key)):
        assert moment.tzinfo is not None, position
        assert moment.utcoffset() == timedelta(0), position
        assert moment.tzinfo is UTC, position


# 2. The date range.


@pytest.mark.parametrize("league_key", LEAGUE_PARAMS)
def test_the_stage_window_is_what_the_json_samples_say(league_key: str) -> None:
    path = SAMPLES / JSON_FILES[league_key]
    if not path.is_file():
        pytest.skip(
            f"real sample {JSON_FILES[league_key]} is absent from tests/fixtures/flashscore"
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    requested = data["data"]["getTournamentSeasons"]["requested"]
    stage = requested["tournamentStages"]["requested"]["tournamentStage"]
    window = (stage["stageStartEstimated"], stage["stageEndEstimated"])
    assert window == STAGE_WINDOW[league_key]


@pytest.mark.parametrize("league_key", LEAGUE_PARAMS)
def test_converted_dates_are_inside_the_stated_ranges(league_key: str) -> None:
    start, end = (datetime.fromtimestamp(value, UTC) for value in STAGE_WINDOW[league_key])
    for position, moment in enumerate(_converted(league_key)):
        assert start <= moment < end, position
        # Stated in BUILD_LOG (A07a part 2.1): every `fixtures` entry is after the capture time.
        assert moment > CAPTURED[league_key], position


@pytest.mark.parametrize("league_key", LEAGUE_PARAMS)
def test_converted_dates_cover_the_worked_out_range(league_key: str) -> None:
    converted = _converted(league_key)
    (first_raw, first_utc), (last_raw, last_utc) = WORKED_OUT_RANGE[league_key]
    assert min(converted) == first_utc == kickoff_to_utc(first_raw)
    assert max(converted) == last_utc == kickoff_to_utc(last_raw)
    assert converted.index(min(converted)) == 0
    assert converted[-1] == max(converted)
    tudate = datetime.fromtimestamp(SAMPLE_TUDATE[league_key], UTC)
    # The page's own midnight (documented evidence, A07a part 2.1) is before every kickoff.
    assert tudate < min(converted)


# 3. The converted values read back to the original raw values.


@pytest.mark.parametrize("league_key", LEAGUE_PARAMS)
def test_every_converted_value_reads_back_to_its_raw_value(league_key: str) -> None:
    for position, raw_value in enumerate(_raw_values(league_key)):
        moment = kickoff_to_utc(raw_value)
        # `calendar.timegm` (as in A07a part 2.2) does not use the code under test.
        seconds = calendar.timegm(moment.utctimetuple())
        assert f"{seconds:010d}" == raw_value, position
        assert int(moment.timestamp()) == int(raw_value), position
        assert moment.microsecond == 0, position


# 4. Same raw value, same UTC value; different raw value, different UTC value.


@pytest.mark.parametrize("league_key", LEAGUE_PARAMS)
def test_same_raw_time_gives_same_utc_and_different_raw_time_gives_different_utc(
    league_key: str,
) -> None:
    raw_values = _raw_values(league_key)
    converted = _converted(league_key)
    by_raw: dict[str, set[datetime]] = {}
    for raw_value, moment in zip(raw_values, converted, strict=True):
        by_raw.setdefault(raw_value, set()).add(moment)
    assert all(len(moments) == 1 for moments in by_raw.values())
    assert len(by_raw) == DISTINCT_RAW[league_key]
    assert len({moment for moments in by_raw.values() for moment in moments}) == len(by_raw)
    assert len(set(converted)) == len(set(raw_values)) == DISTINCT_RAW[league_key]


@pytest.mark.parametrize("league_key", LEAGUE_PARAMS)
def test_the_order_of_raw_values_is_the_order_of_converted_values(league_key: str) -> None:
    # Pairs of different raw values keep their order (nothing shifted, nothing collapsed).
    distinct = sorted(set(_raw_values(league_key)), key=int)
    moments = [kickoff_to_utc(value) for value in distinct]
    assert moments == sorted(moments)
    assert all(later > earlier for earlier, later in zip(moments, moments[1:], strict=False))


# 5. Unusual values, tested by position.


@pytest.mark.parametrize("league_key", LEAGUE_PARAMS)
def test_the_entries_with_an_odd_minute_are_exactly_the_listed_positions(league_key: str) -> None:
    odd = [
        position
        for position, moment in enumerate(_converted(league_key))
        if moment.minute not in (0, 30)
    ]
    assert odd == ODD_MINUTE_POSITIONS[league_key]


@pytest.mark.parametrize(("league_key", "position", "raw_value", "expected"), ODD_PARAMS)
def test_odd_minute_entry_by_position(
    league_key: str, position: int, raw_value: str, expected: datetime
) -> None:
    entry = _entries(league_key)[position]
    assert entry.position == position
    assert entry.ad == entry.ade == raw_value
    assert kickoff_to_utc(raw_value) == expected


@pytest.mark.parametrize("league_key", LEAGUE_PARAMS)
def test_the_latest_kickoff_is_at_the_listed_positions(league_key: str) -> None:
    converted = _converted(league_key)
    latest = max(converted)
    positions = [position for position, moment in enumerate(converted) if moment == latest]
    assert positions == LATEST_POSITIONS[league_key]


@pytest.mark.parametrize("league_key", LEAGUE_PARAMS)
def test_no_kickoff_is_at_a_boundary_hour_or_on_a_clock_change_day(league_key: str) -> None:
    converted = _converted(league_key)
    hours = {moment.hour for moment in converted}
    assert (min(hours), max(hours)) == HOUR_RANGE[league_key]
    for position, moment in enumerate(converted):
        assert moment.second == 0, position
        assert (moment.hour, moment.minute) != (0, 0), position  # no midnight UTC
        assert moment.date() not in CLOCK_CHANGE_DAYS, position


# 6. Closing checks of A07a-2.


def _module_files() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


def _syntax(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _called_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute):
                names.add(func.attr)
            elif isinstance(func, ast.Name):
                names.add(func.id)
    return names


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


def test_the_one_kickoff_function_is_in_kickoff_py_and_no_module_converts_an_epoch() -> None:
    epoch_calls = {"fromtimestamp", "utcfromtimestamp", "timegm"}
    found: set[str] = set()
    for path in _module_files():
        if _called_names(_syntax(path)) & epoch_calls:
            found.add(_relative(path))
    assert found == set()
    owner = SRC / "fanfeed" / "sources" / "flashscore" / "kickoff.py"
    owner_text = owner.read_text(encoding="utf-8")
    assert owner_text.count("def kickoff_to_utc(") == 1
    for path in _module_files():
        if path != owner:
            assert "def kickoff_to_utc(" not in path.read_text(encoding="utf-8"), path


def test_nothing_else_reads_the_raw_kickoff_field() -> None:
    reading_ad_key: set[str] = set()
    reading_ad_attribute: set[str] = set()
    for path in _module_files():
        for node in ast.walk(_syntax(path)):
            if isinstance(node, ast.Constant) and node.value in ("AD", "ADE"):
                reading_ad_key.add(_relative(path))
            if isinstance(node, ast.Attribute) and node.attr in ("ad", "ade"):
                reading_ad_attribute.add(_relative(path))
    # The reader keeps the raw text as `ad` and `ade`; no other module uses the key or the field.
    # A10 step 3 added the day feed reader, which reads the same two keys of ITS feed as raw text
    # (no conversion); it is the only other module allowed to hold them.
    assert reading_ad_key == {
        "fanfeed/sources/flashscore/day_feed_reader.py",
        "fanfeed/sources/flashscore/fixtures_reader.py",
    }
    # `kickoff_to_utc` takes the raw text, so the one module that assembles records (A07a part 4)
    # passes `entry.ad` to it. It is the only reader of the attribute, and it converts nothing.
    # A10b step 1 (owner accepted): exactly one pair is added. `live_state_checks.py` may read the
    # attribute `ad` (the raw kickoff text of a day feed entry) and only to pass it to
    # `day_feed_kickoff_to_utc` for the two kickoff warnings. It converts nothing itself, and `ade`
    # and the raw keys `AD`/`ADE` stay reserved to the two readers (the key guard above).
    assert reading_ad_attribute == {
        "fanfeed/sources/flashscore/fixtures_parser.py",
        "fanfeed/sources/flashscore/live_state_checks.py",
    }


def test_other_time_parsing_in_src_is_only_for_sample_file_names_and_har_files() -> None:
    parsing_calls = {"strptime", "fromisoformat"}
    found: set[str] = set()
    for path in _module_files():
        if _called_names(_syntax(path)) & parsing_calls:
            found.add(_relative(path))
    # Known and not about kickoffs: the timestamp in a sample file name (twice), the time of
    # a HAR entry, and the `--now` option of the plan command. A new file here must be looked at
    # by a person.
    assert found == {
        "fanfeed/scheduler/plan_command.py",
        "fanfeed/sources/sample_listing.py",
        "fanfeed/tools/samples/naming.py",
        "fanfeed/tools/samples/har.py",
    }


def test_the_status_mapping_and_the_kickoff_conversion_do_not_depend_on_each_other() -> None:
    folder = SRC / "fanfeed" / "sources" / "flashscore"
    status = folder / "status_mapping.py"
    kickoff = folder / "kickoff.py"
    status_name = "fanfeed.sources.flashscore.status_mapping"
    kickoff_name = "fanfeed.sources.flashscore.kickoff"
    assert kickoff_name not in _reachable(status)
    assert status_name not in _reachable(kickoff)
    assert not any(name.endswith(".kickoff") for name in _fanfeed_imports(status))
    assert not any(name.endswith(".status_mapping") for name in _fanfeed_imports(kickoff))
    # Neither goes through the package `fanfeed.sources.flashscore` (its `__init__`).
    assert "fanfeed.sources.flashscore" not in _fanfeed_imports(status)
    assert "fanfeed.sources.flashscore" not in _fanfeed_imports(kickoff)


def test_the_real_samples_are_unchanged_by_the_conversion() -> None:
    if not SAMPLES.is_dir():
        pytest.skip("tests/fixtures/flashscore is absent")
    before = _hashes()
    assert before, "no real sample found"
    for league_key in LEAGUES:
        _converted(league_key)
    assert _hashes() == before
