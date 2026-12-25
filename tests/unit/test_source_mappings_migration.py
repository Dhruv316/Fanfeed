"""The `source_mappings` migration (A08a part 2). Static checks only: no database is reached.

The committed file is `supabase/migrations/20261205150000_create_source_mappings.sql`. These
tests read its text. Whether PostgreSQL accepts it, creates the table with the right keys and
enforces them is checked by `tests/integration/test_source_mappings_integration.py`.

The comments of the file may name Supabase or the roles, so the text checks run on the SQL with
every `--` comment removed.
"""

import hashlib
import re
from pathlib import Path

import pytest

from fanfeed.db.migrate import FILE_NAME, compute_checksum, discover_migrations, plan_migrations

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "supabase" / "migrations"
FIRST_NAME = "20261128120000_create_core_tables.sql"
SEED_NAME = "20261205120000_seed_teams_and_aliases.sql"
NEW_NAME = "20261205150000_create_source_mappings.sql"
NEW_PATH = MIGRATIONS / NEW_NAME
EVENTS_NAME = "20261219120000_create_match_events.sql"  # A14c step 1
LINEUPS_NAME = "20261221120000_create_match_lineups.sql"  # A14a
SCORES365_NAME = "20261224120000_seed_scores365_team_aliases.sql"  # A18 step 3
INDEX_NAME = "20261225120000_add_source_mappings_match_unique_index.sql"  # A18a step 3
# SHA-256 of the two earlier migrations as they were before this build. They must never change.
EARLIER_SHA256 = {
    FIRST_NAME: "469f78ba9b007b9b7f425ecf2d4ebad54c75d97cf7629f69f1bfa9999f136919",
    SEED_NAME: "5e1ce90e8df7302482d14fde0d7c0429d2fe0f2aaad07493607719cd63d6c47d",
}
COLUMNS = ["source", "kind", "source_id", "match_id", "team_id", "created_at"]
CONSTRAINTS = [
    "source_mappings_pkey",
    "source_mappings_source_valid",
    "source_mappings_kind_valid",
    "source_mappings_source_id_not_blank",
    "source_mappings_one_target",
]


def code() -> str:
    """The SQL of the new migration with every `--` comment removed, in lower case."""
    text = NEW_PATH.read_text(encoding="utf-8")
    return "\n".join(line.split("--", 1)[0] for line in text.splitlines()).lower()


def statements() -> list[str]:
    return [" ".join(part.split()) for part in code().split(";") if part.strip()]


# ---- the file itself -------------------------------------------------------------------------


def test_the_file_is_utf8_without_bom_with_lf_only_and_one_final_newline() -> None:
    data = NEW_PATH.read_bytes()
    assert not data.startswith(b"\xef\xbb\xbf")
    data.decode("utf-8")
    assert b"\r" not in data
    assert data.endswith(b"\n")
    assert not data.endswith(b"\n\n")
    assert data.strip() != b""


def test_git_keeps_the_file_byte_exact() -> None:
    attributes = (MIGRATIONS / ".gitattributes").read_text(encoding="utf-8")
    assert f"{NEW_NAME} -text" in attributes.splitlines()
    # The earlier rule for the seed migration is still there.
    assert f"{SEED_NAME} -text" in attributes.splitlines()


# ---- file name, order, earlier files ---------------------------------------------------------


def test_the_file_name_follows_the_numbering_and_is_the_third_in_order() -> None:
    assert FILE_NAME.match(NEW_NAME) is not None
    names = sorted(path.name for path in MIGRATIONS.glob("*.sql"))
    assert names == [
        FIRST_NAME,
        SEED_NAME,
        NEW_NAME,
        EVENTS_NAME,
        LINEUPS_NAME,
        SCORES365_NAME,
        INDEX_NAME,
    ]
    assert names[2] == NEW_NAME


def test_the_runner_lists_the_four_files_in_the_right_order() -> None:
    found = discover_migrations(MIGRATIONS)
    assert [migration.path.name for migration in found] == [
        FIRST_NAME,
        SEED_NAME,
        NEW_NAME,
        EVENTS_NAME,
        LINEUPS_NAME,
        SCORES365_NAME,
        INDEX_NAME,
    ]
    assert [migration.name for migration in found] == [
        "create_core_tables",
        "seed_teams_and_aliases",
        "create_source_mappings",
        "create_match_events",
        "create_match_lineups",
        "seed_scores365_team_aliases",
        "add_source_mappings_match_unique_index",
    ]
    versions = [migration.version for migration in found]
    assert versions == sorted(set(versions))
    assert found[2].version == NEW_NAME.split("_", 1)[0]
    assert found[2].checksum == compute_checksum(NEW_PATH.read_bytes())


