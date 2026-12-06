"""The `source_mappings` table, the mapping functions and the database lookup (A08a part 2).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Each test starts from an empty database
to which the real migrations are applied, so repeated runs do not interfere. After the module, the
rows it added are removed too.

Three kinds of data, each marked:
- The REAL seed file and the REAL migrations (read only): real league ids and team ids.
- The REAL Flashscore fixtures pages in tests/fixtures/flashscore (read only), served by
  `ReplayFetcher` and parsed by the A07c adapter. A test that needs them skips with a reason when
  a page is absent.
- Anything starting with `made-up` or `MADE UP`: the internal match ids, the source ids of the
  made-up mappings and the hostile text. They are never stored outside a test database.

Every test name has `mapping` or `normalize` in it, so `-k "mapping or normalize"` runs them all.
"""

import hashlib
import json
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, LiteralString

import psycopg
import psycopg.errors
import pytest

from fanfeed.db.match_lookup import DatabaseMatchLookup
from fanfeed.db.migrate import apply_migrations, discover_migrations
from fanfeed.db.pool import Database
from fanfeed.db.repositories import (
    MappingConflictError,
    MappingKind,
    UnknownMatchError,
    UnknownTeamError,
    add_source_mapping,
    find_match_id_by_natural_key,
    find_source_mapping,
    get_mapped_match,
)
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import DatabaseConstraintError
from fanfeed.matching.alias_loader import load_alias_matcher
from fanfeed.matching.team_seed import SEED_PATH
from fanfeed.normalize.fixtures import NormalizedFixtures, normalize_fixtures
from fanfeed.normalize.lookup import MappedMatch, MatchLookup, MatchNaturalKey
from fanfeed.pipeline.fixture_model import MatchResolution
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from tests.fakes.match_lookup import InMemoryMatchLookup

Conn = psycopg.Connection[Any]
Runner = Callable[[Callable[[Database], Awaitable[None]]], None]

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = ROOT / "supabase" / "migrations"
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
EXPECTED_FIXTURES = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}
LEAGUE_IDS = {PREMIER_LEAGUE_KEY: "premier-league", LA_LIGA_KEY: "la-liga"}
NOW = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
KICKOFF = datetime(2030, 1, 1, 15, 0, tzinfo=UTC)

# Read by hand from the raw fields of the real pages (see test_normalize_fixtures_real_samples.py):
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

# MADE UP text with quotes, a semicolon, a comment marker and placeholder look-alikes.
MADE_UP_HOSTILE_ID = (
    "MADE UP x'); DROP TABLE public.source_mappings; -- \"q\" \\ %s %(n)s ' OR '1'='1"
)
CORE_TABLES = ("leagues", "teams", "team_aliases", "matches")


def quiet(_line: str) -> None:
    return None


def lit(text: str) -> LiteralString:
    """psycopg wants literal SQL. The text here is fixed in this file or is our own migration."""
    return text


def scalar(conn: Conn, query: LiteralString, params: tuple[Any, ...] = ()) -> Any:
    row = conn.execute(query, params).fetchone()
    assert row is not None
    return row[0]


# ---- unchanged files, and clean-up ----------------------------------------------------------


def hash_folder(folder: Path) -> dict[str, str]:
    """SHA-256 of every file in `folder`, by file name (empty when the folder is missing)."""
    if not folder.is_dir():
        return {}
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.iterdir())
        if path.is_file()
    }


@pytest.fixture(scope="module", autouse=True)
def files_unchanged() -> Iterator[dict[str, dict[str, str]]]:
    """Hash the real samples and the migration files before and after this module."""
    before = {"samples": hash_folder(SAMPLES), "migrations": hash_folder(MIGRATIONS_DIR)}
    yield before
    after = {"samples": hash_folder(SAMPLES), "migrations": hash_folder(MIGRATIONS_DIR)}
    assert after == before


@pytest.fixture(scope="module", autouse=True)
def clean_up_after_module(test_database_url: str) -> Iterator[None]:
    """Remove what these tests added, so the test database is not left with their rows.

    Every test already starts from an empty database (the `conn` fixture drops the tables), so
    this only matters for the rows of the LAST test. It deletes the mappings, then the matches
    with a made-up id, if the tables still exist.
    """
    yield
    with psycopg.connect(test_database_url, autocommit=True) as connection:
        if scalar(connection, "SELECT to_regclass('public.source_mappings') IS NOT NULL"):
            connection.execute("DELETE FROM public.source_mappings")
        if scalar(connection, "SELECT to_regclass('public.matches') IS NOT NULL"):
            connection.execute("DELETE FROM public.matches WHERE id LIKE 'made-up-%'")


