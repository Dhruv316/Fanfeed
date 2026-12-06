"""The part 1 normalizer on the REAL samples, with the database lookup (A08a part 2). Offline.

The two real pages (tests/fixtures/flashscore, read only) are served by `ReplayFetcher`, parsed by
the A07c adapter and normalized with a matcher built from the A08 team seed. The lookup is the
database lookup on the MADE UP in-memory fake connection of `tests/fakes/mapping_connection.py`
(no PostgreSQL), and, for the comparison, the in-memory lookup of part 1 filled with the same
MADE UP data. The results must be equal, and with empty data they must be the results of part 1:
110 and 120 fixtures to save, none held, no flag, every fixture new.

The fake database knows three REAL fixtures of each league by their hand-checked ids and kickoffs
(see `test_normalize_fixtures_real_samples.py`), but the internal match ids and the mappings are
MADE UP. A test that needs a real page skips with a reason when the page is absent. The real
samples are only read: this module compares their hashes before and after.
"""

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fanfeed.db.match_lookup import DatabaseMatchLookup
from fanfeed.domain.enums import Source
from fanfeed.matching.alias_matcher import AliasMatcher, AliasRow
from fanfeed.matching.team_seed_reader import load_team_seed
from fanfeed.normalize.fixtures import NormalizedFixtures, normalize_fixtures
from fanfeed.normalize.lookup import MatchLookup, MatchNaturalKey
from fanfeed.pipeline.fixture_model import MatchResolution
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from tests.fakes.mapping_connection import (
    FakeMappingConnection,
    StoredMatch,
    as_connection,
)
from tests.fakes.match_lookup import InMemoryMatchLookup

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
EXPECTED = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}
LEAGUE_IDS = {PREMIER_LEAGUE_KEY: "premier-league", LA_LIGA_KEY: "la-liga"}
NOW = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
LEAGUES = [PREMIER_LEAGUE_KEY, LA_LIGA_KEY]

# Read by hand from the raw fields of the pages (as in test_normalize_fixtures_real_samples.py):
# source match id -> (home team id, away team id, kickoff in UTC).
HAND_CHECKED = {
    PREMIER_LEAGUE_KEY: {
        "U5EV20Ls": ("KluSTr9s", "lId4TMwf", datetime(2026, 11, 29, 12, 0, tzinfo=UTC)),
        "6TzEpJ5D": ("2XrRecc3", "p6ahwuwJ", datetime(2026, 11, 29, 14, 5, tzinfo=UTC)),
        "Y7dcVAyq": ("4fGZN2oK", "UsushcZr", datetime(2027, 1, 30, 17, 30, tzinfo=UTC)),
    },
    LA_LIGA_KEY: {
        "SYXHE5ln": ("jNvak2f3", "W8mj7MDD", datetime(2026, 12, 2, 18, 0, tzinfo=UTC)),
        "4v9a9AC6": ("SKbpVP5K", "jaarqpLQ", datetime(2026, 12, 2, 20, 30, tzinfo=UTC)),
        "GWTmfgPh": ("jNvak2f3", "4jl02tPF", datetime(2027, 2, 28, 16, 0, tzinfo=UTC)),
    },
}


def _skip_without_pages() -> None:
    for file_name in PAGES.values():
        if not (SAMPLES / file_name).is_file():
            pytest.skip(f"real sample {file_name} is not in tests/fixtures/flashscore")


async def _parsed(league_key: str) -> ParseResult[FixtureRecord]:
    selection = ReplaySelection(file_name=PAGES[league_key])
    routes = {build_fixtures_url(league_key): selection}
    fetcher = ReplayFetcher(SAMPLES.parent, Source.FLASHSCORE, routes=routes)
    return await FlashscoreFixturesAdapter(fetcher).fetch_fixtures(league_key)


