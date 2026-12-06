"""The database `MatchLookup` (A08a part 2) on a fake connection. Offline, no database.

The class under test is `fanfeed.db.match_lookup.DatabaseMatchLookup`. Its connection here is the
MADE UP in-memory fake of `tests/fakes/mapping_connection.py`, so this checks the Python logic
only: which repository function answers which question, and what comes back. Whether PostgreSQL
gives the same answers is checked in `tests/integration/test_source_mappings_integration.py`.

The normalizer of part 1 is also run here, on MADE UP fixtures, with this lookup and with the
in-memory lookup of part 1, filled with the same data: the two results must be equal. Nothing in
the normalizer or its flags was changed in part 2.
"""

from datetime import datetime, timedelta, timezone

from fanfeed.db.match_lookup import DatabaseMatchLookup
from fanfeed.db.repositories import MappingKind, add_source_mapping
from fanfeed.domain.enums import Source
from fanfeed.normalize.fixtures import NormalizedFixtures, normalize_fixtures
from fanfeed.normalize.lookup import MappedMatch, MatchLookup, MatchNaturalKey
from fanfeed.pipeline.fixture_model import MatchResolution
from fanfeed.validate.fixture_flags import FlagCode
from tests.fakes.made_up_fixtures import (
    ALPHA,
    ALPHA_ID,
    BETA,
    BETA_ID,
    GAMMA,
    GAMMA_ID,
    KICKOFF,
    LEAGUE_ID,
    LEAGUE_IDS,
    LEAGUE_KEY,
    NOW,
    made_up_matcher,
    made_up_record,
    made_up_result,
)
from tests.fakes.mapping_connection import (
    FakeMappingConnection,
    StoredMatch,
    as_connection,
)
from tests.fakes.match_lookup import InMemoryMatchLookup

MATCH_A = "made-up-match-a"
MATCH_B = "made-up-match-b"
MATCH_C = "made-up-match-c"
OLD_KICKOFF = KICKOFF - timedelta(days=2)
OTHER_KICKOFF = KICKOFF + timedelta(days=3)


def _connection() -> FakeMappingConnection:
    """Three MADE UP stored matches: A (alpha v beta), B (beta v gamma), C (gamma v alpha)."""
    fake = FakeMappingConnection()
    fake.teams = {ALPHA_ID: "Made Up Alpha", BETA_ID: "Made Up Beta", GAMMA_ID: "Made Up Gamma"}
    fake.matches = {
        MATCH_A: StoredMatch(LEAGUE_ID, ALPHA_ID, BETA_ID, KICKOFF),
        MATCH_B: StoredMatch(LEAGUE_ID, BETA_ID, GAMMA_ID, KICKOFF),
        MATCH_C: StoredMatch(LEAGUE_ID, GAMMA_ID, ALPHA_ID, OTHER_KICKOFF),
    }
    return fake


def _key(home_id: str, away_id: str, kickoff: datetime = KICKOFF) -> MatchNaturalKey:
    return MatchNaturalKey(LEAGUE_ID, home_id, away_id, kickoff)


async def test_made_up_the_database_lookup_follows_the_protocol() -> None:
    lookup: MatchLookup = DatabaseMatchLookup(as_connection(_connection()))
    assert await lookup.find_mapped_match(Source.FLASHSCORE, "made-up-none") is None
    assert await lookup.find_match_by_natural_key(_key(ALPHA_ID, BETA_ID)) == MATCH_A


async def test_made_up_a_mapped_match_comes_back_with_its_stored_kickoff() -> None:
    fake = _connection()
    conn = as_connection(fake)
    await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, "made-up-src-1", MATCH_A)
    found = await DatabaseMatchLookup(conn).find_mapped_match(Source.FLASHSCORE, "made-up-src-1")
    assert found == MappedMatch(MATCH_A, KICKOFF)


async def test_made_up_the_stored_kickoff_is_given_in_utc_whatever_the_session_zone() -> None:
    fake = _connection()
    plus_five = timezone(timedelta(hours=5, minutes=30))
    fake.matches[MATCH_A] = StoredMatch(LEAGUE_ID, ALPHA_ID, BETA_ID, KICKOFF.astimezone(plus_five))
    conn = as_connection(fake)
    await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, "made-up-src-1", MATCH_A)
    found = await DatabaseMatchLookup(conn).find_mapped_match(Source.FLASHSCORE, "made-up-src-1")
    assert found is not None
    assert found.kickoff == KICKOFF
    assert found.kickoff.utcoffset() == timedelta(0)


async def test_made_up_a_mapping_is_only_found_for_its_own_source_and_kind() -> None:
    fake = _connection()
    conn = as_connection(fake)
    await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, "made-up-src-1", MATCH_A)
    await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.TEAM, "made-up-src-2", ALPHA_ID)
    lookup = DatabaseMatchLookup(conn)
    assert await lookup.find_mapped_match(Source.SCORES365, "made-up-src-1") is None
    # A team mapping is never taken for a match mapping.
    assert await lookup.find_mapped_match(Source.FLASHSCORE, "made-up-src-2") is None


