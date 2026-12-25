"""The `match_lineups` migration (A14a). Static checks only: no database is reached.

The committed file is `supabase/migrations/20261221120000_create_match_lineups.sql`. Whether
PostgreSQL accepts it, applies it twice and rejects bad rows is checked by
`tests/integration/test_match_lineups_integration.py`. The text checks run on the SQL with every
`--` comment removed.
"""

import re
from pathlib import Path

from fanfeed.db.migrate import FILE_NAME, compute_checksum, discover_migrations
from fanfeed.domain.enums import LineupRole, Source

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "supabase" / "migrations"
NAME = "20261221120000_create_match_lineups.sql"
PATH = MIGRATIONS / NAME
EVENTS_NAME = "20261219120000_create_match_events.sql"
# Added after this one (A18 step 3). Its own tests: test_matching_scores365_alias_sql.py.
LATER_NAME = "20261224120000_seed_scores365_team_aliases.sql"
# And after that one (A18a step 3): test_source_mappings_link_index_migration.py.
INDEX_NAME = "20261225120000_add_source_mappings_match_unique_index.sql"
# SHA-256 of the events migration as it was in build 47. A14a must not change it.
EVENTS_SHA256 = "5026ca4c33364d252b4a098e88a10bb34ed0948b6a429f467ce913e4304d193b"
COLUMNS = {
    "id": "text",
    "match_id": "text",
    "team_id": "text",
    "player_name": "text",
    "lineup_key": "text",
    "source_player_id": "text",
    "role": "text",
    "shirt_number": "smallint",
    "position": "text",
    "source": "text",
    "created_at": "timestamptz",
    "updated_at": "timestamptz",
}
CONSTRAINTS = [
    "match_lineups_id_not_blank",
    "match_lineups_entry_unique",
    "match_lineups_role_valid",
    "match_lineups_source_valid",
    "match_lineups_shirt_number_range",
    "match_lineups_player_name_clean",
    "match_lineups_lineup_key_clean",
    "match_lineups_source_player_id_clean",
    "match_lineups_position_clean",
]


def code() -> str:
    text = PATH.read_text(encoding="utf-8")
    return "\n".join(line.split("--", 1)[0] for line in text.splitlines()).lower()


def flat() -> str:
    return " ".join(code().split())


def test_the_file_is_clean_bytes_and_git_keeps_it_exact() -> None:
    data = PATH.read_bytes()
    assert not data.startswith(b"\xef\xbb\xbf") and b"\r" not in data
    data.decode("utf-8")
    assert data.endswith(b"\n") and not data.endswith(b"\n\n")
    lines = (MIGRATIONS / ".gitattributes").read_text(encoding="utf-8").splitlines()
    assert f"{NAME} -text" in lines


def test_the_name_follows_the_numbering_and_only_a_later_migration_follows_it() -> None:
    assert FILE_NAME.match(NAME) is not None
    found = discover_migrations(MIGRATIONS)
    assert [m.path.name for m in found[-3:]] == [NAME, LATER_NAME, INDEX_NAME]
    assert found[-3].name == "create_match_lineups"
    assert found[-3].checksum == compute_checksum(PATH.read_bytes())
    assert [m.path.name for m in found] == sorted(m.path.name for m in found)


def test_the_earlier_events_migration_is_unchanged() -> None:
    import hashlib

    assert hashlib.sha256((MIGRATIONS / EVENTS_NAME).read_bytes()).hexdigest() == EVENTS_SHA256


def test_the_top_comment_says_what_the_table_is() -> None:
    top = []
    for line in PATH.read_text(encoding="utf-8").splitlines():
        if not line.startswith("--"):
            break
        top.append(line.lower())
    text = " ".join(top)
    for word in (
        "match_lineups",
        "snapshot",
        "predicted",
        "no policy",
        "b09",
        "b10",
        "only removal",
    ):
        assert word in text, word


def test_it_changes_no_other_table_and_has_no_destructive_statement() -> None:
    sql = flat()
    assert re.findall(r"create table if not exists (\S+)", sql) == ["public.match_lineups"]
    assert not re.search(r"\b(drop|truncate|delete|insert|update|grant|revoke|create role)\b", sql)
    assert "alter table public.match_lineups enable row level security" in sql
    assert len(re.findall(r"\balter table\b", sql)) == 1
    for other in ("matches", "teams", "match_events", "source_mappings", "leagues"):
        assert f"alter table public.{other}" not in sql


def test_plain_postgresql_only() -> None:
    sql = flat()
    for word in ("supabase", "auth.", "authenticated", "anon", "service_role", "pg_net", "vault"):
        assert word not in sql, word
    assert "begin;" not in sql and "commit;" not in sql
    assert "gen_random_uuid()::text" in sql


def test_every_statement_can_run_twice() -> None:
    sql = code()
    assert "create table if not exists" in sql
    assert len(re.findall(r"create (?:unique )?index", sql)) == len(
        re.findall(r"create (?:unique )?index if not exists", sql)
    )
    assert "create table public" not in sql


def test_the_columns_and_types_are_exactly_the_documented_ones() -> None:
    sql = code()
    body = sql[sql.index("(") : sql.index("\n);")]
    found = {}
    for line in body.splitlines():
        m = re.match(r"\s{4}(\w+) (text|smallint|timestamptz)\b", line)
        if m and not line.strip().startswith("constraint"):
            found[m.group(1)] = m.group(2)
    assert found == COLUMNS


def test_not_null_defaults_and_foreign_keys() -> None:
    sql = flat()
    assert "id text primary key default gen_random_uuid()::text" in sql
    assert "match_id text not null references public.matches (id)" in sql
    assert "team_id text not null references public.teams (id)" in sql
    for column in ("player_name", "lineup_key", "role", "source"):
        assert f"{column} text not null" in sql
    for column in ("source_player_id text,", "shirt_number smallint,", "position text,"):
        assert column in sql
    assert "created_at timestamptz not null default now()" in sql
    # `updated_at` has no default: only the application sets it, and only on a content change.
    assert "updated_at timestamptz not null," in sql


def test_the_named_constraints_are_present() -> None:
    sql = code()
    for name in CONSTRAINTS:
        assert f"constraint {name} " in sql, name
    assert "unique (match_id, source, team_id, lineup_key)" in flat()


def test_the_checks_use_the_real_enum_values() -> None:
    sql = code()
    roles = re.search(r"constraint match_lineups_role_valid check \((.*?)\),?\n", sql)
    assert roles is not None
    assert re.findall(r"'([^']*)'", roles.group(1)) == [
        LineupRole.STARTER.value,
        LineupRole.BENCH.value,
    ]
    sources = re.search(r"constraint match_lineups_source_valid check \((.*?)\)\s*\)", sql, re.S)
    assert sources is not None
    assert set(re.findall(r"'([^']*)'", sources.group(1))) == {s.value for s in Source}
    assert "shirt_number between 0 and 99" in flat()


def test_the_partial_unique_index_and_the_read_indexes() -> None:
    sql = flat()
    assert (
        "create unique index if not exists match_lineups_shirt_number_unique "
        "on public.match_lineups (match_id, source, team_id, shirt_number) "
        "where shirt_number is not null;" in sql
    )
    assert "on public.match_lineups (match_id, source);" in sql
    assert re.search(r"on public\.match_lineups \(match_id, team_id, role desc", sql)


def test_row_level_security_is_on_and_there_is_no_policy() -> None:
    sql = code()
    assert "enable row level security" in sql
    assert "create policy" not in sql and "force row level security" not in sql