# ---- made-up matches on real seeded teams ---------------------------------------------------


def seed_team_ids() -> list[str]:
    """The ids of the Premier League teams of the REAL seed file, in file order."""
    data = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    return [
        entry["flashscore_team_id"]
        for entry in data["teams"]
        if entry["league_key"] == PREMIER_LEAGUE_KEY
    ]


def insert_match(
    conn: Conn,
    match_id: str,
    league_id: str,
    home_team_id: str,
    away_team_id: str,
    kickoff: datetime,
) -> None:
    """A made-up match row on real league and team ids (committed: the connection autocommits)."""
    conn.execute(
        "INSERT INTO public.matches (id, league_id, kickoff, home_team_id, away_team_id, "
        "status, source, updated_at) VALUES (%s, %s, %s, %s, %s, 'not_started', 'flashscore', %s)",
        (match_id, league_id, kickoff, home_team_id, away_team_id, kickoff),
    )


def two_made_up_matches(conn: Conn) -> tuple[str, str]:
    """Two made-up matches of the same two real teams, a week apart. Returns their ids."""
    home, away = seed_team_ids()[:2]
    insert_match(conn, "made-up-match-1", "premier-league", home, away, KICKOFF)
    insert_match(conn, "made-up-match-2", "premier-league", away, home, KICKOFF)
    return "made-up-match-1", "made-up-match-2"


def mapping_rows(conn: Conn) -> list[tuple[Any, ...]]:
    """Every mapping row with its row version (xmin): a rewritten row would differ."""
    return conn.execute(
        "SELECT source, kind, source_id, match_id, team_id, xmin::text "
        "FROM public.source_mappings ORDER BY source, kind, source_id"
    ).fetchall()


# ---- the migration: twice, table, security, keys --------------------------------------------


def test_mapping_migrations_applied_twice_change_nothing_the_second_time(
    conn: Conn, test_database_url: str
) -> None:
    total = len(discover_migrations(MIGRATIONS_DIR))
    first = apply_migrations(
        test_database_url, MIGRATIONS_DIR, connect_timeout_seconds=5, say=quiet
    )
    second = apply_migrations(
        test_database_url, MIGRATIONS_DIR, connect_timeout_seconds=5, say=quiet
    )
    assert first == total
    assert second == 0
    # The SQL itself, run again by hand, must not fail and must not add a row.
    for migration in discover_migrations(MIGRATIONS_DIR):
        conn.execute(lit(migration.sql))
    assert scalar(conn, "SELECT count(*) FROM public.source_mappings") == 0
    stored = conn.execute("SELECT version FROM fanfeed_internal.applied_migrations").fetchall()
    assert len(stored) == total


def test_mapping_table_has_the_columns_the_checks_the_keys_and_no_seed_row(
    migrated: Conn,
) -> None:
    columns = migrated.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = 'source_mappings' "
        "ORDER BY ordinal_position"
    ).fetchall()
    names = [name for (name,) in columns]
    assert names == ["source", "kind", "source_id", "match_id", "team_id", "created_at"]
    assert scalar(migrated, "SELECT count(*) FROM public.source_mappings") == 0
    rows = migrated.execute(
        "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conrelid = 'public.source_mappings'::regclass"
    ).fetchall()
    definitions = {str(name): str(definition) for name, definition in rows}
    assert definitions["source_mappings_pkey"] == "PRIMARY KEY (source, kind, source_id)"
    for name in (
        "source_mappings_source_valid",
        "source_mappings_kind_valid",
        "source_mappings_source_id_not_blank",
        "source_mappings_one_target",
    ):
        assert definitions[name].startswith("CHECK"), name
    foreign = [text for text in definitions.values() if text.startswith("FOREIGN KEY")]
    assert len(foreign) == 2
    assert any("(match_id)" in text and "matches(id)" in text for text in foreign)
    assert any("(team_id)" in text and "teams(id)" in text for text in foreign)
    indexes = migrated.execute(
        "SELECT indexdef FROM pg_indexes "
        "WHERE schemaname = 'public' AND tablename = 'source_mappings'"
    ).fetchall()
    unique = [text for (text,) in indexes if text.startswith("CREATE UNIQUE INDEX")]
    assert any("(source, kind, source_id)" in text for text in unique)


