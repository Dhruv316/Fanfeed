"""The teams of A08 against a real PostgreSQL (A08 part 4.2).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Each test starts from an empty
database to which the real migrations are applied, so repeated runs do not interfere.

Three kinds of data, each marked:
- The REAL seed file and the REAL migrations (read only): the expected teams and ids.
- The REAL Flashscore fixtures pages in tests/fixtures/flashscore (read only), served by
  `ReplayFetcher` and parsed by `parse_fixtures`. A test that needs them skips with a reason when
  a page is absent.
- Anything labeled MADE UP: invented aliases and variants of real names. They are never stored
  outside a test database.

HOW THE ROWS ARE COUNTED. The expected side is counted here with plain `json.loads` on the seed
file (the earlier tests count with a regular expression reading of the migration text and with
fixed numbers, see tests/unit/test_matching_team_seed_sql.py). The actual side is counted by the
database itself with `count(*)`. Fixed numbers (20 and 20, 40 in total) are the counts recorded in
docs/BUILD_LOG.md (A08-1).

The `teams` table has no league column, so "the team belongs to the league" is read from the seed
file: the ids of each league are the ids of its seed entries.
"""

import hashlib
import json
import unicodedata
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any, LiteralString

import psycopg
import pytest

from fanfeed.db.migrate import apply_migrations, discover_migrations
from fanfeed.db.pool import Database
from fanfeed.db.repositories import (
    AliasConflictError,
    UnknownTeamError,
    add_team_alias,
    find_team_by_alias,
    list_aliases,
)
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import DatabaseConstraintError
from fanfeed.domain.models import Team
from fanfeed.matching.alias_loader import load_alias_matcher
from fanfeed.matching.alias_matcher import AliasRow, SourceCounts, TeamMatch, UnknownTeam
from fanfeed.matching.alias_seed_reader import load_alias_seed
from fanfeed.matching.name_key import name_key
from fanfeed.matching.team_seed import SEED_PATH
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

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
EXPECTED_TEAMS = {PREMIER_LEAGUE_KEY: 20, LA_LIGA_KEY: 20}
EXPECTED_TOTAL = 40
# One Flashscore alias per team (A08) and one 365Scores alias per team (A18 step 3).
EXPECTED_ALIASES = 2 * EXPECTED_TOTAL
# SHA-256 of the first migration as it was in A04. It must never change.
FIRST_MIGRATION = "20261128120000_create_core_tables.sql"
FIRST_SHA256 = "469f78ba9b007b9b7f425ecf2d4ebad54c75d97cf7629f69f1bfa9999f136919"

# MADE UP aliases. Both start with "MADE UP", so they can be told from real data.
MADE_UP_ALIAS = "MADE UP Rival Name"
MADE_UP_HOSTILE_ALIAS = (
    "MADE UP x'); DROP TABLE public.team_aliases; -- \"q\" \\ %s %(n)s ' OR '1'='1"
)


def quiet(_line: str) -> None:
    return None


def lit(text: str) -> LiteralString:
    """psycopg wants literal SQL. The text here is our own migration file."""
    return text


def scalar(conn: Conn, query: LiteralString, params: tuple[Any, ...] = ()) -> Any:
    row = conn.execute(query, params).fetchone()
    assert row is not None
    return row[0]


# ---- the real seed file, read with plain json --------------------------------------------------


def seed_entries() -> list[dict[str, str]]:
    data = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    entries: list[dict[str, str]] = data["teams"]
    return entries


def seed_ids_by_league() -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for entry in seed_entries():
        result.setdefault(entry["league_key"], set()).add(entry["flashscore_team_id"])
    return result


def seed_id_by_name() -> dict[str, str]:
    return {entry["name"]: entry["flashscore_team_id"] for entry in seed_entries()}


# ---- unchanged files ---------------------------------------------------------------------------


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


def test_team_files_the_real_samples_and_migrations_are_what_the_tests_expect(
    files_unchanged: dict[str, dict[str, str]],
) -> None:
    migrations = files_unchanged["migrations"]
    sql_files = [name for name in migrations if name.endswith(".sql")]
    assert len(sql_files) == len(discover_migrations(MIGRATIONS_DIR))
    assert migrations[FIRST_MIGRATION] == FIRST_SHA256
    samples = files_unchanged["samples"]
    if not samples:
        pytest.skip("no real samples in tests/fixtures/flashscore: nothing to compare")
    assert "_notes.md" in samples
    assert all(name in samples for name in PAGES.values())


