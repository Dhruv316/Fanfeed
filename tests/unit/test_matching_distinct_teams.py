"""The distinct teams of fixture parse results (A08 part 1). Offline, no network, no database.

Two kinds of data are used and each is marked:
- MADE UP records (the first part). They are invented, prove nothing about the site and only check
  what `distinct_teams` does with them.
- The REAL Flashscore pages (tests/fixtures/flashscore, read only), served by `ReplayFetcher` and
  parsed by `parse_fixtures`. A test that needs them skips with a reason when a page is absent.
  The parse results are compared with an INDEPENDENT reading of the raw pages (`_raw_matches`,
  which does not use the parser or the reader), and the study in docs/BUILD_LOG.md ("What the
  teams samples show") is checked against both, so the document cannot drift from the samples.
"""

import asyncio
import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.matching.distinct_teams import DistinctTeam, distinct_teams
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
BUILD_LOG = ROOT / "docs" / "BUILD_LOG.md"
SECTION_HEADING = "#### What the teams samples show"

PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
# SHA-256 of the real pages, as recorded in docs/BUILD_LOG.md and unchanged since.
SAMPLE_SHA256 = {
    PAGES[PREMIER_LEAGUE_KEY]: "4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076",
    PAGES[LA_LIGA_KEY]: "a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74",
}
# The two JSON samples next to the pages (tournament-season lists, not read by the adapter). Each
# is paired with the page captured at the same time (the capture times are in _notes.md).
JSON_SAMPLES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091452.json",
    LA_LIGA_KEY: "fixtures_na_20261130-202221.json",
}
# How these counts were made (independently of the parser): the `fixtures` feed is the text
# between the two backticks after `cjs.initialFeeds['fixtures']`; it is split at `~`; every record
# that starts with `AA÷` is a match; the distinct values of its `AE` (home name) and `AF` (away
# name) fields, checked against the `PX` and `PY` team ids, are the teams. Counted by hand with a
# separate script on both real pages: 20 teams in the EPL page, 20 in the La Liga page.
# `_raw_matches` repeats this at run time, without the parser.
EXPECTED_TEAMS = {PREMIER_LEAGUE_KEY: 20, LA_LIGA_KEY: 20}
# A round of this many matches, with no team twice, holds every team of a 20-team league.
FULL_ROUND = 10
FEED_MARKER = b"cjs.initialFeeds['fixtures']"

# MADE UP: the values of the invented records below.
MADE_UP_FETCHED = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
MADE_UP_SHA256 = "0" * 64


# ---- made-up helpers ----------------------------------------------------------------------------