def test_mapping_table_keeps_row_level_security_on_and_has_no_policy(migrated: Conn) -> None:
    enabled = scalar(
        migrated,
        "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.source_mappings'::regclass",
    )
    assert enabled is True
    policies = scalar(
        migrated, "SELECT count(*) FROM pg_policies WHERE tablename = 'source_mappings'"
    )
    assert policies == 0


def test_mapping_the_database_itself_rejects_bad_rows(migrated: Conn) -> None:
    match_one, match_two = two_made_up_matches(migrated)
    team_id = seed_team_ids()[0]
    sql: LiteralString = (
        "INSERT INTO public.source_mappings (source, kind, source_id, match_id, team_id) "
        "VALUES (%s, %s, %s, %s, %s)"
    )
    migrated.execute(sql, ("flashscore", "match", "made-up-src-1", match_one, None))
    migrated.execute(sql, ("flashscore", "team", "made-up-src-1", None, team_id))
    unique, check, foreign = (
        psycopg.errors.UniqueViolation,
        psycopg.errors.CheckViolation,
        psycopg.errors.ForeignKeyViolation,
    )
    flash = "flashscore"
    cases: list[tuple[type[Exception], tuple[Any, ...]]] = [
        # the same (source, kind, source id) again, even for another match
        (unique, (flash, "match", "made-up-src-1", match_two, None)),
        # kind, source and source id rules
        (check, (flash, "player", "made-up-src-2", match_one, None)),
        (check, ("not-a-source", "match", "made-up-src-2", match_one, None)),
        (check, (flash, "match", "   ", match_one, None)),
        # exactly the column of the kind must be set
        (check, (flash, "match", "made-up-src-2", None, None)),
        (check, (flash, "match", "made-up-src-2", match_one, team_id)),
        (check, (flash, "match", "made-up-src-2", None, team_id)),
        (check, (flash, "team", "made-up-src-2", match_one, None)),
        # the foreign keys
        (foreign, (flash, "match", "made-up-src-2", "made-up-x", None)),
        (foreign, (flash, "team", "made-up-src-2", None, "made-up-x")),
    ]
    for error, values in cases:
        with pytest.raises(error):
            migrated.execute(sql, values)
    assert scalar(migrated, "SELECT count(*) FROM public.source_mappings") == 2


def test_mapping_the_four_core_tables_are_not_changed_by_the_new_migration(
    migrated: Conn,
) -> None:
    rows = migrated.execute(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = ANY(%s) "
        "ORDER BY table_name, ordinal_position",
        (list(CORE_TABLES),),
    ).fetchall()
    by_table: dict[str, list[str]] = {}
    for table, column in rows:
        by_table.setdefault(str(table), []).append(str(column))
    assert by_table["leagues"] == ["id", "name", "created_at"]
    assert by_table["teams"] == ["id", "name", "created_at"]
    assert by_table["team_aliases"] == ["source", "alias", "team_id", "created_at"]
    assert by_table["matches"] == [
        "id",
        "league_id",
        "kickoff",
        "home_team_id",
        "away_team_id",
        "status",
        "minute",
        "added_time",
        "home_score",
        "away_score",
        "source",
        "updated_at",
        "created_at",
    ]
    assert scalar(migrated, "SELECT count(*) FROM public.leagues") == 2
    assert scalar(migrated, "SELECT count(*) FROM public.teams") == 40


# ---- the mapping functions ------------------------------------------------------------------


def test_mapping_is_added_once_and_the_same_mapping_again_writes_nothing(
    migrated: Conn, run_with_db: Runner
) -> None:
    match_one, _match_two = two_made_up_matches(migrated)

    async def scenario(db: Database) -> None:
        async with db.connection() as conn:
            added = await add_source_mapping(
                conn, Source.FLASHSCORE, MappingKind.MATCH, "made-up-src-1", match_one
            )
            assert added is True
        versions = mapping_rows(migrated)
        assert len(versions) == 1
        async with db.connection() as conn:
            again = await add_source_mapping(
                conn, Source.FLASHSCORE, MappingKind.MATCH, "made-up-src-1", match_one
            )
            assert again is False
            found = await find_source_mapping(
                conn, Source.FLASHSCORE, MappingKind.MATCH, "made-up-src-1"
            )
            assert found == match_one
        # Same rows with the same row versions: nothing was written the second time.
        assert mapping_rows(migrated) == versions

    run_with_db(scenario)


