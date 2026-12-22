"""The `match_lineups` migration (A14a step 1). Static checks only: no database is reached.

What PostgreSQL really accepts and rejects is checked by
`tests/integration/test_match_lineups_integration.py`. The text checks run on the SQL with every
`--` comment removed.
"""

import re
from pathlib import Path

from fanfeed.db.migrate import FILE_NAME, compute_checksum, discover_migrations, plan_migrations
from fanfeed.domain.enums import LineupRole, Source

MIGRATIONS = Path(__file__).resolve().parents[2] / "supabase" / "migrations"
NEW_NAME = "20261221120000_create_match_lineups.sql"
NEW_PATH = MIGRATIONS / NEW_NAME


def code() -> str:
    text = NEW_PATH.read_text(encoding="utf-8")
    return "\n".join(line.split("--", 1)[0] for line in text.splitlines()).lower()


def flat() -> str:
    return " ".join(code().split())


def statements() -> list[str]:
    return [" ".join(part.split()) for part in code().split(";") if part.strip()]


def test_the_file_is_utf8_lf_only_and_git_keeps_it_byte_exact() -> None:
    data = NEW_PATH.read_bytes()
    assert not data.startswith(b"\xef\xbb\xbf")
    data.decode("utf-8")
    assert b"\r" not in data
    assert data.endswith(b"\n") and not data.endswith(b"\n\n")
    attributes = (MIGRATIONS / ".gitattributes").read_text(encoding="utf-8")
    assert f"{NEW_NAME} -text" in attributes.splitlines()


def test_the_number_and_name_follow_the_sequence() -> None:
    assert FILE_NAME.match(NEW_NAME) is not None
    found = discover_migrations(MIGRATIONS)
    assert len(found) == 5
    assert found[-1].path.name == NEW_NAME
    assert found[-1].name == "create_match_lineups"
    assert found[-1].checksum == compute_checksum(NEW_PATH.read_bytes())
    applied = {migration.version: migration.checksum for migration in found[:-1]}
    assert plan_migrations(found, applied) == [found[-1]]


def test_the_statements_are_one_table_three_indexes_and_row_level_security() -> None:
    assert [statement.split(" (")[0] for statement in statements()] == [
        "create table if not exists public.match_lineups",
        "create unique index if not exists match_lineups_shirt_number_unique "
        "on public.match_lineups",
        "create index if not exists match_lineups_match_idx on public.match_lineups",
        "create index if not exists match_lineups_match_source_idx on public.match_lineups",
        "alter table public.match_lineups enable row level security",
    ]


def test_no_policy_no_supabase_role_and_nothing_destructive() -> None:
    sql = code()
    for word in (
        "policy",
        "grant ",
        "revoke ",
        "auth.",
        "anon",
        "authenticated",
        "service_role",
        "realtime",
        "create extension",
        "drop ",
        "delete ",
        "update ",
        "insert ",
        "truncate",
        "cascade",
    ):
        assert word not in sql, word


def test_the_columns_and_their_types() -> None:
    body = code()[code().index("(") : code().index("\n);")]
    columns = re.findall(r"^\s{4}(\w+) (text|smallint|timestamptz)\b", body, re.MULTILINE)
    assert columns == [
        ("id", "text"),
        ("match_id", "text"),
        ("team_id", "text"),
        ("player_name", "text"),
        ("lineup_key", "text"),
        ("source_player_id", "text"),
        ("role", "text"),
        ("shirt_number", "smallint"),
        ("position", "text"),
        ("source", "text"),
        ("created_at", "timestamptz"),
        ("updated_at", "timestamptz"),
    ]
    assert "updated_at timestamptz not null," in body


def test_the_checks_unique_constraint_foreign_keys_and_partial_index() -> None:
    sql = flat()
    roles = ", ".join(f"'{role.value}'" for role in LineupRole)
    sources = ", ".join(f"'{source.value}'" for source in Source)
    assert f"constraint match_lineups_role_valid check (role in ({roles}))" in sql
    assert f"constraint match_lineups_source_valid check (source in ({sources}))" in sql
    assert "shirt_number is null or shirt_number between 0 and 99" in sql
    assert (
        "constraint match_lineups_player_unique unique (match_id, source, team_id, lineup_key)"
    ) in sql
    assert "match_id text not null references public.matches (id)," in sql
    assert "team_id text not null references public.teams (id)," in sql
    assert (
        "on public.match_lineups (match_id, source, team_id, shirt_number) "
        "where shirt_number is not null"
    ) in sql