async def test_made_up_the_natural_key_is_exact() -> None:
    lookup = DatabaseMatchLookup(as_connection(_connection()))
    assert await lookup.find_match_by_natural_key(_key(BETA_ID, GAMMA_ID)) == MATCH_B
    other = _key(GAMMA_ID, ALPHA_ID, OTHER_KICKOFF)
    assert await lookup.find_match_by_natural_key(other) == MATCH_C
    assert await lookup.find_match_by_natural_key(_key(BETA_ID, ALPHA_ID)) is None
    assert await lookup.find_match_by_natural_key(_key(ALPHA_ID, BETA_ID, OLD_KICKOFF)) is None
    near = _key(ALPHA_ID, BETA_ID, KICKOFF + timedelta(minutes=1))
    assert await lookup.find_match_by_natural_key(near) is None


async def test_made_up_the_database_lookup_writes_nothing() -> None:
    fake = _connection()
    conn = as_connection(fake)
    await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, "made-up-src-1", MATCH_A)
    before = fake.snapshot()
    start = len(fake.calls)
    lookup = DatabaseMatchLookup(conn)
    await lookup.find_mapped_match(Source.FLASHSCORE, "made-up-src-1")
    await lookup.find_match_by_natural_key(_key(ALPHA_ID, BETA_ID))
    asked = [call.query.lstrip().upper() for call in fake.calls[start:]]
    assert len(asked) == 2
    assert all(query.startswith("SELECT") for query in asked)
    assert fake.snapshot() == before


# ---- the normalizer of part 1 with this lookup and with the in-memory lookup ---------------------


def _lookups() -> tuple[DatabaseMatchLookup, InMemoryMatchLookup]:
    """The same MADE UP data twice: in the fake database and in the part 1 fake lookup.

    Two mappings (the stored kickoff of the second one is two days older than A's), and three
    stored matches that the natural key can find.
    """
    fake = _connection()
    fake.matches[MATCH_B] = StoredMatch(LEAGUE_ID, BETA_ID, GAMMA_ID, OLD_KICKOFF)
    fake.mappings[("flashscore", "match", "made-up-src-a")] = MATCH_A
    fake.mappings[("flashscore", "match", "made-up-src-b")] = MATCH_B
    memory = InMemoryMatchLookup()
    memory.add_mapping(Source.FLASHSCORE, "made-up-src-a", MATCH_A, KICKOFF)
    memory.add_mapping(Source.FLASHSCORE, "made-up-src-b", MATCH_B, OLD_KICKOFF)
    memory.add_match(_key(ALPHA_ID, BETA_ID), MATCH_A)
    memory.add_match(_key(BETA_ID, GAMMA_ID, OLD_KICKOFF), MATCH_B)
    memory.add_match(_key(GAMMA_ID, ALPHA_ID, OTHER_KICKOFF), MATCH_C)
    return DatabaseMatchLookup(as_connection(fake)), memory


async def _normalized(lookup: MatchLookup) -> NormalizedFixtures:
    result = made_up_result(
        # mapped, kickoff unchanged
        made_up_record("made-up-src-a", ALPHA, BETA, KICKOFF),
        # mapped, but the record has a NEW kickoff (one day later than the stored one)
        made_up_record("made-up-src-b", BETA, GAMMA, OLD_KICKOFF + timedelta(days=1)),
        # no mapping, found by the natural key
        made_up_record("made-up-src-c", GAMMA, ALPHA, OTHER_KICKOFF),
        # neither: new
        made_up_record("made-up-src-d", ALPHA, GAMMA, KICKOFF),
    )
    return await normalize_fixtures(
        result,
        league_key=LEAGUE_KEY,
        league_ids=LEAGUE_IDS,
        matcher=made_up_matcher(),
        lookup=lookup,
        now=NOW,
    )


async def test_made_up_the_normalizer_gives_the_same_result_with_either_lookup() -> None:
    database_lookup, memory_lookup = _lookups()
    with_database = await _normalized(database_lookup)
    with_memory = await _normalized(memory_lookup)
    assert with_database == with_memory
    resolutions = [fixture.resolution for fixture in with_database.to_save]
    assert resolutions == [
        MatchResolution.MAPPED,
        MatchResolution.MAPPED,
        MatchResolution.NATURAL_KEY,
        MatchResolution.NEW,
    ]
    changed = [fixture.kickoff_changed for fixture in with_database.to_save]
    assert changed == [False, True, False, False]
    assert FlagCode.KICKOFF_CHANGED in {flag.code for flag in with_database.flags}
    assert with_database.counts.mapped == 2
    assert with_database.counts.by_natural_key == 1
    assert with_database.counts.new == 1
    assert with_database.counts.kickoff_changed == 1