def test_mapping_to_a_different_match_raises_the_typed_error_and_changes_nothing(
    migrated: Conn, run_with_db: Runner
) -> None:
    match_one, match_two = two_made_up_matches(migrated)

    async def scenario(db: Database) -> None:
        async with db.connection() as conn:
            added = await add_source_mapping(
                conn, Source.FLASHSCORE, MappingKind.MATCH, "made-up-src-1", match_one
            )
            assert added is True
        versions = mapping_rows(migrated)
        async with db.connection() as conn:
            with pytest.raises(MappingConflictError) as info:
                await add_source_mapping(
                    conn, Source.FLASHSCORE, MappingKind.MATCH, "made-up-src-1", match_two
                )
        assert isinstance(info.value, DatabaseConstraintError)
        assert info.value.source == Source.FLASHSCORE
        assert info.value.kind == MappingKind.MATCH
        assert info.value.existing_id == match_one
        assert info.value.requested_id == match_two
        for part in ("flashscore", "match", match_one, match_two):
            assert part in str(info.value)
        assert "made-up-src-1" not in str(info.value)
        assert mapping_rows(migrated) == versions

    run_with_db(scenario)


def test_mapping_to_an_unknown_internal_id_raises_the_typed_error(
    migrated: Conn, run_with_db: Runner
) -> None:
    two_made_up_matches(migrated)

    async def scenario(db: Database) -> None:
        async with db.connection() as conn:
            with pytest.raises(UnknownMatchError) as match_info:
                await add_source_mapping(
                    conn, Source.FLASHSCORE, MappingKind.MATCH, "made-up-src-1", "made-up-none"
                )
        assert isinstance(match_info.value, DatabaseConstraintError)
        assert match_info.value.match_id == "made-up-none"
        async with db.connection() as conn:
            with pytest.raises(UnknownTeamError) as team_info:
                await add_source_mapping(
                    conn, Source.FLASHSCORE, MappingKind.TEAM, "made-up-src-1", "made-up-none"
                )
        assert team_info.value.team_id == "made-up-none"
        assert mapping_rows(migrated) == []

    run_with_db(scenario)


def test_mapping_the_team_kind_is_stored_apart_from_the_match_kind(
    migrated: Conn, run_with_db: Runner
) -> None:
    match_one, _match_two = two_made_up_matches(migrated)
    team_id = seed_team_ids()[0]

    async def scenario(db: Database) -> None:
        async with db.connection() as conn:
            flash, other, kind = Source.FLASHSCORE, Source.SCORES365, MappingKind
            assert await add_source_mapping(conn, flash, kind.MATCH, "made-up-s", match_one)
            assert await add_source_mapping(conn, flash, kind.TEAM, "made-up-s", team_id)
            as_match = await find_source_mapping(conn, flash, kind.MATCH, "made-up-s")
            as_team = await find_source_mapping(conn, flash, kind.TEAM, "made-up-s")
            elsewhere = await find_source_mapping(conn, other, kind.MATCH, "made-up-s")
            assert as_match == match_one
            assert as_team == team_id
            assert elsewhere is None

    run_with_db(scenario)
    assert scalar(migrated, "SELECT count(*) FROM public.source_mappings") == 2


def test_mapping_a_hostile_source_id_is_stored_and_read_back_exactly(
    migrated: Conn, run_with_db: Runner
) -> None:
    match_one, _match_two = two_made_up_matches(migrated)

    async def scenario(db: Database) -> None:
        async with db.connection() as conn:
            added = await add_source_mapping(
                conn, Source.FLASHSCORE, MappingKind.MATCH, MADE_UP_HOSTILE_ID, match_one
            )
            assert added is True
        async with db.connection() as conn:
            found = await find_source_mapping(
                conn, Source.FLASHSCORE, MappingKind.MATCH, MADE_UP_HOSTILE_ID
            )
            mapped = await get_mapped_match(conn, Source.FLASHSCORE, MADE_UP_HOSTILE_ID)
        assert found == match_one
        assert mapped == (match_one, KICKOFF)

    run_with_db(scenario)
    stored = scalar(
        migrated,
        "SELECT source_id FROM public.source_mappings WHERE source = %s AND source_id = %s",
        ("flashscore", MADE_UP_HOSTILE_ID),
    )
    assert stored == MADE_UP_HOSTILE_ID
    # The text did not run as SQL: the tables still hold their rows.
    assert scalar(migrated, "SELECT count(*) FROM public.source_mappings") == 1
    assert scalar(migrated, "SELECT count(*) FROM public.matches") == 2
    assert scalar(migrated, "SELECT count(*) FROM public.teams") == 40