def test_team_the_database_holds_exactly_the_checksums_of_the_files(
    migrated: Conn,
) -> None:
    rows = migrated.execute(
        "SELECT version, checksum FROM fanfeed_internal.applied_migrations"
    ).fetchall()
    stored = {str(version): str(checksum) for version, checksum in rows}
    found = discover_migrations(MIGRATIONS_DIR)
    files = {migration.version: migration.checksum for migration in found}
    assert stored == files


# ---- migrations twice, counts, one flashscore alias per team -----------------------------------


def snapshot(conn: Conn) -> tuple[list[Any], list[Any]]:
    """Every team and alias row with its row version (xmin): a rewritten row would differ."""
    teams = conn.execute("SELECT id, name, xmin::text FROM public.teams ORDER BY id").fetchall()
    aliases = conn.execute(
        "SELECT source, alias, team_id, xmin::text FROM public.team_aliases ORDER BY source, alias"
    ).fetchall()
    return teams, aliases


def test_team_migrations_applied_twice_change_nothing_the_second_time(
    conn: Conn, test_database_url: str
) -> None:
    total = len(discover_migrations(MIGRATIONS_DIR))
    first = apply_migrations(
        test_database_url, MIGRATIONS_DIR, connect_timeout_seconds=5, say=quiet
    )
    after_first = snapshot(conn)
    second = apply_migrations(
        test_database_url, MIGRATIONS_DIR, connect_timeout_seconds=5, say=quiet
    )
    assert first == total
    assert second == 0
    assert snapshot(conn) == after_first
    # The seed SQL itself, run again by hand, must not change a row either.
    for migration in discover_migrations(MIGRATIONS_DIR):
        conn.execute(lit(migration.sql))
    assert snapshot(conn) == after_first


def test_team_counts_equal_the_seed_counts_per_league_and_in_total(migrated: Conn) -> None:
    by_league = seed_ids_by_league()
    assert {league: len(ids) for league, ids in by_league.items()} == EXPECTED_TEAMS
    assert len(seed_entries()) == EXPECTED_TOTAL
    for league, ids in by_league.items():
        in_league = scalar(
            migrated, "SELECT count(*) FROM public.teams WHERE id = ANY(%s)", (sorted(ids),)
        )
        assert in_league == EXPECTED_TEAMS[league], league
    assert scalar(migrated, "SELECT count(*) FROM public.teams") == EXPECTED_TOTAL
    assert scalar(migrated, "SELECT count(*) FROM public.team_aliases") == EXPECTED_ALIASES
    for source in ("flashscore", "scores365"):
        of_source = scalar(
            migrated, "SELECT count(*) FROM public.team_aliases WHERE source = %s", (source,)
        )
        assert of_source == EXPECTED_TOTAL, source


def test_team_every_seeded_team_has_exactly_one_flashscore_alias_equal_to_its_name(
    migrated: Conn,
) -> None:
    rows = migrated.execute("SELECT source, alias, team_id FROM public.team_aliases").fetchall()
    aliases_of: dict[str, list[tuple[str, str]]] = {}
    for source, alias, team_id in rows:
        aliases_of.setdefault(team_id, []).append((source, alias))
    team_rows = migrated.execute("SELECT id, name FROM public.teams").fetchall()
    teams = dict(team_rows)
    scores365 = {row.team_id: row.alias for row in load_alias_seed()}
    for entry in seed_entries():
        team_id = entry["flashscore_team_id"]
        assert teams[team_id] == entry["name"]
        assert sorted(aliases_of[team_id]) == [
            ("flashscore", entry["name"]),
            ("scores365", scores365[team_id]),
        ]
    assert len(aliases_of) == EXPECTED_TOTAL


# ---- the matcher loaded from the database, on the real fixtures --------------------------------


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


