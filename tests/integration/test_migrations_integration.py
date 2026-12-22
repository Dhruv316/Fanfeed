"""The first migration against a real PostgreSQL. All values are MADE UP for a schema test."""

import shutil
from pathlib import Path
from typing import Any, LiteralString

import psycopg
import psycopg.errors
import pytest

from fanfeed.db.migrate import apply_migrations, discover_migrations
from fanfeed.domain.errors import MigrationError

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = ROOT / "supabase" / "migrations"
# The four core tables (A04), `source_mappings` (A08a part 2) and `match_events` (A14c step 1),
# `match_lineups` (A14a step 1).
TABLES = (
    "leagues",
    "teams",
    "team_aliases",
    "matches",
    "source_mappings",
    "match_events",
    "match_lineups",
)
Conn = psycopg.Connection[Any]


def quiet(_line: str) -> None:
    return None


def lit(text: str) -> LiteralString:
    """psycopg wants literal SQL. The text here is fixed in this file or our own migration."""
    return text


def scalar(conn: Conn, query: LiteralString) -> Any:
    row = conn.execute(query).fetchone()
    assert row is not None
    return row[0]


def add_two_teams(conn: Conn) -> None:
    conn.execute("INSERT INTO public.teams (id, name) VALUES ('t-a', 'Made Up A'), ('t-b', 'B')")


def insert_match(conn: Conn, match_id: str = "m-1", **overrides: Any) -> None:
    values: dict[str, Any] = {
        "id": match_id,
        "league_id": "premier-league",
        "kickoff": "2030-01-01T15:00:00+00",
        "home_team_id": "t-a",
        "away_team_id": "t-b",
        "status": "not_started",
        "minute": None,
        "added_time": None,
        "home_score": None,
        "away_score": None,
        "source": "flashscore",
        "updated_at": "2030-01-01T10:00:00+00",
    }
    values.update(overrides)
    columns = ", ".join(values)
    marks = ", ".join(f"%({key})s" for key in values)
    conn.execute(lit(f"INSERT INTO public.matches ({columns}) VALUES ({marks})"), values)


def test_first_run_applies_and_second_run_applies_nothing(
    conn: Conn, test_database_url: str
) -> None:
    first = apply_migrations(
        test_database_url, MIGRATIONS_DIR, connect_timeout_seconds=5, say=quiet
    )
    second = apply_migrations(
        test_database_url, MIGRATIONS_DIR, connect_timeout_seconds=5, say=quiet
    )
    assert first == len(discover_migrations(MIGRATIONS_DIR))
    assert second == 0
    recorded = scalar(conn, "SELECT count(*) FROM fanfeed_internal.applied_migrations")
    assert recorded == first


def test_the_sql_itself_is_harmless_to_run_again(migrated: Conn) -> None:
    for migration in discover_migrations(MIGRATIONS_DIR):
        migrated.execute(lit(migration.sql))
    assert scalar(migrated, "SELECT count(*) FROM public.leagues") == 2


def test_both_leagues_are_seeded_once_and_the_seed_teams_exist(migrated: Conn) -> None:
    rows = migrated.execute("SELECT id, name FROM public.leagues ORDER BY id").fetchall()
    assert rows == [("la-liga", "La Liga"), ("premier-league", "Premier League")]
    # The team seed migration (A08 part 3.2) adds the 40 real teams; A08 part 4.2 updated this
    # line from 0. The detailed team checks are in test_teams_integration.py.
    assert scalar(migrated, "SELECT count(*) FROM public.teams") == 40


def test_duplicate_league_name_and_id_are_rejected(migrated: Conn) -> None:
    with pytest.raises(psycopg.errors.UniqueViolation):
        migrated.execute("INSERT INTO public.leagues (id, name) VALUES ('other', 'La Liga')")
    with pytest.raises(psycopg.errors.UniqueViolation):
        migrated.execute("INSERT INTO public.leagues (id, name) VALUES ('la-liga', 'Other')")


def test_duplicate_alias_per_source_is_rejected_but_another_source_is_fine(migrated: Conn) -> None:
    add_two_teams(migrated)
    sql: LiteralString = (
        "INSERT INTO public.team_aliases (source, alias, team_id) VALUES (%s, %s, %s)"
    )
    migrated.execute(sql, ("flashscore", "Made Up A FC", "t-a"))
    with pytest.raises(psycopg.errors.UniqueViolation):
        migrated.execute(sql, ("flashscore", "Made Up A FC", "t-b"))
    migrated.execute(sql, ("scores365", "Made Up A FC", "t-a"))