# ---- the database lookup --------------------------------------------------------------------


def test_mapping_lookup_finds_a_match_by_mapping_and_by_natural_key(
    migrated: Conn, run_with_db: Runner
) -> None:
    match_one, match_two = two_made_up_matches(migrated)
    home, away = seed_team_ids()[:2]

    async def scenario(db: Database) -> None:
        async with db.connection() as conn:
            await add_source_mapping(
                conn, Source.FLASHSCORE, MappingKind.MATCH, "made-up-src-1", match_one
            )
            lookup: MatchLookup = DatabaseMatchLookup(conn)
            mapped = await lookup.find_mapped_match(Source.FLASHSCORE, "made-up-src-1")
            assert mapped == MappedMatch(match_one, KICKOFF)
            assert mapped is not None
            assert mapped.kickoff.utcoffset() == timedelta(0)
            assert await lookup.find_mapped_match(Source.FLASHSCORE, "made-up-none") is None
            assert await lookup.find_mapped_match(Source.SCORES365, "made-up-src-1") is None
            key = MatchNaturalKey("premier-league", home, away, KICKOFF)
            assert await lookup.find_match_by_natural_key(key) == match_one
            reversed_key = MatchNaturalKey("premier-league", away, home, KICKOFF)
            assert await lookup.find_match_by_natural_key(reversed_key) == match_two
            later = MatchNaturalKey("premier-league", home, away, KICKOFF + timedelta(seconds=1))
            assert await lookup.find_match_by_natural_key(later) is None
            other = MatchNaturalKey("la-liga", home, away, KICKOFF)
            assert await lookup.find_match_by_natural_key(other) is None
            direct = await find_match_id_by_natural_key(
                conn, "premier-league", home, away, KICKOFF.astimezone(UTC)
            )
            assert direct == match_one

    run_with_db(scenario)


def test_mapping_lookup_writes_nothing(migrated: Conn, run_with_db: Runner) -> None:
    match_one, _match_two = two_made_up_matches(migrated)
    home, away = seed_team_ids()[:2]

    async def scenario(db: Database) -> None:
        async with db.connection() as conn:
            await add_source_mapping(
                conn, Source.FLASHSCORE, MappingKind.MATCH, "made-up-src-1", match_one
            )
        versions = mapping_rows(migrated)
        async with db.connection() as conn:
            lookup = DatabaseMatchLookup(conn)
            await lookup.find_mapped_match(Source.FLASHSCORE, "made-up-src-1")
            await lookup.find_match_by_natural_key(
                MatchNaturalKey("premier-league", home, away, KICKOFF)
            )
        assert mapping_rows(migrated) == versions

    run_with_db(scenario)
    assert scalar(migrated, "SELECT count(*) FROM public.matches") == 2


# ---- the normalizer on the real samples -----------------------------------------------------


async def fetch_and_parse() -> dict[str, ParseResult[FixtureRecord]]:
    """Both real pages, served by `ReplayFetcher` and parsed by `parse_fixtures`."""
    results: dict[str, ParseResult[FixtureRecord]] = {}
    for league_key, file_name in PAGES.items():
        url = build_fixtures_url(league_key)
        selection = ReplaySelection(file_name=file_name)
        fetcher = ReplayFetcher(SAMPLES.parent, Source.FLASHSCORE, routes={url: selection})
        raw = await fetcher.fetch(FetchRequest(source=Source.FLASHSCORE, url=url, expect="html"))
        results[league_key] = parse_fixtures(raw, league_key)
    return results


def skip_without_real_pages() -> None:
    for file_name in PAGES.values():
        if not (SAMPLES / file_name).is_file():
            pytest.skip(f"real sample {file_name} is not in tests/fixtures/flashscore")


