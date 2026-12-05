"""Static checks of the SQL migration files and of the migration runner's logic. No database."""

import re
from pathlib import Path

import pytest

from fanfeed.db.migrate import (
    FILE_NAME,
    Migration,
    compute_checksum,
    discover_migrations,
    main,
    plan_migrations,
)
from fanfeed.domain.errors import MigrationError

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "supabase" / "migrations"
FAKE_PASSWORD = "pw-made-up-9999"


def write(directory: Path, name: str, text: str = "select 1;\n") -> None:
    (directory / name).write_text(text, encoding="utf-8", newline="")


def migration(version: str, text: str = "select 1;") -> Migration:
    return Migration(
        version=version,
        name="made_up",
        path=Path(f"{version}_made_up.sql"),
        sql=text,
        checksum=compute_checksum(text.encode()),
    )


# --- the real migration files ---


# The A04 migration. A later migration (A08 part 3.2, the team seed) has its own tests in
# test_matching_team_seed_sql.py, which also check that the set of files is exactly these two.
FIRST_MIGRATION = MIGRATIONS / "20261128120000_create_core_tables.sql"


def real_sql() -> str:
    """The A04 migration text with the `--` comments removed (comments may name Supabase etc.)."""
    text = FIRST_MIGRATION.read_text(encoding="utf-8")
    return "\n".join(line.split("--", 1)[0] for line in text.splitlines())


def test_real_migrations_follow_the_naming_convention_and_are_discovered_in_order() -> None:
    found = discover_migrations(MIGRATIONS)
    assert [m.version for m in found] == sorted(m.version for m in found)
    assert all(FILE_NAME.match(m.path.name) for m in found)


def test_only_the_four_core_tables_are_created() -> None:
    created = re.findall(r"create table if not exists public\.(\w+)", real_sql())
    assert created == ["leagues", "teams", "team_aliases", "matches"]
    for later in ("match_events", "match_lineups", "player_ratings", "source_mappings"):
        assert later not in real_sql()
    for later in ("scrape_runs", "source_health"):
        assert later not in real_sql()


def test_rls_is_enabled_on_every_table_and_no_policy_is_created() -> None:
    sql = real_sql().lower()
    for table in re.findall(r"create table if not exists public\.(\w+)", sql):
        assert f"alter table public.{table} enable row level security" in sql
    assert "create policy" not in sql


def test_migration_uses_no_supabase_only_roles_or_functions() -> None:
    sql = real_sql().lower()
    for word in ("anon", "authenticated", "service_role", "auth.", "supabase", "realtime"):
        assert word not in sql


def test_migration_has_no_transaction_statements() -> None:
    sql = real_sql().lower()
    assert not re.search(r"^\s*(begin|commit|rollback)\b", sql, re.MULTILINE)


def test_exactly_two_leagues_are_seeded_and_no_teams() -> None:
    sql = real_sql()
    assert "'Premier League'" in sql
    assert "'La Liga'" in sql
    assert len(re.findall(r"insert into", sql, re.IGNORECASE)) == 1
    assert "insert into public.leagues" in sql
    assert "on conflict do nothing" in sql


def test_status_is_text_with_a_check_not_an_enum() -> None:
    sql = real_sql().lower()
    assert "create type" not in sql
    assert "matches_status_valid check" in sql


# --- the runner's file discovery ---


def test_files_are_sorted_by_version_not_by_discovery_order(tmp_path: Path) -> None:
    write(tmp_path, "20270101000000_third.sql")
    write(tmp_path, "20260101000000_first.sql")
    write(tmp_path, "20260601000000_second.sql")
    (tmp_path / ".gitkeep").write_text("", encoding="utf-8")
    assert [m.name for m in discover_migrations(tmp_path)] == ["first", "second", "third"]


@pytest.mark.parametrize(
    "name", ["1_short.sql", "20260101000000-dash.sql", "20260101000000_Upper.sql", "notes.sql"]
)
def test_bad_file_names_are_refused(tmp_path: Path, name: str) -> None:
    write(tmp_path, name)
    with pytest.raises(MigrationError, match="bad migration file name"):
        discover_migrations(tmp_path)


def test_two_files_with_one_version_are_refused(tmp_path: Path) -> None:
    write(tmp_path, "20260101000000_a.sql")
    write(tmp_path, "20260101000000_b.sql")
    with pytest.raises(MigrationError, match="share the version"):
        discover_migrations(tmp_path)


def test_missing_folder_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(MigrationError, match="not found"):
        discover_migrations(tmp_path / "nope")


def test_checksum_ignores_line_endings() -> None:
    assert compute_checksum(b"a\nb\n") == compute_checksum(b"a\r\nb\r\n")
    assert compute_checksum(b"a\nb\n") != compute_checksum(b"a\nc\n")


# --- the runner's plan ---


def test_everything_is_pending_on_an_empty_database() -> None:
    migrations = [migration("20260101000000"), migration("20260201000000")]
    assert plan_migrations(migrations, {}) == migrations


def test_nothing_is_pending_when_all_are_applied() -> None:
    migrations = [migration("20260101000000"), migration("20260201000000")]
    applied = {m.version: m.checksum for m in migrations}
    assert plan_migrations(migrations, applied) == []


def test_only_the_new_migration_is_pending() -> None:
    old, new = migration("20260101000000"), migration("20260201000000", "select 2;")
    assert plan_migrations([old, new], {old.version: old.checksum}) == [new]


def test_an_edited_applied_migration_is_refused() -> None:
    original = migration("20260101000000", "select 1;")
    edited = migration("20260101000000", "select 999;")
    with pytest.raises(MigrationError, match="edited after it was applied"):
        plan_migrations([edited], {original.version: original.checksum})


def test_an_applied_migration_whose_file_is_gone_is_refused() -> None:
    with pytest.raises(MigrationError, match="file is missing"):
        plan_migrations([], {"20260101000000": "abc"})


def test_a_new_migration_older_than_an_applied_one_is_refused() -> None:
    applied_one = migration("20260601000000")
    late_old_one = migration("20260101000000", "select 2;")
    with pytest.raises(MigrationError, match="older than"):
        plan_migrations([late_old_one, applied_one], {applied_one.version: applied_one.checksum})


# --- the command line entry point (no database is reached) ---


def test_main_without_database_url_exits_2(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([], environ={}) == 2
    assert "DATABASE_URL is not set" in capsys.readouterr().err


def test_main_with_invalid_url_exits_2_and_hides_it(capsys: pytest.CaptureFixture[str]) -> None:
    bad = f"mysql://u:{FAKE_PASSWORD}@h/d"
    assert main([], environ={"DATABASE_URL": bad}) == 2
    captured = capsys.readouterr()
    assert FAKE_PASSWORD not in captured.err + captured.out


def test_main_with_unreachable_database_exits_1_and_never_prints_the_secret(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Port 1 on the local machine: the connection is refused at once. Nothing leaves the machine.
    url = f"postgresql://postgres:{FAKE_PASSWORD}@127.0.0.1:1/postgres"
    environ = {"DATABASE_URL": url, "FANFEED_DB_CONNECT_TIMEOUT_SECONDS": "2"}
    assert main(["--directory", str(MIGRATIONS)], environ=environ) == 1
    captured = capsys.readouterr()
    assert "FAILED" in captured.err
    assert FAKE_PASSWORD not in captured.err + captured.out
    assert url not in captured.err + captured.out
