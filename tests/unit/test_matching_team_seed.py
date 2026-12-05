"""The team seed file, its generator and its reader (A08 part 3.1). Offline, no database.

Three kinds of data are used and each is marked:
- MADE UP records and made up seed texts (labeled). They are invented and only check what the
  generator and the reader do with them.
- The COMMITTED seed file (`src/fanfeed/matching/data/team_seed.json`), read only.
- The REAL Flashscore pages (tests/fixtures/flashscore, read only), served by `ReplayFetcher` and
  parsed by `parse_fixtures`. A test that needs them skips with a reason when a page is absent
  (`real_results`). The teams of the pages are also read a second time, straight from the bytes of
  the pages with a small reader of this file (`_raw_teams`), which uses neither the parser nor
  `distinct_teams` nor the helpers of the A08-1 test: that is the independent count. It repeats
  the reading rule of the A08-1 test (the `fixtures` feed between two backticks, records split at
  `~`, `AE`/`PX` home and `AF`/`PY` away) and its count (20 teams per league).
"""

import asyncio
import hashlib
import json
import pickle
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import FanFeedError
from fanfeed.matching import regenerate_team_seed
from fanfeed.matching.alias_matcher import AliasMatcher, AliasRow, SourceCounts, TeamMatch
from fanfeed.matching.errors import (
    DuplicateSeedEntryError,
    EmptySeedFieldError,
    MalformedSeedEntryError,
    MissingSeedFieldError,
    TeamSeedEntryError,
    TeamSeedError,
    TeamSeedFormatError,
)
from fanfeed.matching.name_key import name_key
from fanfeed.matching.team_seed import SEED_COMMENT, SEED_PATH, SeedTeam, render_team_seed
from fanfeed.matching.team_seed_reader import load_team_seed, parse_team_seed
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.flashscore.config import (
    FLASHSCORE_FIXTURES_CONFIG,
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    build_fixtures_url,
)
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
MIGRATIONS = ROOT / "supabase" / "migrations"

PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
# SHA-256 of the real pages, as recorded in docs/BUILD_LOG.md and unchanged since.
SAMPLE_SHA256 = {
    PAGES[PREMIER_LEAGUE_KEY]: "4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076",
    PAGES[LA_LIGA_KEY]: "a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74",
}
# Counted by hand with a separate script in A08-1 (and again by `_raw_teams` below).
EXPECTED_TEAMS = {PREMIER_LEAGUE_KEY: 20, LA_LIGA_KEY: 20}
EXPECTED_FIXTURES = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}
FEED_MARKER: Final = b"cjs.initialFeeds['fixtures']"

# MADE UP: the values of the invented records below.
MADE_UP_FETCHED = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
MADE_UP_SHA256 = "0" * 64
# MADE UP: a value that must never show up in an error message (it stands for body text).
MADE_UP_BODY_TEXT = "made-up-body-text-9f3c"


# ---- made-up helpers ----------------------------------------------------------------------------


def _fixture(home: str, away: str, home_id: str | None, away_id: str | None) -> FixtureRecord:
    """MADE UP record: only the team fields matter to these tests."""
    return FixtureRecord(
        source=Source.FLASHSCORE,
        fetched_at=MADE_UP_FETCHED,
        match_id=f"made-up-{home}-{away}",
        league_name="Made-up League",
        kickoff=datetime(2026, 12, 5, 15, 0, tzinfo=UTC),
        home_team_name=home,
        home_source_team_id=home_id,
        away_team_name=away,
        away_source_team_id=away_id,
        status=MatchStatus.NOT_STARTED,
    )


def _result(*records: FixtureRecord) -> ParseResult[FixtureRecord]:
    """MADE UP parse result around the given records."""
    return ParseResult(
        source=Source.FLASHSCORE,
        fetched_at=MADE_UP_FETCHED,
        body_sha256=MADE_UP_SHA256,
        records=records,
    )


def _made_up_results() -> dict[str, ParseResult[FixtureRecord]]:
    """MADE UP: two leagues, one team without an id, one name with a quote and an accent."""
    return {
        "made-up-league-b": _result(_fixture("Zeta FC", 'Eta "B" Eé', "id-z", "id-e")),
        "made-up-league-a": _result(
            _fixture("Beta", "Alpha", "id-b", "id-a"),
            _fixture("Alpha", "Gamma", "id-a", None),
        ),
    }