def test_team_matcher_from_the_database_matches_every_side_of_every_real_fixture(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_pages()
    ids_by_league = seed_ids_by_league()
    id_by_name = seed_id_by_name()
    name_in_database = {
        team_id: name for team_id, name in migrated.execute("SELECT id, name FROM public.teams")
    }
    sides: list[int] = []

    async def scenario(db: Database) -> None:
        results = await fetch_and_parse()
        async with db.connection() as conn:
            matcher = await load_alias_matcher(conn)
        assert matcher.counts()[Source.FLASHSCORE] == SourceCounts(aliases=40, teams=40)
        for league_key, result in results.items():
            assert len(result.records) == EXPECTED_FIXTURES[league_key]
            for record in result.records:
                for name in (record.home_team_name, record.away_team_name):
                    found = matcher.match(Source.FLASHSCORE, name)
                    assert isinstance(found, TeamMatch), f"unknown team {name!r}"
                    assert found.team_id == id_by_name[name]
                    assert found.team_id in ids_by_league[league_key]
                    assert name_in_database[found.team_id] == name
                    sides.append(1)

    run_with_db(scenario)
    assert len(sides) == 2 * sum(EXPECTED_FIXTURES.values())


def team_name_variants(name: str) -> dict[str, str]:
    """MADE UP spellings of a real name that must give the same key."""
    accent_at = next(index for index, char in enumerate(name) if char.lower() in "aeiou")
    accented = unicodedata.normalize("NFC", name[: accent_at + 1] + "́" + name[accent_at + 1 :])
    return {
        "upper case": name.upper(),
        "lower case": name.lower(),
        "extra spaces": "  " + name.replace(" ", "   ") + "  ",
        "punctuation changed": "(" + name.replace(".", "-").replace(" ", "/") + ")",
        "accent added": accented,
    }


def test_team_variants_of_real_names_match_the_same_team_per_source(
    migrated: Conn, run_with_db: Runner
) -> None:
    id_by_name = seed_id_by_name()
    checked: list[int] = []
    scores365_keys = {row.team_id: name_key(row.alias) for row in load_alias_seed()}

    async def scenario(db: Database) -> None:
        async with db.connection() as conn:
            matcher = await load_alias_matcher(conn)
        for name, team_id in id_by_name.items():
            for label, variant in team_name_variants(name).items():
                if label == "accent added":
                    assert variant != name, name
                found = matcher.match(Source.FLASHSCORE, variant)
                assert isinstance(found, TeamMatch), f"{label}: {variant!r}"
                assert found.team_id == team_id, f"{label}: {variant!r}"
                # 365Scores answers only by its own alias of that team.
                other = matcher.match(Source.SCORES365, variant)
                if name_key(variant) == scores365_keys[team_id]:
                    assert isinstance(other, TeamMatch) and other.team_id == team_id
                else:
                    assert other == UnknownTeam(Source.SCORES365, variant)
                checked.append(1)

    run_with_db(scenario)
    assert len(checked) == 5 * EXPECTED_TOTAL


# ---- the alias helpers on a real database ------------------------------------------------------


def test_team_alias_listing_has_a_stable_byte_order(migrated: Conn, run_with_db: Runner) -> None:
    id_by_name = seed_id_by_name()

    async def scenario(db: Database) -> None:
        async with db.connection() as conn:
            first = await list_aliases(conn)
            second = await list_aliases(conn)
        assert first == second
        assert len(first) == EXPECTED_ALIASES
        in_order = sorted(first, key=lambda row: (row.source.value.encode(), row.alias.encode()))
        assert first == in_order
        assert {(row.source, row.alias, row.team_id) for row in first} == {
            (Source.FLASHSCORE, name, team_id) for name, team_id in id_by_name.items()
        } | {(Source.SCORES365, row.alias, row.team_id) for row in load_alias_seed()}

    run_with_db(scenario)


def test_team_alias_add_stores_a_new_alias_and_a_repeat_changes_nothing(
    migrated: Conn, run_with_db: Runner
) -> None:
    team_id = seed_entries()[0]["flashscore_team_id"]

    async def scenario(db: Database) -> None:
        async with db.connection() as conn:
            before = await list_aliases(conn)
            assert await add_team_alias(conn, Source.SCORES365, MADE_UP_ALIAS, team_id) is True
            added = await list_aliases(conn)
        assert len(added) == len(before) + 1
        assert AliasRow(Source.SCORES365, MADE_UP_ALIAS, team_id) in added
        versions = snapshot(migrated)
        async with db.connection() as conn:
            assert await add_team_alias(conn, Source.SCORES365, MADE_UP_ALIAS, team_id) is False
            assert await list_aliases(conn) == added
        assert snapshot(migrated) == versions

    run_with_db(scenario)


def test_team_alias_for_a_different_team_raises_and_changes_nothing(
    migrated: Conn, run_with_db: Runner
) -> None:
    first_id = seed_entries()[0]["flashscore_team_id"]
    second_id = seed_entries()[1]["flashscore_team_id"]

    async def scenario(db: Database) -> None:
        async with db.connection() as conn:
            assert await add_team_alias(conn, Source.SCORES365, MADE_UP_ALIAS, first_id) is True
        versions = snapshot(migrated)
        async with db.connection() as conn:
            with pytest.raises(AliasConflictError) as info:
                await add_team_alias(conn, Source.SCORES365, MADE_UP_ALIAS, second_id)
        assert isinstance(info.value, DatabaseConstraintError)
        assert info.value.source == Source.SCORES365
        assert info.value.existing_team_id == first_id
        assert info.value.requested_team_id == second_id
        assert MADE_UP_ALIAS not in str(info.value)
        assert snapshot(migrated) == versions

    run_with_db(scenario)


def test_team_alias_for_an_unknown_team_id_raises_and_changes_nothing(
    migrated: Conn, run_with_db: Runner
) -> None:
    versions = snapshot(migrated)

    async def scenario(db: Database) -> None:
        async with db.connection() as conn:
            with pytest.raises(UnknownTeamError) as info:
                await add_team_alias(conn, Source.SCORES365, MADE_UP_ALIAS, "made-up-no-such-team")
        assert isinstance(info.value, DatabaseConstraintError)
        assert info.value.team_id == "made-up-no-such-team"
        assert snapshot(migrated) == versions

    run_with_db(scenario)


def test_team_alias_with_hostile_text_is_stored_and_read_back_exactly(
    migrated: Conn, run_with_db: Runner
) -> None:
    entry = seed_entries()[0]
    team_id = entry["flashscore_team_id"]

    async def scenario(db: Database) -> None:
        async with db.connection() as conn:
            added = await add_team_alias(conn, Source.SCORES365, MADE_UP_HOSTILE_ALIAS, team_id)
            assert added is True
        async with db.connection() as conn:
            rows = await list_aliases(conn)
            found = await find_team_by_alias(conn, Source.SCORES365, MADE_UP_HOSTILE_ALIAS)
        assert AliasRow(Source.SCORES365, MADE_UP_HOSTILE_ALIAS, team_id) in rows
        assert found == Team(id=team_id, name=entry["name"])

    run_with_db(scenario)
    stored = scalar(
        migrated,
        "SELECT alias FROM public.team_aliases WHERE source = %s AND alias = %s",
        ("scores365", MADE_UP_HOSTILE_ALIAS),
    )
    assert stored == MADE_UP_HOSTILE_ALIAS
    # The text did not run as SQL: both tables still hold every real row, plus the one alias.
    assert scalar(migrated, "SELECT count(*) FROM public.teams") == EXPECTED_TOTAL
    assert scalar(migrated, "SELECT count(*) FROM public.team_aliases") == EXPECTED_ALIASES + 1


def test_team_alias_of_another_source_matches_only_for_its_own_source(
    migrated: Conn, run_with_db: Runner
) -> None:
    names = seed_id_by_name()
    team_id = seed_entries()[0]["flashscore_team_id"]

    async def scenario(db: Database) -> None:
        async with db.connection() as conn:
            before = await load_alias_matcher(conn)
            assert await add_team_alias(conn, Source.SCORES365, MADE_UP_ALIAS, team_id) is True
            after = await load_alias_matcher(conn)
        for name in names:
            assert after.match(Source.FLASHSCORE, name) == before.match(Source.FLASHSCORE, name)
        assert after.counts()[Source.FLASHSCORE] == SourceCounts(aliases=40, teams=40)
        assert after.counts()[Source.SCORES365] == SourceCounts(
            aliases=EXPECTED_TOTAL + 1, teams=EXPECTED_TOTAL
        )
        found = after.match(Source.SCORES365, MADE_UP_ALIAS.upper())
        assert isinstance(found, TeamMatch)
        assert found.team_id == team_id
        assert after.match(Source.FLASHSCORE, MADE_UP_ALIAS) == UnknownTeam(
            Source.FLASHSCORE, MADE_UP_ALIAS
        )
        assert after.match(Source.RUBISCORE, MADE_UP_ALIAS) == UnknownTeam(
            Source.RUBISCORE, MADE_UP_ALIAS
        )
        # No fallback: a spelling only Flashscore has is unknown for the other source.
        official = "Ath Bilbao"
        assert isinstance(after.match(Source.FLASHSCORE, official), TeamMatch)
        assert after.match(Source.SCORES365, official) == UnknownTeam(Source.SCORES365, official)

    try:
        run_with_db(scenario)
    finally:
        migrated.execute("DELETE FROM public.team_aliases WHERE alias LIKE 'MADE UP%'")
    assert scalar(migrated, "SELECT count(*) FROM public.team_aliases") == EXPECTED_ALIASES


# ---- Row Level Security ------------------------------------------------------------------------


def test_team_tables_keep_row_level_security_on_and_have_no_policy(migrated: Conn) -> None:
    rows = migrated.execute(
        "SELECT c.relname, c.relrowsecurity FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relname IN ('teams', 'team_aliases')"
    ).fetchall()
    assert sorted(rows) == [("team_aliases", True), ("teams", True)]
    policies = scalar(
        migrated,
        "SELECT count(*) FROM pg_policies "
        "WHERE schemaname = 'public' AND tablename IN ('teams', 'team_aliases')",
    )
    assert policies == 0