def test_normalize_real_samples_with_the_database_lookup_equals_the_fake_lookup(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_pages()
    checked: list[str] = []

    async def scenario(db: Database) -> None:
        results = await fetch_and_parse()
        async with db.connection() as conn:
            matcher = await load_alias_matcher(conn)
            database_lookup = DatabaseMatchLookup(conn)
            for league_key, parsed in results.items():
                kwargs: dict[str, Any] = {
                    "league_key": league_key,
                    "league_ids": LEAGUE_IDS,
                    "matcher": matcher,
                    "now": NOW,
                }
                with_database = await normalize_fixtures(parsed, lookup=database_lookup, **kwargs)
                with_fake = await normalize_fixtures(parsed, lookup=InMemoryMatchLookup(), **kwargs)
                assert with_database == with_fake
                assert len(with_database.to_save) == EXPECTED_FIXTURES[league_key]
                assert with_database.held == ()
                assert with_database.flags == ()
                new = [f.resolution is MatchResolution.NEW for f in with_database.to_save]
                assert all(new)
                checked.append(league_key)

    run_with_db(scenario)
    assert checked == [PREMIER_LEAGUE_KEY, LA_LIGA_KEY]


def test_normalize_real_samples_with_stored_made_up_matches_equals_the_fake_lookup(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_pages()
    # MADE UP internal ids on REAL leagues, REAL team ids and REAL kickoffs. Fixture 1 of each
    # league is mapped, fixture 2 is mapped with a stored kickoff one day earlier, and fixture 3
    # has only a stored match with its natural key.
    memory: dict[str, InMemoryMatchLookup] = {}
    plan: dict[str, list[tuple[str, str, MappedMatch | None]]] = {}
    for league_key, entries in HAND_CHECKED.items():
        memory[league_key] = InMemoryMatchLookup()
        plan[league_key] = []
        for index, (source_id, (home, away, kickoff)) in enumerate(entries.items(), start=1):
            match_id = f"made-up-match-{league_key}-{index}"
            stored = kickoff - timedelta(days=1) if index == 2 else kickoff
            insert_match(migrated, match_id, LEAGUE_IDS[league_key], home, away, stored)
            key = MatchNaturalKey(LEAGUE_IDS[league_key], home, away, stored)
            memory[league_key].add_match(key, match_id)
            if index <= 2:
                memory[league_key].add_mapping(Source.FLASHSCORE, source_id, match_id, stored)
                plan[league_key].append((source_id, match_id, MappedMatch(match_id, stored)))
    checked: list[str] = []

    async def scenario(db: Database) -> None:
        results = await fetch_and_parse()
        async with db.connection() as conn:
            for mappings in plan.values():
                for source_id, match_id, _mapped in mappings:
                    added = await add_source_mapping(
                        conn, Source.FLASHSCORE, MappingKind.MATCH, source_id, match_id
                    )
                    assert added is True
            matcher = await load_alias_matcher(conn)
            database_lookup = DatabaseMatchLookup(conn)
            for league_key, parsed in results.items():
                kwargs: dict[str, Any] = {
                    "league_key": league_key,
                    "league_ids": LEAGUE_IDS,
                    "matcher": matcher,
                    "now": NOW,
                }
                with_database = await normalize_fixtures(parsed, lookup=database_lookup, **kwargs)
                with_fake = await normalize_fixtures(parsed, lookup=memory[league_key], **kwargs)
                assert with_database == with_fake
                by_id = {f.source_match_id: f for f in with_database.to_save}
                first, second, third = HAND_CHECKED[league_key]
                assert by_id[first].resolution is MatchResolution.MAPPED
                assert by_id[first].kickoff_changed is False
                assert by_id[second].resolution is MatchResolution.MAPPED
                assert by_id[second].kickoff_changed is True
                assert by_id[third].resolution is MatchResolution.NATURAL_KEY
                counts: NormalizedFixtures = with_database
                assert counts.counts.mapped == 2
                assert counts.counts.by_natural_key == 1
                assert counts.counts.new == EXPECTED_FIXTURES[league_key] - 3
                checked.append(league_key)

    run_with_db(scenario)
    assert checked == [PREMIER_LEAGUE_KEY, LA_LIGA_KEY]