def _seed_text(*entries: object, comment: object = "MADE UP") -> str:
    """MADE UP seed file text around the given entries (any shape, to build broken files)."""
    return json.dumps({"comment": comment, "teams": list(entries)})


def _entry(league_key: str, name: str, team_id: str | None = None) -> dict[str, str]:
    entry = {"league_key": league_key, "name": name}
    if team_id is not None:
        entry["flashscore_team_id"] = team_id
    return entry


# ---- the generator on MADE UP records -----------------------------------------------------------


def test_made_up_the_generator_is_deterministic() -> None:
    first = render_team_seed(_made_up_results())
    second = render_team_seed(_made_up_results())
    assert first == second
    assert first.encode("utf-8") == second.encode("utf-8")


def test_made_up_the_order_does_not_depend_on_the_order_of_the_input() -> None:
    results = _made_up_results()
    reversed_results = dict(reversed(list(results.items())))
    assert render_team_seed(reversed_results) == render_team_seed(results)


def test_made_up_the_layout_is_one_team_per_line_in_the_stable_order() -> None:
    lines = render_team_seed(_made_up_results()).split("\n")
    assert lines[0] == "{"
    assert lines[1] == f'  "comment": {json.dumps(SEED_COMMENT)},'
    assert lines[2] == '  "teams": ['
    # League key first (made-up-league-a before -b), then the name in plain text order.
    assert lines[3:] == [
        '    {"league_key": "made-up-league-a", "name": "Alpha", "flashscore_team_id": "id-a"},',
        '    {"league_key": "made-up-league-a", "name": "Beta", "flashscore_team_id": "id-b"},',
        '    {"league_key": "made-up-league-a", "name": "Gamma"},',
        '    {"league_key": "made-up-league-b", "name": "Eta \\"B\\" Eé", '
        '"flashscore_team_id": "id-e"},',
        '    {"league_key": "made-up-league-b", "name": "Zeta FC", "flashscore_team_id": "id-z"}',
        "  ]",
        "}",
        "",
    ]


def test_made_up_a_team_without_an_id_has_no_id_field() -> None:
    text = render_team_seed({"made-up-league": _result(_fixture("Alpha", "Beta", None, None))})
    assert "flashscore_team_id" not in text
    assert parse_team_seed(text) == (
        SeedTeam("made-up-league", "Alpha", None),
        SeedTeam("made-up-league", "Beta", None),
    )


def test_made_up_what_the_generator_writes_the_reader_reads_back_exactly() -> None:
    text = render_team_seed(_made_up_results())
    assert parse_team_seed(text) == (
        SeedTeam("made-up-league-a", "Alpha", "id-a"),
        SeedTeam("made-up-league-a", "Beta", "id-b"),
        SeedTeam("made-up-league-a", "Gamma", None),
        SeedTeam("made-up-league-b", 'Eta "B" Eé', "id-e"),
        SeedTeam("made-up-league-b", "Zeta FC", "id-z"),
    )
    # The accent is written as the letter, not as an escape.
    assert "Eé" in text
    assert "\\u" not in text


def test_made_up_one_name_with_two_ids_is_written_twice_and_the_reader_refuses_it() -> None:
    # The generator never merges (A08-1): the same name with two ids stays two entries. The
    # reader then stops on the file, so a person has to look at it before a migration runs.
    records = (
        _fixture("Alpha", "Beta", "id-1", "id-b"),
        _fixture("Alpha", "Gamma", "id-2", "id-g"),
    )
    results = {"made-up-league": _result(*records)}
    text = render_team_seed(results)
    assert text.count('"name": "Alpha"') == 2
    with pytest.raises(DuplicateSeedEntryError) as caught:
        parse_team_seed(text)
    assert (caught.value.position, caught.value.first_position) == (1, 0)


def test_made_up_no_teams_give_a_valid_empty_file() -> None:
    text = render_team_seed({})
    assert text.endswith('  "teams": []\n}\n')
    assert parse_team_seed(text) == ()