def _fixture(
    home: str,
    away: str,
    home_id: str | None = None,
    away_id: str | None = None,
    match_id: str = "made-up-1",
) -> FixtureRecord:
    """MADE UP record: only the team fields matter to these tests."""
    return FixtureRecord(
        source=Source.FLASHSCORE,
        fetched_at=MADE_UP_FETCHED,
        match_id=match_id,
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


# ---- the function on MADE UP records ------------------------------------------------------------


def test_made_up_a_team_at_home_and_away_is_counted_once() -> None:
    result = _result(
        _fixture("Alpha FC", "Beta United", "a1", "b2", "m1"),
        _fixture("Beta United", "Gamma City", "b2", "c3", "m2"),
        _fixture("Gamma City", "Alpha FC", "c3", "a1", "m3"),
    )
    teams = distinct_teams({"made-up-league": result})
    assert teams == (
        DistinctTeam("made-up-league", "Alpha FC", "a1"),
        DistinctTeam("made-up-league", "Beta United", "b2"),
        DistinctTeam("made-up-league", "Gamma City", "c3"),
    )


def test_made_up_the_result_is_a_tuple_of_hashable_teams() -> None:
    teams = distinct_teams({"made-up-league": _result(_fixture("Alpha FC", "Beta United"))})
    assert isinstance(teams, tuple)
    assert len(set(teams)) == len(teams)


def test_made_up_the_order_is_stable_whatever_the_order_of_the_records() -> None:
    records = [
        _fixture("Zeta FC", "Alpha FC", "z", "a", "m1"),
        _fixture("Mid Town", "Zeta FC", "m", "z", "m2"),
        _fixture("Alpha FC", "Mid Town", "a", "m", "m3"),
    ]
    forward = distinct_teams({"made-up-league": _result(*records)})
    backward = distinct_teams({"made-up-league": _result(*reversed(records))})
    rotated = distinct_teams({"made-up-league": _result(*records[1:], records[0])})
    assert backward == forward
    assert rotated == forward
    assert [team.name for team in forward] == ["Alpha FC", "Mid Town", "Zeta FC"]


def test_made_up_the_order_is_plain_text_order_not_a_normalized_one() -> None:
    result = _result(
        _fixture("alpha FC", "Zeta FC", "a", "z", "m1"),
        _fixture("Alpha FC", "beta FC", "b", "c", "m2"),
    )
    names = [team.name for team in distinct_teams({"made-up-league": result})]
    # Upper case letters sort before lower case ones: no case folding, nothing is normalized.
    assert names == ["Alpha FC", "Zeta FC", "alpha FC", "beta FC"]


def test_made_up_a_team_in_two_leagues_is_kept_once_per_league() -> None:
    shared = _fixture("Alpha FC", "Beta United", "a1", "b2")
    teams = distinct_teams(
        {
            "second-league": _result(shared),
            "first-league": _result(shared),
        }
    )
    assert teams == (
        DistinctTeam("first-league", "Alpha FC", "a1"),
        DistinctTeam("first-league", "Beta United", "b2"),
        DistinctTeam("second-league", "Alpha FC", "a1"),
        DistinctTeam("second-league", "Beta United", "b2"),
    )


def test_made_up_names_are_kept_exactly() -> None:
    odd_names = [
        "Atl.  Madrid",  # two spaces inside
        "Ñublense & Co.",  # accent and ampersand
        "St. Pauli &amp; Co",  # entity-like text is NOT decoded
        "O'Higgins",
        "Dep. A Coruña",
        "UPPER lower",
    ]
    records = [
        _fixture(name, f"Opponent {number}", f"h{number}", f"o{number}", f"m{number}")
        for number, name in enumerate(odd_names)
    ]
    teams = distinct_teams({"made-up-league": _result(*records)})
    names = {team.name for team in teams}
    assert set(odd_names) <= names
    assert len(names) == 2 * len(odd_names)


def test_made_up_the_record_model_removes_outer_spaces_before_the_function_sees_them() -> None:
    # Not behavior of `distinct_teams`: `NonEmptyStr` strips the text when a record is built, so
    # a record can never hold outer spaces. Recorded here because the study of "leading or
    # trailing spaces" is made on records. The function itself changes nothing.
    record = _fixture("  Padded FC ", "Beta United", "p1", "b2")
    assert record.home_team_name == "Padded FC"
    teams = distinct_teams({"made-up-league": _result(record)})
    assert DistinctTeam("made-up-league", "Padded FC", "p1") in teams


def test_made_up_nothing_is_merged_or_guessed() -> None:
    result = _result(
        _fixture("Alpha FC", "Beta United", "a1", "b2", "m1"),
        # same id, another spelling
        _fixture("Alpha Football Club", "Gamma City", "a1", "c3", "m2"),
        # same name, another id
        _fixture("Delta Town", "Beta United", "d4", "b9", "m3"),
        # no id at all
        _fixture("Delta Town", "Gamma City", None, "c3", "m4"),
    )
    teams = distinct_teams({"made-up-league": result})
    assert teams == (
        DistinctTeam("made-up-league", "Alpha FC", "a1"),
        DistinctTeam("made-up-league", "Alpha Football Club", "a1"),
        DistinctTeam("made-up-league", "Beta United", "b2"),
        DistinctTeam("made-up-league", "Beta United", "b9"),
        DistinctTeam("made-up-league", "Delta Town", None),
        DistinctTeam("made-up-league", "Delta Town", "d4"),
        DistinctTeam("made-up-league", "Gamma City", "c3"),
    )


def test_made_up_no_leagues_and_no_records_give_nothing() -> None:
    assert distinct_teams({}) == ()
    assert distinct_teams({"made-up-league": _result()}) == ()


# ---- the REAL samples ---------------------------------------------------------------------------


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


@dataclass(frozen=True, slots=True)
class RawMatch:
    """One match of a real page as the raw text says it. No parser, no reader."""

    round_label: str
    home_name: str
    home_id: str
    away_name: str
    away_id: str


def _raw_field(record: str, key: str) -> str:
    found = re.search(rf"(?:^|¬){key}÷([^¬]*)", record)
    assert found is not None, f"the key {key} is missing in a record"
    return found.group(1)


def _raw_matches(league_key: str) -> list[RawMatch]:
    """The matches of a real page, read straight from the bytes (the independent count)."""
    body = (SAMPLES / PAGES[league_key]).read_bytes()
    start = body.index(b"`", body.index(FEED_MARKER)) + 1
    feed = body[start : body.index(b"`", start)].decode("utf-8")
    return [
        RawMatch(
            round_label=_raw_field(record, "ER"),
            home_name=_raw_field(record, "AE"),
            home_id=_raw_field(record, "PX"),
            away_name=_raw_field(record, "AF"),
            away_id=_raw_field(record, "PY"),
        )
        for record in feed.split("~")
        if record.startswith("AA÷")
    ]


def _raw_teams(league_key: str) -> set[tuple[str, str]]:
    teams: set[tuple[str, str]] = set()
    for match in _raw_matches(league_key):
        teams.add((match.home_name, match.home_id))
        teams.add((match.away_name, match.away_id))
    return teams


def _fixture_counts(results: dict[str, ParseResult[FixtureRecord]]) -> Counter[DistinctTeam]:
    """How many fixtures each team plays in its page (home and away together)."""
    counts: Counter[DistinctTeam] = Counter()
    for league_key, result in results.items():
        for record in result.records:
            home = DistinctTeam(league_key, record.home_team_name, record.home_source_team_id)
            away = DistinctTeam(league_key, record.away_team_name, record.away_source_team_id)
            counts[home] += 1
            counts[away] += 1
    return counts


def test_the_real_pages_are_the_recorded_files(
    real_results: dict[str, ParseResult[FixtureRecord]],
) -> None:
    hashes = {
        name: hashlib.sha256((SAMPLES / name).read_bytes()).hexdigest() for name in PAGES.values()
    }
    assert hashes == SAMPLE_SHA256
    assert {league: len(result.records) for league, result in real_results.items()} == {
        PREMIER_LEAGUE_KEY: 110,
        LA_LIGA_KEY: 120,
    }


def test_the_team_count_per_league_is_the_independent_count(
    real_results: dict[str, ParseResult[FixtureRecord]],
) -> None:
    teams = distinct_teams(real_results)
    assert dict(Counter(team.league_key for team in teams)) == EXPECTED_TEAMS
    assert {league: len(_raw_teams(league)) for league in PAGES} == EXPECTED_TEAMS


def test_the_teams_are_exactly_the_raw_names_and_ids(
    real_results: dict[str, ParseResult[FixtureRecord]],
) -> None:
    teams = distinct_teams(real_results)
    for league_key in PAGES:
        found = {(t.name, t.source_team_id) for t in teams if t.league_key == league_key}
        assert found == _raw_teams(league_key)


def test_every_real_team_has_a_non_empty_name_and_an_id(
    real_results: dict[str, ParseResult[FixtureRecord]],
) -> None:
    for team in distinct_teams(real_results):
        assert isinstance(team.name, str)
        assert team.name.strip() != ""
        assert team.source_team_id is not None
        assert team.source_team_id.strip() != ""


def test_the_real_order_is_stable(real_results: dict[str, ParseResult[FixtureRecord]]) -> None:
    forward = distinct_teams(real_results)
    reversed_results = {
        league: ParseResult(
            source=result.source,
            fetched_at=result.fetched_at,
            body_sha256=result.body_sha256,
            records=tuple(reversed(result.records)),
        )
        for league, result in reversed(list(real_results.items()))
    }
    assert distinct_teams(reversed_results) == forward
    assert list(forward) == sorted(forward, key=lambda t: (t.league_key, t.name))


@pytest.mark.parametrize("league_key", list(PAGES))
def test_completeness_every_full_round_holds_every_team_of_the_league(
    real_results: dict[str, ParseResult[FixtureRecord]], league_key: str
) -> None:
    teams = distinct_teams(real_results)
    team_ids = {team.source_team_id for team in teams if team.league_key == league_key}
    assert len(team_ids) == EXPECTED_TEAMS[league_key]
    rounds: dict[str, list[str]] = {}
    for match in _raw_matches(league_key):
        rounds.setdefault(match.round_label, []).extend([match.home_id, match.away_id])
    for label, ids in rounds.items():
        assert len(ids) == len(set(ids)), f"a team plays twice in {label}"
    full_rounds = {label: ids for label, ids in rounds.items() if len(ids) == 2 * FULL_ROUND}
    assert full_rounds, "no round of the page is full, so the list cannot be confirmed complete"
    for label, ids in full_rounds.items():
        assert set(ids) == team_ids, f"{label} does not hold every team of the page"


def test_completeness_in_la_liga_every_team_plays_the_same_number_of_fixtures(
    real_results: dict[str, ParseResult[FixtureRecord]],
) -> None:
    counts = _fixture_counts(real_results)
    la_liga = {team: number for team, number in counts.items() if team.league_key == LA_LIGA_KEY}
    assert set(la_liga.values()) == {12}


# ---- the study in docs/BUILD_LOG.md must say what the samples say -------------------------------


def _doc_section() -> list[str]:
    lines = BUILD_LOG.read_text(encoding="utf-8").splitlines()
    starts = [number for number, line in enumerate(lines) if line.strip() == SECTION_HEADING]
    assert len(starts) == 1, f"docs/BUILD_LOG.md needs exactly one {SECTION_HEADING!r} heading"
    section: list[str] = []
    for line in lines[starts[0] + 1 :]:
        if line.startswith("#"):
            break
        section.append(line)
    return section


def _doc_numbers(section: list[str], label: str) -> dict[str, int]:
    """The `name = number` pairs of the one section line that starts with `- <label>: `."""
    prefix = f"- {label}: "
    matching = [line for line in section if line.startswith(prefix)]
    assert len(matching) == 1, f"the section needs exactly one line that starts with {prefix!r}"
    found = re.findall(r"([A-Za-z][A-Za-z -]*?) = (\d+)", matching[0][len(prefix) :])
    return {key: int(value) for key, value in found}


def _doc_table(section: list[str]) -> list[tuple[str, str, str, int]]:
    """The team rows of the section's table: league key, name, team id, fixtures in the page."""
    rows: list[tuple[str, str, str, int]] = []
    for line in section:
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if line.lstrip().startswith("|") and len(cells) == 4 and cells[0] in PAGES:
            rows.append((cells[0], cells[1], cells[2], int(cells[3])))
    return rows


def test_the_log_table_lists_exactly_the_real_teams_in_order(
    real_results: dict[str, ParseResult[FixtureRecord]],
) -> None:
    counts = _fixture_counts(real_results)
    expected = [
        (team.league_key, team.name, team.source_team_id or "", counts[team])
        for team in distinct_teams(real_results)
    ]
    assert _doc_table(_doc_section()) == expected


def test_the_log_counts_per_league_are_the_real_counts(
    real_results: dict[str, ParseResult[FixtureRecord]],
) -> None:
    per_league = Counter(team.league_key for team in distinct_teams(real_results))
    assert _doc_numbers(_doc_section(), "Count") == dict(per_league)


def test_the_log_odd_name_findings_are_the_real_ones(
    real_results: dict[str, ParseResult[FixtureRecord]],
) -> None:
    section = _doc_section()
    names = [team.name for team in distinct_teams(real_results)]
    assert _doc_numbers(section, "Odd-name counts") == {
        "non-ASCII": sum(not name.isascii() for name in names),
        "outer spaces": sum(name != name.strip() for name in names),
        "double spaces": sum("  " in name for name in names),
        "entity-like": sum("&" in name or ";" in name for name in names),
        "with a dot": sum("." in name for name in names),
    }
    assert _doc_numbers(section, "Name length") == {
        "shortest": min(len(name) for name in names),
        "longest": max(len(name) for name in names),
    }


def test_the_log_id_and_name_findings_are_the_real_ones(
    real_results: dict[str, ParseResult[FixtureRecord]],
) -> None:
    teams = distinct_teams(real_results)
    names_of_id: dict[str | None, set[str]] = {}
    ids_of_name: dict[str, set[str | None]] = {}
    leagues_of_id: dict[str | None, set[str]] = {}
    leagues_of_name: dict[str, set[str]] = {}
    for team in teams:
        names_of_id.setdefault(team.source_team_id, set()).add(team.name)
        ids_of_name.setdefault(team.name, set()).add(team.source_team_id)
        leagues_of_id.setdefault(team.source_team_id, set()).add(team.league_key)
        leagues_of_name.setdefault(team.name, set()).add(team.league_key)
    assert _doc_numbers(_doc_section(), "Id and name consistency") == {
        "ids with two names": sum(len(names) > 1 for names in names_of_id.values()),
        "names with two ids": sum(len(ids) > 1 for ids in ids_of_name.values()),
        "ids in both leagues": sum(len(leagues) > 1 for leagues in leagues_of_id.values()),
        "names in both leagues": sum(len(leagues) > 1 for leagues in leagues_of_name.values()),
    }


def test_the_log_completeness_findings_are_the_real_ones(
    real_results: dict[str, ParseResult[FixtureRecord]],
) -> None:
    section = _doc_section()
    full_rounds: dict[str, int] = {}
    for league_key in PAGES:
        sizes = Counter(match.round_label for match in _raw_matches(league_key))
        full_rounds[league_key] = sum(size == FULL_ROUND for size in sizes.values())
    assert _doc_numbers(section, "Full rounds") == full_rounds
    per_team: dict[str, int] = {}
    for league_key in PAGES:
        league_counts = [
            number
            for team, number in _fixture_counts(real_results).items()
            if team.league_key == league_key
        ]
        per_team[f"{league_key} min"] = min(league_counts)
        per_team[f"{league_key} max"] = max(league_counts)
    assert _doc_numbers(section, "Fixtures per team") == per_team


def _json_participants(file_name: str) -> set[tuple[str, str]]:
    """The (id, name) pairs of every `Participant` object in a real JSON sample."""
    found: set[tuple[str, str]] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("__typename") == "Participant" and "id" in node and "name" in node:
                found.add((str(node["id"]), str(node["name"])))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(json.loads((SAMPLES / file_name).read_text(encoding="utf-8")))
    return found


def test_the_log_findings_about_the_other_sample_kind_are_the_real_ones(
    real_results: dict[str, ParseResult[FixtureRecord]],
) -> None:
    for file_name in JSON_SAMPLES.values():
        if not (SAMPLES / file_name).is_file():
            pytest.skip(f"real sample {file_name} is not in tests/fixtures/flashscore")
    teams = distinct_teams(real_results)
    expected: dict[str, int] = {}
    another_name = 0
    for league_key, file_name in JSON_SAMPLES.items():
        pages = {team.source_team_id: team.name for team in teams if team.league_key == league_key}
        participants = _json_participants(file_name)
        shared = {team_id for team_id, _ in participants if team_id in pages}
        another_name += sum((team_id, pages[team_id]) not in participants for team_id in shared)
        expected[f"{league_key} teams only in the pages"] = len(pages) - len(shared)
    expected["ids with another name"] = another_name
    assert _doc_numbers(_doc_section(), "Other sample kind") == expected