def test_the_runner_plans_only_the_new_file_when_the_earlier_two_are_applied() -> None:
    first, seed, new, *_later = discover_migrations(MIGRATIONS)
    everything = [first, seed, new]
    assert plan_migrations(everything, {}) == everything
    applied = {first.version: first.checksum, seed.version: seed.checksum}
    assert plan_migrations(everything, applied) == [new]
    applied[new.version] = new.checksum
    assert plan_migrations(everything, applied) == []


@pytest.mark.parametrize("name", sorted(EARLIER_SHA256))
def test_the_earlier_migration_files_are_unchanged(name: str) -> None:
    digest = hashlib.sha256((MIGRATIONS / name).read_bytes()).hexdigest()
    assert digest == EARLIER_SHA256[name]


# ---- what the SQL does -----------------------------------------------------------------------


def test_the_file_creates_one_table_two_indexes_and_enables_row_level_security() -> None:
    kinds = [statement.split(" (")[0] for statement in statements()]
    assert kinds == [
        "create table if not exists public.source_mappings",
        "create index if not exists source_mappings_match_id_idx on public.source_mappings",
        "create index if not exists source_mappings_team_id_idx on public.source_mappings",
        "alter table public.source_mappings enable row level security",
    ]


def test_every_statement_is_safe_to_run_twice() -> None:
    for statement in statements():
        if statement.startswith("create "):
            assert " if not exists " in statement, statement
        else:
            assert statement.startswith("alter table public.source_mappings enable row level")
    sql = code()
    for word in ("drop ", "create or replace", "truncate", "delete ", "update ", "insert "):
        assert word not in sql, word
    assert not re.search(r"^\s*(begin|commit|rollback)\b", sql, re.MULTILINE)


def test_no_row_is_seeded() -> None:
    assert "insert" not in code()
    assert "values" not in code()


def test_row_level_security_is_enabled_and_no_policy_is_created() -> None:
    sql = code()
    assert "alter table public.source_mappings enable row level security" in sql
    for word in ("create policy", "alter policy", "grant ", "revoke ", "force row level"):
        assert word not in sql, word


def test_no_supabase_only_role_function_or_extension_is_used() -> None:
    sql = code()
    for word in ("auth.", "anon", "authenticated", "service_role", "supabase_", "realtime"):
        assert word not in sql, word
    assert "create extension" not in sql
    assert "create schema" not in sql
    assert "create type" not in sql


def test_the_earlier_tables_are_not_changed() -> None:
    sql = code()
    # The only table that is created or altered is the new one.
    assert re.findall(r"create table (?:if not exists )?([\w.]+)", sql) == [
        "public.source_mappings"
    ]
    assert re.findall(r"alter table ([\w.]+)", sql) == ["public.source_mappings"]
    assert re.findall(r"create index (?:if not exists )?\w+ on ([\w.]+)", sql) == [
        "public.source_mappings",
        "public.source_mappings",
    ]
    # The earlier tables are only referenced by two foreign keys.
    assert re.findall(r"references ([\w.]+) \(", sql) == ["public.matches", "public.teams"]
    for table in ("leagues", "team_aliases"):
        assert f"public.{table}" not in sql


def test_the_table_has_the_columns_of_docs_04_and_the_named_constraints() -> None:
    sql = code()
    body = sql[sql.index("(") : sql.index(");")]
    names = re.findall(r"^\s{4}(\w+) (?:text|timestamptz)\b", body, re.MULTILINE)
    assert names == COLUMNS
    assert re.findall(r"constraint (\w+) ", body) == CONSTRAINTS
    assert "source text not null" in body
    assert "kind text not null" in body
    assert "source_id text not null" in body
    assert "created_at timestamptz not null default now()" in body


def test_the_unique_key_is_source_kind_and_source_id() -> None:
    assert "constraint source_mappings_pkey primary key (source, kind, source_id)" in code()


def test_kind_allows_match_and_team_and_source_allows_the_three_sources() -> None:
    sql = code()
    assert "check (kind in ('match', 'team'))" in " ".join(sql.split())
    flat = " ".join(sql.split())
    assert "check ( source in ('flashscore', 'rubiscore', 'scores365') )" in flat


def test_exactly_the_column_of_the_kind_must_be_set() -> None:
    flat = " ".join(code().split())
    expected = (
        "check ( (kind = 'match' and match_id is not null and team_id is null) "
        "or (kind = 'team' and team_id is not null and match_id is null) )"
    )
    assert expected in flat
    assert "match_id text references public.matches (id)" in flat
    assert "team_id text references public.teams (id)" in flat