# ---- the reader on MADE UP seed texts -----------------------------------------------------------


def test_made_up_the_reader_returns_the_entries_in_file_order() -> None:
    text = _seed_text(_entry("l2", "B", "idb"), _entry("l1", "A"), _entry("l1", "C", "idc"))
    assert parse_team_seed(text) == (
        SeedTeam("l2", "B", "idb"),
        SeedTeam("l1", "A", None),
        SeedTeam("l1", "C", "idc"),
    )


def test_made_up_a_name_is_returned_exactly_with_inner_spaces_and_case() -> None:
    teams = parse_team_seed(_seed_text(_entry("l1", " Odd  Name ")))
    assert teams[0].name == " Odd  Name "


def test_made_up_a_missing_name_raises_with_the_position() -> None:
    good = _entry("l1", "A", "ida")
    text = _seed_text(good, _entry("l1", "B", "idb"), {"league_key": "l1"})
    with pytest.raises(MissingSeedFieldError) as caught:
        parse_team_seed(text)
    assert (caught.value.position, caught.value.field) == (2, "name")
    assert "position 2" in str(caught.value)
    assert "'name'" in str(caught.value)


def test_made_up_a_missing_league_key_raises_with_the_position() -> None:
    with pytest.raises(MissingSeedFieldError) as caught:
        parse_team_seed(_seed_text({"name": "A"}))
    assert (caught.value.position, caught.value.field) == (0, "league_key")


@pytest.mark.parametrize("blank", ["", " ", "   ", "\t"])
def test_made_up_an_empty_or_blank_name_raises_with_the_position(blank: str) -> None:
    text = _seed_text(_entry("l1", "A", "ida"), _entry("l1", blank, "idb"))
    with pytest.raises(EmptySeedFieldError) as caught:
        parse_team_seed(text)
    assert (caught.value.position, caught.value.field) == (1, "name")


@pytest.mark.parametrize("blank", ["", "  "])
def test_made_up_an_empty_league_key_raises_with_the_position(blank: str) -> None:
    text = _seed_text(_entry("l1", "A"), _entry("l1", "B"), _entry(blank, "C"))
    with pytest.raises(EmptySeedFieldError) as caught:
        parse_team_seed(text)
    assert (caught.value.position, caught.value.field) == (2, "league_key")


def test_made_up_an_empty_team_id_raises_with_the_position() -> None:
    with pytest.raises(EmptySeedFieldError) as caught:
        parse_team_seed(_seed_text(_entry("l1", "A", "")))
    assert (caught.value.position, caught.value.field) == (0, "flashscore_team_id")


def test_made_up_a_duplicate_entry_raises_with_both_positions() -> None:
    text = _seed_text(_entry("l1", "A", "ida"), _entry("l1", "B", "idb"), _entry("l1", "A", "ide"))
    with pytest.raises(DuplicateSeedEntryError) as caught:
        parse_team_seed(text)
    assert (caught.value.position, caught.value.first_position) == (2, 0)
    assert caught.value.field == "name"
    assert "position 2" in str(caught.value)
    assert "position 0" in str(caught.value)


def test_made_up_a_duplicate_id_in_one_league_raises_with_both_positions() -> None:
    text = _seed_text(
        _entry("l1", "A", "same"), _entry("l1", "B", "other"), _entry("l1", "C", "same")
    )
    with pytest.raises(DuplicateSeedEntryError) as caught:
        parse_team_seed(text)
    assert (caught.value.position, caught.value.first_position) == (2, 0)
    assert caught.value.field == "flashscore_team_id"


def test_made_up_the_same_name_or_id_in_two_leagues_is_not_a_duplicate() -> None:
    text = _seed_text(_entry("l1", "A", "same"), _entry("l2", "A", "same"))
    assert len(parse_team_seed(text)) == 2


