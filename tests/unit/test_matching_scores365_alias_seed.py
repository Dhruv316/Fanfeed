"""The curated 365Scores alias seed, its reader and the study as tests (A18 step 2). Offline.

Data is of three kinds: MADE UP seed texts (labeled), the COMMITTED seed files (read only) and
the REAL samples (read only). Tests that need real samples skip with a reason when one is absent.
"""

import copy
import hashlib
import json
import pickle
from collections.abc import Iterator
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import pytest

from fanfeed.domain.enums import Source
from fanfeed.matching import regenerate_team_seed
from fanfeed.matching.alias_matcher import AliasMatcher, AliasRow, TeamMatch, UnknownTeam
from fanfeed.matching.alias_seed import ALIAS_SEED_PATH, AliasSeedRow, Evidence
from fanfeed.matching.alias_seed_reader import load_alias_seed, parse_alias_seed
from fanfeed.matching.errors import (
    AliasSeedEntryError,
    AliasSeedError,
    AliasSeedFormatError,
    AmbiguousAliasError,
)
from fanfeed.matching.name_key import name_key
from fanfeed.matching.team_seed import SeedTeam
from fanfeed.matching.team_seed_reader import load_team_seed
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.flashscore.config import build_fixtures_url
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.scores365.fixtures_parser import parse_scores365_fixtures
from fanfeed.sources.scores365.request_config import SCORES365_REQUEST_CONFIG

ROOT: Final = Path(__file__).resolve().parents[2]
FLASHSCORE: Final = ROOT / "tests" / "fixtures" / "flashscore"
SCORES365: Final = ROOT / "tests" / "fixtures" / "scores365"
BUILD_LOG: Final = ROOT / "docs" / "BUILD_LOG.md"

# The UNRESOLVED list and the team counts of docs/BUILD_LOG.md, "A18 step 2".
UNRESOLVED: Final[frozenset[str]] = frozenset()
TEAMS_PER_LEAGUE: Final = {"premier-league": 20, "la-liga": 20}
# Statistics answers: their `startTime` is wrong (docs/BUILD_LOG.md, "A17a step 1").
STATISTICS_ANSWERS: Final = frozenset(
    {
        "match_detail_live_20261129-164915-2.json",
        "match_detail_finished_20261211-103835-2.json",
        "match_detail_finished_20261211-104132.json",
    }
)
FINISHED_DAY: Final = "fixtures_na_20261211-103835.json"
LIVE_DAY: Final = "live_list_na_20261129-092659.json"

# MADE UP teams and ids, used only by the loader tests.
MADE_UP_TEAMS: Final = (
    SeedTeam("made-up-league", "Alpha", "id-a"),
    SeedTeam("made-up-league", "Beta", "id-b"),
)


def _entry(alias: str = "Alpha FC", team_id: str = "id-a", **changes: Any) -> dict[str, Any]:
    """MADE UP alias entry."""
    entry: dict[str, Any] = {
        "league_key": "made-up-league",
        "alias": alias,
        "flashscore_team_id": team_id,
        "evidence": "kickoff",
        "verified": True,
    }
    return entry | changes


def _text(*entries: object, **top: Any) -> str:
    """MADE UP seed file text."""
    data = {"comment": "MADE UP", "source": "scores365", "aliases": list(entries)}
    return json.dumps(data | top)


# ---- the loader on the committed file -----------------------------------------------------------


def test_the_committed_file_loads_and_every_team_is_in_the_a08_seed() -> None:
    rows = load_alias_seed()
    official = {(team.league_key, team.flashscore_team_id) for team in load_team_seed()}
    assert {(row.league_key, row.team_id) for row in rows} == official
    keys = [name_key(row.alias) for row in rows]
    assert all(keys)
    assert len(set(keys)) == len(keys)
    ids = [row.scores365_team_id for row in rows]
    assert None not in ids and len(set(ids)) == len(ids)


def test_the_committed_rows_per_league_and_evidence_class() -> None:
    counts: dict[tuple[str, Evidence], int] = {}
    for row in load_alias_seed():
        counts[row.league_key, row.evidence] = counts.get((row.league_key, row.evidence), 0) + 1
        assert row.verified
    assert counts == {
        ("premier-league", Evidence.KEY): 15,
        ("premier-league", Evidence.KICKOFF): 5,
        ("la-liga", Evidence.KEY): 15,
        ("la-liga", Evidence.KICKOFF): 5,
    }