def _matcher() -> AliasMatcher:
    rows: list[AliasRow] = []
    for team in load_team_seed():
        assert team.flashscore_team_id is not None
        rows.append(AliasRow(Source.FLASHSCORE, team.name, team.flashscore_team_id))
    return AliasMatcher(rows)


async def _normalized(
    league_key: str, parsed: ParseResult[FixtureRecord], lookup: MatchLookup
) -> NormalizedFixtures:
    return await normalize_fixtures(
        parsed,
        league_key=league_key,
        league_ids=LEAGUE_IDS,
        matcher=_matcher(),
        lookup=lookup,
        now=NOW,
    )


def _sample_hashes() -> dict[str, str]:
    if not SAMPLES.is_dir():
        return {}
    paths = [path for path in SAMPLES.glob("fixtures_*") if path.is_file()]
    notes = SAMPLES / "_notes.md"
    if notes.is_file():
        paths.append(notes)
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(paths)}


def _filled(league_key: str) -> tuple[DatabaseMatchLookup, InMemoryMatchLookup]:
    """MADE UP data in the fake database and in the part 1 fake: the same in both.

    Fixture 1 is mapped with the kickoff of the page. Fixture 2 is mapped with a stored kickoff
    one day earlier (so it is `kickoff_changed`). Fixture 3 has no mapping, only a stored match
    with its exact natural key. The internal match ids are MADE UP.
    """
    league_id = LEAGUE_IDS[league_key]
    first, second, third = HAND_CHECKED[league_key].items()
    fake = FakeMappingConnection()
    memory = InMemoryMatchLookup()
    for index, (source_id, (home, away, kickoff)) in enumerate((first, second, third), start=1):
        match_id = f"made-up-match-{league_key}-{index}"
        stored = kickoff - timedelta(days=1) if index == 2 else kickoff
        fake.matches[match_id] = StoredMatch(league_id, home, away, stored)
        memory.add_match(MatchNaturalKey(league_id, home, away, stored), match_id)
        if index <= 2:
            fake.mappings[("flashscore", "match", source_id)] = match_id
            memory.add_mapping(Source.FLASHSCORE, source_id, match_id, stored)
    return DatabaseMatchLookup(as_connection(fake)), memory


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_real_with_an_empty_database_lookup_the_part_1_results_are_unchanged(
    league_key: str,
) -> None:
    _skip_without_pages()
    before = _sample_hashes()
    parsed = await _parsed(league_key)
    with_database = await _normalized(
        league_key, parsed, DatabaseMatchLookup(as_connection(FakeMappingConnection()))
    )
    with_memory = await _normalized(league_key, parsed, InMemoryMatchLookup())
    assert with_database == with_memory
    assert len(with_database.to_save) == EXPECTED[league_key]
    assert with_database.held == ()
    assert with_database.flags == ()
    assert all(fixture.resolution is MatchResolution.NEW for fixture in with_database.to_save)
    assert _sample_hashes() == before


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_real_with_made_up_stored_data_both_lookups_give_the_same_result(
    league_key: str,
) -> None:
    _skip_without_pages()
    before = _sample_hashes()
    parsed = await _parsed(league_key)
    database_lookup, memory_lookup = _filled(league_key)
    with_database = await _normalized(league_key, parsed, database_lookup)
    with_memory = await _normalized(league_key, parsed, memory_lookup)
    assert with_database == with_memory
    by_id = {fixture.source_match_id: fixture for fixture in with_database.to_save}
    first, second, third = HAND_CHECKED[league_key]
    assert by_id[first].resolution is MatchResolution.MAPPED
    assert by_id[first].kickoff_changed is False
    assert by_id[second].resolution is MatchResolution.MAPPED
    assert by_id[second].kickoff_changed is True
    assert by_id[third].resolution is MatchResolution.NATURAL_KEY
    assert with_database.counts.mapped == 2
    assert with_database.counts.by_natural_key == 1
    assert with_database.counts.new == EXPECTED[league_key] - 3
    assert with_database.counts.kickoff_changed == 1
    assert _sample_hashes() == before