@pytest.mark.parametrize(
    "entry",
    [
        "a plain text row",
        ["l1", "A"],
        None,
        7,
        {"league_key": "l1", "name": 5},
        {"league_key": ["l1"], "name": "A"},
        {"league_key": "l1", "name": "A", "flashscore_team_id": 12},
        {"league_key": "l1", "name": "A", "flashscore_team_id": None},
        {"league_key": "l1", "name": "A", "extra": "x"},
    ],
)
def test_made_up_a_malformed_row_raises_with_the_position(entry: object) -> None:
    text = _seed_text(_entry("l1", "Fine"), entry)
    with pytest.raises(MalformedSeedEntryError) as caught:
        parse_team_seed(text)
    assert caught.value.position == 1
    assert "position 1" in str(caught.value)


def test_made_up_the_first_problem_in_file_order_is_the_one_reported() -> None:
    text = _seed_text(_entry("l1", "A"), {"league_key": "l1"}, _entry("l1", ""))
    with pytest.raises(MissingSeedFieldError) as caught:
        parse_team_seed(text)
    assert caught.value.position == 1


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json at all",
        "[]",
        "null",
        '{"comment": "MADE UP"}',
        '{"teams": []}',
        '{"comment": "MADE UP", "teams": [], "more": 1}',
        '{"comment": 5, "teams": []}',
        '{"comment": "MADE UP", "teams": {}}',
        '{"comment": "MADE UP", "teams": "none"}',
        "﻿" + '{"comment": "MADE UP", "teams": []}',
    ],
)
def test_made_up_a_file_with_the_wrong_shape_raises_the_format_error(text: str) -> None:
    with pytest.raises(TeamSeedFormatError):
        parse_team_seed(text)


def test_made_up_the_errors_never_echo_text_from_the_file() -> None:
    bad_rows = [
        {"league_key": MADE_UP_BODY_TEXT},
        {"league_key": MADE_UP_BODY_TEXT, "name": " "},
        {"league_key": MADE_UP_BODY_TEXT, "name": 5},
        {"league_key": MADE_UP_BODY_TEXT, "name": "A", MADE_UP_BODY_TEXT: "x"},
        MADE_UP_BODY_TEXT,
    ]
    for row in bad_rows:
        with pytest.raises(TeamSeedError) as caught:
            parse_team_seed(_seed_text(row))
        assert MADE_UP_BODY_TEXT not in str(caught.value)
    repeated = _entry(MADE_UP_BODY_TEXT, MADE_UP_BODY_TEXT, MADE_UP_BODY_TEXT)
    with pytest.raises(DuplicateSeedEntryError) as duplicate:
        parse_team_seed(_seed_text(repeated, repeated))
    assert MADE_UP_BODY_TEXT not in str(duplicate.value)
    with pytest.raises(TeamSeedFormatError) as broken:
        parse_team_seed("{" + MADE_UP_BODY_TEXT)
    assert MADE_UP_BODY_TEXT not in str(broken.value)


def _every_error() -> list[TeamSeedError]:
    return [
        TeamSeedFormatError("the file is not valid JSON"),
        MissingSeedFieldError(3, "name"),
        EmptySeedFieldError(4, "league_key"),
        MalformedSeedEntryError(5, "the entry is not an object"),
        MalformedSeedEntryError(5, "the field 'name' is not text", "name"),
        DuplicateSeedEntryError(6, 2, "name"),
    ]


@pytest.mark.parametrize("error", _every_error(), ids=lambda error: type(error).__name__)
def test_made_up_every_seed_error_is_a_fanfeed_error_and_can_be_pickled(
    error: TeamSeedError,
) -> None:
    assert isinstance(error, FanFeedError)
    copy: object = pickle.loads(pickle.dumps(error))
    assert type(copy) is type(error)
    assert str(copy) == str(error)
    if isinstance(error, TeamSeedEntryError):
        assert isinstance(copy, TeamSeedEntryError)
        assert copy.position == error.position
        assert copy.field == error.field


def test_made_up_load_reads_the_given_file_and_checks_it(tmp_path: Path) -> None:
    good = tmp_path / "good.json"
    good.write_bytes(_seed_text(_entry("l1", "A", "ida")).encode("utf-8"))
    assert load_team_seed(good) == (SeedTeam("l1", "A", "ida"),)
    bad = tmp_path / "bad.json"
    bad.write_bytes(_seed_text(_entry("l1", "")).encode("utf-8"))
    with pytest.raises(EmptySeedFieldError):
        load_team_seed(bad)