def test_key_rows_have_equal_name_keys_and_kickoff_rows_do_not() -> None:
    names = {team.flashscore_team_id: team.name for team in load_team_seed()}
    for row in load_alias_seed():
        equal = name_key(row.alias) == name_key(names[row.team_id])
        assert equal is (row.evidence is Evidence.KEY), row.alias


def test_the_committed_file_layout_is_one_alias_per_line() -> None:
    raw = ALIAS_SEED_PATH.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"}\n")
    lines = raw.decode("utf-8").splitlines()
    assert len([line for line in lines if line.startswith('    {"league_key"')]) == 40


def test_the_rows_are_immutable() -> None:
    row = load_alias_seed()[0]
    with pytest.raises(FrozenInstanceError):
        row.alias = "made up"  # type: ignore[misc]


# ---- the loader on MADE UP texts ----------------------------------------------------------------


def test_made_up_a_good_text_is_returned_exactly() -> None:
    text = _text(_entry(" Alpha  FC ", scores365_team_id="1"))
    assert parse_alias_seed(text, MADE_UP_TEAMS) == (
        AliasSeedRow("made-up-league", " Alpha  FC ", "id-a", Evidence.KICKOFF, True, "1"),
    )


def test_made_up_one_key_on_two_teams_is_ambiguous() -> None:
    text = _text(_entry("Same Name"), _entry("same  name", "id-b"))
    with pytest.raises(AmbiguousAliasError, match="two different teams"):
        parse_alias_seed(text, MADE_UP_TEAMS)


@pytest.mark.parametrize(
    ("entry", "field"),
    [
        ({key: value for key, value in _entry().items() if key != "alias"}, "alias"),
        ({key: value for key, value in _entry().items() if key != "evidence"}, "evidence"),
        (_entry(alias="  "), "alias"),
        (_entry(alias="..."), "alias"),
        (_entry(team_id="id-unknown"), "flashscore_team_id"),
        (_entry(league_key="other-league"), "flashscore_team_id"),
        (_entry(evidence="guess"), "evidence"),
        (_entry(evidence="curated", verified=False), "evidence"),
        (_entry(verified=False), "verified"),
        (_entry(verified=1), "verified"),
        (_entry(scores365_team_id=1), "scores365_team_id"),
        (_entry(extra="x"), None),
        ("not an object", None),
    ],
)
def test_made_up_a_malformed_entry_fails_clearly(entry: object, field: str | None) -> None:
    with pytest.raises(AliasSeedEntryError) as caught:
        parse_alias_seed(_text(entry), MADE_UP_TEAMS)
    assert (caught.value.position, caught.value.field) == (0, field)
    assert "position 0" in str(caught.value)


def test_made_up_a_repeated_alias_and_a_shared_source_id_fail() -> None:
    with pytest.raises(AliasSeedEntryError, match="repeats"):
        parse_alias_seed(_text(_entry("Alpha"), _entry("ALPHA")), MADE_UP_TEAMS)
    first = _entry("Alpha", scores365_team_id="7")
    second = _entry("Beta", "id-b", scores365_team_id="7")
    with pytest.raises(AliasSeedEntryError, match="two teams"):
        parse_alias_seed(_text(first, second), MADE_UP_TEAMS)


def test_made_up_an_approved_curated_row_loads_unverified_only() -> None:
    approved = frozenset({"Alpha FC"})
    good = _text(_entry(evidence="curated", verified=False))
    assert parse_alias_seed(good, MADE_UP_TEAMS, approved)[0].verified is False
    with pytest.raises(AliasSeedEntryError, match="verified"):
        parse_alias_seed(_text(_entry(evidence="curated")), MADE_UP_TEAMS, approved)


@pytest.mark.parametrize(
    "text",
    [
        "{",
        "[]",
        _text(),
        _text(_entry(), source="flashscore"),
        _text(_entry(), comment=1),
        _text(_entry(), extra=1),
    ],
)
def test_made_up_a_malformed_file_fails_clearly(text: str) -> None:
    with pytest.raises(AliasSeedFormatError, match="alias seed"):
        parse_alias_seed(text, MADE_UP_TEAMS)