def test_alias_must_point_to_an_existing_team(migrated: Conn) -> None:
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        migrated.execute(
            "INSERT INTO public.team_aliases (source, alias, team_id) "
            "VALUES ('flashscore', 'Ghost', 'nope')"
        )


def test_duplicate_match_natural_key_is_rejected(migrated: Conn) -> None:
    add_two_teams(migrated)
    insert_match(migrated, "m-1")
    with pytest.raises(psycopg.errors.UniqueViolation):
        insert_match(migrated, "m-2")
    insert_match(migrated, "m-3", kickoff="2030-01-08T15:00:00+00")  # other kickoff: fine


def test_same_home_and_away_team_is_rejected(migrated: Conn) -> None:
    add_two_teams(migrated)
    with pytest.raises(psycopg.errors.CheckViolation):
        insert_match(migrated, away_team_id="t-a")


@pytest.mark.parametrize(
    "overrides",
    [
        {"home_score": -1, "away_score": 0},
        {"home_score": 0, "away_score": -1},
        {"minute": -1},
        {"minute": 10, "added_time": 0},
        {"added_time": 2, "minute": None},
        {"home_score": 1, "away_score": None},
        {"status": "not_a_status"},
        {"source": "not_a_source"},
    ],
)
def test_bad_match_data_is_rejected(migrated: Conn, overrides: dict[str, Any]) -> None:
    add_two_teams(migrated)
    with pytest.raises(psycopg.errors.CheckViolation):
        insert_match(migrated, **overrides)


def test_match_needs_real_league_and_teams(migrated: Conn) -> None:
    add_two_teams(migrated)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        insert_match(migrated, league_id="no-such-league")
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        insert_match(migrated, home_team_id="no-such-team")


def test_row_level_security_is_on_for_every_table_and_there_are_no_policies(migrated: Conn) -> None:
    rows = migrated.execute(
        "SELECT n.nspname, c.relname, c.relrowsecurity FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE c.relkind = 'r' AND n.nspname IN ('public', 'fanfeed_internal')"
    ).fetchall()
    names = {(schema, table) for schema, table, _ in rows}
    assert {("public", table) for table in TABLES} <= names
    assert ("fanfeed_internal", "applied_migrations") in names
    assert all(enabled for _schema, _table, enabled in rows), rows
    policies = scalar(
        migrated,
        "SELECT count(*) FROM pg_policies WHERE schemaname IN ('public', 'fanfeed_internal')",
    )
    assert policies == 0


def test_only_the_known_tables_exist_in_public(migrated: Conn) -> None:
    rows = migrated.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
    ).fetchall()
    assert [name for (name,) in rows] == sorted(TABLES)


def test_an_edited_applied_migration_is_refused(
    conn: Conn, test_database_url: str, tmp_path: Path
) -> None:
    folder = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS_DIR, folder)
    apply_migrations(test_database_url, folder, connect_timeout_seconds=5, say=quiet)
    file = next(folder.glob("*.sql"))
    file.write_text(file.read_text(encoding="utf-8") + "\n-- edited later\n", encoding="utf-8")
    with pytest.raises(MigrationError, match="edited after it was applied"):
        apply_migrations(test_database_url, folder, connect_timeout_seconds=5, say=quiet)


def test_a_failing_migration_leaves_nothing_behind(
    conn: Conn, test_database_url: str, tmp_path: Path
) -> None:
    folder = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS_DIR, folder)
    (folder / "29990101000000_made_up_broken.sql").write_text(
        "create table public.made_up_half_done (a integer);\nselect 1 / 0;\n", encoding="utf-8"
    )
    with pytest.raises(MigrationError, match="29990101000000_made_up_broken"):
        apply_migrations(test_database_url, folder, connect_timeout_seconds=5, say=quiet)
    assert scalar(conn, "SELECT to_regclass('public.made_up_half_done') IS NULL") is True
    versions = conn.execute("SELECT version FROM fanfeed_internal.applied_migrations").fetchall()
    assert ("29990101000000",) not in versions
    assert len(versions) == len(discover_migrations(MIGRATIONS_DIR))