def test_made_up_a_file_that_is_not_utf8_raises_the_format_error(tmp_path: Path) -> None:
    path = tmp_path / "latin1.json"
    # MADE UP file with a raw Latin-1 byte (0xE9), which is not valid UTF-8.
    path.write_bytes(b'{"comment": "MADE UP", "teams": [{"league_key": "l1", "name": "E\xe9"}]}')
    with pytest.raises(TeamSeedFormatError):
        load_team_seed(path)


def test_made_up_a_missing_file_is_not_hidden(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_team_seed(tmp_path / "absent.json")


# ---- the COMMITTED seed file (needs no real page) -----------------------------------------------


@pytest.fixture(scope="module")
def seed_bytes() -> bytes:
    assert SEED_PATH.is_file(), "the committed seed file is missing"
    return SEED_PATH.read_bytes()


@pytest.fixture(scope="module")
def seed_teams() -> tuple[SeedTeam, ...]:
    return load_team_seed()


def test_the_seed_file_is_utf8_without_bom_with_lf_and_one_final_newline(
    seed_bytes: bytes,
) -> None:
    text = seed_bytes.decode("utf-8")  # raises when it is not UTF-8
    assert not seed_bytes.startswith(b"\xef\xbb\xbf")
    assert not text.startswith("﻿")
    assert b"\r" not in seed_bytes
    assert seed_bytes.endswith(b"}\n")
    assert not seed_bytes.endswith(b"\n\n")
    assert "\t" not in text


def test_the_seed_file_holds_nothing_but_the_comment_and_the_teams(seed_bytes: bytes) -> None:
    document = json.loads(seed_bytes.decode("utf-8"))
    assert list(document) == ["comment", "teams"]
    assert document["comment"] == SEED_COMMENT
    assert "http" not in seed_bytes.decode("utf-8")


def test_the_reader_returns_what_the_file_contains(
    seed_bytes: bytes, seed_teams: tuple[SeedTeam, ...]
) -> None:
    # An independent reading: plain `json.loads`, no validation of ours.
    rows = json.loads(seed_bytes.decode("utf-8"))["teams"]
    assert seed_teams == tuple(
        SeedTeam(row["league_key"], row["name"], row.get("flashscore_team_id")) for row in rows
    )
    assert len(seed_teams) == sum(EXPECTED_TEAMS.values())


def test_every_entry_of_the_real_file_has_a_team_id_so_there_is_an_id_in_every_row(
    seed_teams: tuple[SeedTeam, ...],
) -> None:
    # The A08-1 study: every record of both pages carries a team id.
    assert [team for team in seed_teams if team.flashscore_team_id is None] == []


def test_the_seed_file_is_in_stable_order(seed_teams: tuple[SeedTeam, ...]) -> None:
    order = [(team.league_key, team.name) for team in seed_teams]
    assert order == sorted(order)


def test_the_seed_file_has_no_duplicate_name_keys_across_the_whole_file(
    seed_teams: tuple[SeedTeam, ...],
) -> None:
    keys = [name_key(team.name) for team in seed_teams]
    assert "" not in keys
    assert len(set(keys)) == len(keys)


def test_the_seed_file_has_no_duplicate_team_ids_across_the_whole_file(
    seed_teams: tuple[SeedTeam, ...],
) -> None:
    ids = [team.flashscore_team_id for team in seed_teams]
    assert len(set(ids)) == len(ids)


def _migration_league_keys() -> set[str]:
    sql = "".join(path.read_text(encoding="utf-8") for path in sorted(MIGRATIONS.glob("*.sql")))
    block = re.search(
        r"insert into public\.leagues \(id, name\)\s*values(.*?)on conflict", sql, re.S
    )
    assert block is not None, "the A04 migration no longer seeds the leagues"
    return set(re.findall(r"\(\s*'([^']+)'\s*,", block.group(1)))


def test_every_league_key_of_the_file_is_a_league_of_the_migration_and_the_configuration(
    seed_teams: tuple[SeedTeam, ...],
) -> None:
    in_migration = _migration_league_keys()
    in_configuration = {league.league_key for league in FLASHSCORE_FIXTURES_CONFIG.leagues}
    assert in_migration == {PREMIER_LEAGUE_KEY, LA_LIGA_KEY}
    in_file = {team.league_key for team in seed_teams}
    assert in_file <= in_migration
    assert in_file <= in_configuration
    # Both leagues are in the file, not only one of them.
    assert in_file == in_migration


def test_the_counts_per_league_in_the_file_are_the_recorded_counts(
    seed_teams: tuple[SeedTeam, ...],
) -> None:
    counts = {key: sum(team.league_key == key for team in seed_teams) for key in EXPECTED_TEAMS}
    assert counts == EXPECTED_TEAMS


def test_every_name_is_text_with_no_outer_space_and_no_sample_name_has_one(
    seed_teams: tuple[SeedTeam, ...],
) -> None:
    # The A08-1 study found no name with an outer space in the samples, so the list of names
    # that have one is EMPTY and nothing is allowed by position. If a future sample had one,
    # this test would fail and the name would have to be listed here by position.
    assert all(isinstance(team.name, str) and team.name != "" for team in seed_teams)
    with_outer_space = [
        position for position, team in enumerate(seed_teams) if team.name != team.name.strip()
    ]
    assert with_outer_space == []


def test_the_two_names_with_a_dot_are_kept_exactly_as_in_the_samples(
    seed_teams: tuple[SeedTeam, ...],
) -> None:
    assert [team.name for team in seed_teams if "." in team.name] == [
        "Atl. Madrid",
        "Dep. A Coruna",
    ]


# ---- the REAL pages ------------------------------------------------------------------------------


def _hash_folder() -> dict[str, str]:
    """SHA-256 of every file in the real samples folder, by file name."""
    if not SAMPLES.is_dir():
        return {}
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.iterdir())
        if path.is_file()
    }