def test_made_up_a_file_that_is_not_utf8_fails(tmp_path: Path) -> None:
    path = tmp_path / "made_up.json"
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(AliasSeedFormatError, match="UTF-8"):
        load_alias_seed(path)


@pytest.mark.parametrize(
    "error", [AliasSeedFormatError("x"), AliasSeedEntryError(1, "is wrong", "alias")]
)
def test_made_up_the_errors_can_be_pickled_and_copied(error: AliasSeedError) -> None:
    for other in (pickle.loads(pickle.dumps(error)), copy.copy(error)):
        assert (type(other), str(other), other.args) == (type(error), str(error), error.args)


# ---- the study as tests, on the REAL samples ----------------------------------------------------


def _sample(folder: Path, name: str) -> Path:
    path = folder / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/{folder.name}")
    return path


def _game_objects(node: object) -> Iterator[dict[str, Any]]:
    """Every game object of our leagues at any depth of a 365Scores answer."""
    ours = {int(league.competition_id) for league in SCORES365_REQUEST_CONFIG.leagues}
    if isinstance(node, dict):
        if "homeCompetitor" in node and node.get("competitionId") in ours:
            yield node
        for value in node.values():
            yield from _game_objects(value)
    elif isinstance(node, list):
        for value in node:
            yield from _game_objects(value)


def _parse_365(body: bytes) -> tuple[FixtureRecord, ...]:
    raw = RawResponse(
        source=Source.SCORES365,
        url="https://made-up.invalid/",
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=datetime(2026, 12, 11, 10, 0, tzinfo=UTC),
        elapsed_ms=0,
    )
    return parse_scores365_fixtures(raw).records


def _records_by_file() -> dict[str, list[FixtureRecord]]:
    """Every real sample that holds a game of our leagues, through `parse_scores365_fixtures`.

    A file with a `games` list is parsed as it is. Game objects elsewhere (standings, game data,
    suggestions) are wrapped one by one in a `games` list, as the A18 step 1 study did.
    """
    _sample(SCORES365, LIVE_DAY)
    _sample(SCORES365, FINISHED_DAY)
    found: dict[str, list[FixtureRecord]] = {}
    for path in sorted(SCORES365.glob("*.json")):
        body = path.read_bytes()
        data = json.loads(body)
        records: list[FixtureRecord] = []
        listed: list[object] = []
        if isinstance(data.get("games"), list):
            records.extend(_parse_365(body))
            listed = data["games"]
        for game in _game_objects(data):
            if game not in listed:
                records.extend(_parse_365(json.dumps({"games": [game]}).encode("utf-8")))
        if records:
            found[path.name] = records
    return found


def _matcher(rows: tuple[AliasSeedRow, ...] | None = None) -> AliasMatcher:
    rows = load_alias_seed() if rows is None else rows
    return AliasMatcher(AliasRow(Source.SCORES365, row.alias, row.team_id) for row in rows)


def _names(records: dict[str, list[FixtureRecord]]) -> set[tuple[str, str, str]]:
    """(league, team name, 365Scores team id) of every home and away team."""
    found: set[tuple[str, str, str]] = set()
    for record in (record for group in records.values() for record in group):
        for name, team_id in (
            (record.home_team_name, record.home_source_team_id),
            (record.away_team_name, record.away_source_team_id),
        ):
            assert team_id is not None
            found.add((record.league_name, name, team_id))
    return found


def test_every_365scores_team_matches_except_exactly_the_unresolved_names() -> None:
    matcher = _matcher()
    names = _names(_records_by_file())
    unknown = {
        name
        for _, name, _ in names
        if isinstance(matcher.match(Source.SCORES365, name), UnknownTeam)
    }
    assert unknown == UNRESOLVED


def test_the_seed_equals_the_names_of_the_samples_minus_the_unresolved() -> None:
    seed = {(row.league_key, row.alias, row.scores365_team_id) for row in load_alias_seed()}
    sampled = {item for item in _names(_records_by_file()) if item[1] not in UNRESOLVED}
    assert seed == sampled


def test_each_league_has_the_stated_number_of_teams() -> None:
    matcher = _matcher()
    teams: dict[str, set[str]] = {}
    for league, name, _ in _names(_records_by_file()):
        match = matcher.match(Source.SCORES365, name)
        assert isinstance(match, TeamMatch)
        teams.setdefault(league, set()).add(match.team_id)
    assert {league: len(found) for league, found in teams.items()} == TEAMS_PER_LEAGUE


def test_the_build_log_lists_the_same_unresolved_names() -> None:
    section = BUILD_LOG.read_text(encoding="utf-8").split("## A18 step 2:", 1)[1]
    listed = section.split("### UNRESOLVED names", 1)[1].split("###", 1)[0]
    names = {line[2:].strip() for line in listed.splitlines() if line.startswith("- ")}
    assert names == UNRESOLVED


# ---- the kickoff cross-check --------------------------------------------------------------------


async def _flashscore_fixtures() -> list[FixtureRecord]:
    records: list[FixtureRecord] = []
    for league_key, name in regenerate_team_seed.SAMPLE_PAGES.items():
        _sample(FLASHSCORE, name)
        url = build_fixtures_url(league_key)
        routes = {url: ReplaySelection(file_name=name)}
        fetcher = ReplayFetcher(FLASHSCORE.parent, Source.FLASHSCORE, routes=routes)
        raw = await fetcher.fetch(FetchRequest(source=Source.FLASHSCORE, url=url, expect="html"))
        records.extend(parse_fixtures(raw, league_key).records)
    return records


async def _cross_check(matcher: AliasMatcher) -> tuple[set[str], set[str]]:
    """(game ids that agree, game ids that disagree). Games without overlap are in neither."""
    fixtures: dict[tuple[str, datetime], set[tuple[str | None, str | None]]] = {}
    for fixture in await _flashscore_fixtures():
        pair = (fixture.home_source_team_id, fixture.away_source_team_id)
        fixtures.setdefault((fixture.league_name, fixture.kickoff), set()).add(pair)
    agreed: set[str] = set()
    disagreed: set[str] = set()
    for file_name, records in _records_by_file().items():
        if file_name in STATISTICS_ANSWERS:
            continue
        for record in records:
            pairs = fixtures.get((record.league_name, record.kickoff))
            home = matcher.match(Source.SCORES365, record.home_team_name)
            away = matcher.match(Source.SCORES365, record.away_team_name)
            if pairs is None or not isinstance(home, TeamMatch):
                continue
            if not isinstance(away, TeamMatch):
                continue
            target = agreed if (home.team_id, away.team_id) in pairs else disagreed
            target.add(record.match_id)
    return agreed, disagreed


async def test_every_game_with_a_flashscore_fixture_at_its_kickoff_agrees() -> None:
    agreed, disagreed = await _cross_check(_matcher())
    assert disagreed == set()
    assert len(agreed) == 37


async def test_made_up_swapping_two_seed_teams_is_caught_by_the_cross_check() -> None:
    # MADE UP wrong seed: the teams of two real aliases are exchanged.
    rows = {row.alias: row for row in load_alias_seed()}
    one, two = rows["Hull City"], rows["Leeds United"]
    rows["Hull City"] = AliasSeedRow(**_fields(one) | {"team_id": two.team_id})
    rows["Leeds United"] = AliasSeedRow(**_fields(two) | {"team_id": one.team_id})
    _, disagreed = await _cross_check(_matcher(tuple(rows.values())))
    assert disagreed


def _fields(row: AliasSeedRow) -> dict[str, Any]:
    return {name: getattr(row, name) for name in AliasSeedRow.__slots__}


# ---- the samples stay as they are ---------------------------------------------------------------


async def test_the_real_samples_are_unchanged_by_this_reading() -> None:
    def hashes() -> dict[Path, str]:
        return {
            path: hashlib.sha256(path.read_bytes()).hexdigest()
            for folder in (FLASHSCORE, SCORES365)
            for path in folder.glob("*")
            if path.is_file()
        }

    before = hashes()
    await _cross_check(_matcher())
    assert hashes() == before