@pytest.fixture(scope="module", autouse=True)
def _samples_unchanged() -> Iterator[dict[str, str]]:
    """Hash the real samples before and after this module: no test here may change one."""
    before = _hash_folder()
    yield before
    assert _hash_folder() == before


async def _fetch_and_parse() -> dict[str, ParseResult[FixtureRecord]]:
    """Both real pages, served by `ReplayFetcher` and parsed by `parse_fixtures`."""
    results: dict[str, ParseResult[FixtureRecord]] = {}
    for league_key, file_name in PAGES.items():
        url = build_fixtures_url(league_key)
        selection = ReplaySelection(file_name=file_name)
        fetcher = ReplayFetcher(SAMPLES.parent, Source.FLASHSCORE, routes={url: selection})
        raw = await fetcher.fetch(FetchRequest(source=Source.FLASHSCORE, url=url, expect="html"))
        results[league_key] = parse_fixtures(raw, league_key)
    return results


@pytest.fixture(scope="module")
def real_results() -> dict[str, ParseResult[FixtureRecord]]:
    for file_name in PAGES.values():
        if not (SAMPLES / file_name).is_file():
            pytest.skip(f"real sample {file_name} is not in tests/fixtures/flashscore")
    return asyncio.run(_fetch_and_parse(), loop_factory=asyncio.SelectorEventLoop)


def _raw_field(record: str, key: str) -> str:
    found = re.search(rf"(?:^|¬){key}÷([^¬]*)", record)
    assert found is not None, f"the key {key} is missing in a record"
    return found.group(1)


def _raw_teams(league_key: str) -> set[tuple[str, str, str]]:
    """(league key, name, id) of the teams of a real page, read straight from its bytes."""
    body = (SAMPLES / PAGES[league_key]).read_bytes()
    start = body.index(b"`", body.index(FEED_MARKER)) + 1
    feed = body[start : body.index(b"`", start)].decode("utf-8")
    teams: set[tuple[str, str, str]] = set()
    for record in feed.split("~"):
        if record.startswith("AA÷"):
            teams.add((league_key, _raw_field(record, "AE"), _raw_field(record, "PX")))
            teams.add((league_key, _raw_field(record, "AF"), _raw_field(record, "PY")))
    return teams


def test_the_real_pages_are_the_recorded_files_and_the_parser_still_reads_them(
    real_results: dict[str, ParseResult[FixtureRecord]],
) -> None:
    hashes = {
        name: hashlib.sha256((SAMPLES / name).read_bytes()).hexdigest() for name in PAGES.values()
    }
    assert hashes == SAMPLE_SHA256
    counts = {league: len(result.records) for league, result in real_results.items()}
    assert counts == EXPECTED_FIXTURES


def test_the_seed_file_equals_the_generator_output_byte_for_byte(
    seed_bytes: bytes, real_results: dict[str, ParseResult[FixtureRecord]]
) -> None:
    assert render_team_seed(real_results).encode("utf-8") == seed_bytes


def test_the_generator_is_deterministic_on_the_real_pages(
    real_results: dict[str, ParseResult[FixtureRecord]],
) -> None:
    first = render_team_seed(real_results).encode("utf-8")
    second = render_team_seed(real_results).encode("utf-8")
    assert first == second
    reversed_results = dict(reversed(list(real_results.items())))
    assert render_team_seed(reversed_results).encode("utf-8") == first


def test_the_seed_file_is_exactly_the_set_of_teams_of_the_real_pages(
    seed_teams: tuple[SeedTeam, ...],
    real_results: dict[str, ParseResult[FixtureRecord]],
) -> None:
    assert real_results.keys() == EXPECTED_TEAMS.keys()
    in_file = {(team.league_key, team.name, team.flashscore_team_id) for team in seed_teams}
    raw: set[tuple[str, str, str]] = set()
    for league_key in PAGES:
        raw_league = _raw_teams(league_key)
        assert len(raw_league) == EXPECTED_TEAMS[league_key]
        in_league = [team for team in seed_teams if team.league_key == league_key]
        assert len(in_league) == EXPECTED_TEAMS[league_key]
        raw |= raw_league
    assert in_file == raw
    assert len(seed_teams) == len(raw)


def test_the_seed_teams_match_every_side_of_every_real_fixture(
    seed_teams: tuple[SeedTeam, ...],
    real_results: dict[str, ParseResult[FixtureRecord]],
) -> None:
    # MADE UP team ids (`made-up-team-NN`): the real ids of the seed file are not used here.
    rows = [
        AliasRow(Source.FLASHSCORE, team.name, f"made-up-team-{number:02d}")
        for number, team in enumerate(seed_teams)
    ]
    matcher = AliasMatcher(rows)
    assert matcher.counts()[Source.FLASHSCORE] == SourceCounts(aliases=40, teams=40)
    team_id_of = {team.name: f"made-up-team-{number:02d}" for number, team in enumerate(seed_teams)}
    sides = 0
    for result in real_results.values():
        for record in result.records:
            for name in (record.home_team_name, record.away_team_name):
                found = matcher.match(Source.FLASHSCORE, name)
                assert isinstance(found, TeamMatch), f"unknown team {name!r}"
                assert found.team_id == team_id_of[name]
                sides += 1
    assert sides == 2 * sum(EXPECTED_FIXTURES.values())


# ---- the regeneration tool ----------------------------------------------------------------------


def test_the_regeneration_tool_writes_the_committed_bytes(
    tmp_path: Path, seed_bytes: bytes
) -> None:
    for file_name in PAGES.values():
        if not (SAMPLES / file_name).is_file():
            pytest.skip(f"real sample {file_name} is not in tests/fixtures/flashscore")
    output = tmp_path / "team_seed.json"
    assert regenerate_team_seed.main(["--output", str(output)]) == 0
    assert output.read_bytes() == seed_bytes


def test_made_up_the_regeneration_tool_stops_when_a_page_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "team_seed.json"
    code = regenerate_team_seed.main(["--output", str(output), "--samples-dir", str(tmp_path)])
    assert code == 1
    assert not output.exists()
    assert "sample page missing" in capsys.readouterr().out


def test_made_up_the_default_output_is_the_committed_file() -> None:
    assert SEED_PATH.name == "team_seed.json"
    assert SEED_PATH.parent.name == "data"
