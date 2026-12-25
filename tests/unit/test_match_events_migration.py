"""The `match_events` migration (A14c step 1). Static checks only: no database is reached.

The committed file is `supabase/migrations/20261219120000_create_match_events.sql`. These tests
read its text and compare it with the real A02 enums and the real A14 key function. Whether
PostgreSQL accepts the file and the database rejects bad rows is checked by
`tests/integration/test_match_events_integration.py`.

The comments of the file may name Supabase or the roles, so the text checks run on the SQL with
every `--` comment removed. All event values in this file are MADE UP, except where a test
says it reads the real samples.
"""

import hashlib
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fanfeed.db.migrate import FILE_NAME, compute_checksum, discover_migrations, plan_migrations
from fanfeed.domain.enums import CardColour, EventStatus, EventType, Source
from fanfeed.sources.records import GoalRecord
from fanfeed.validate.event_identity import event_dedupe_key
from fanfeed.validate.event_update_types import MatchContext

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "supabase" / "migrations"
NEW_NAME = "20261219120000_create_match_events.sql"
NEW_PATH = MIGRATIONS / NEW_NAME
EARLIER = (
    "20261128120000_create_core_tables.sql",
    "20261205120000_seed_teams_and_aliases.sql",
    "20261205150000_create_source_mappings.sql",
)
# SHA-256 of the three earlier migrations as they were in build 42. They must never change.
EARLIER_SHA256 = {
    EARLIER[0]: "469f78ba9b007b9b7f425ecf2d4ebad54c75d97cf7629f69f1bfa9999f136919",
    EARLIER[1]: "5e1ce90e8df7302482d14fde0d7c0429d2fe0f2aaad07493607719cd63d6c47d",
    EARLIER[2]: "f85ffbcc9f0e3b1722ee10434f7ec362a15f13edb147bc14bfa0afbe6aae70b1",
}
# Migrations added after this one (A14a). Their own tests are in test_match_lineups_migration.py.
LATER = (
    "20261221120000_create_match_lineups.sql",
    "20261224120000_seed_scores365_team_aliases.sql",  # A18 step 3
    "20261225120000_add_source_mappings_match_unique_index.sql",  # A18a step 3
)
COLUMNS = [
    ("id", "text"),
    ("match_id", "text"),
    ("type", "text"),
    ("minute", "integer"),
    ("added_time", "integer"),
    ("team_id", "text"),
    ("player_name", "text"),
    ("assist_player_name", "text"),
    ("colour", "text"),
    ("player_on_name", "text"),
    ("player_off_name", "text"),
    ("status", "text"),
    ("voided_at", "timestamptz"),
    ("source", "text"),
    ("dedupe_key", "text"),
    ("source_event_id", "text"),
    ("raw_kind", "text"),
    ("created_at", "timestamptz"),
    ("updated_at", "timestamptz"),
]
CONSTRAINTS = [
    "match_events_id_not_blank",
    "match_events_match_key_unique",
    "match_events_type_valid",
    "match_events_status_valid",
    "match_events_source_valid",
    "match_events_colour_valid",
    "match_events_minute_not_negative",
    "match_events_added_time_positive",
    "match_events_voided_at_matches_status",
    "match_events_dedupe_key_clean",
    "match_events_text_clean",
    "match_events_player_by_type",
    "match_events_assist_only_goal",
    "match_events_colour_by_type",
    "match_events_player_on_by_type",
    "match_events_player_off_by_type",
    "match_events_assist_not_scorer",
    "match_events_players_differ",
]


def code() -> str:
    """The SQL of the new migration with every `--` comment removed, in lower case."""
    text = NEW_PATH.read_text(encoding="utf-8")
    return "\n".join(line.split("--", 1)[0] for line in text.splitlines()).lower()


def flat() -> str:
    return " ".join(code().split())


def statements() -> list[str]:
    return [" ".join(part.split()) for part in code().split(";") if part.strip()]


def table_body() -> str:
    sql = code()
    return sql[sql.index("(") : sql.index("\n);")]


def check_values(constraint: str) -> list[str]:
    """The quoted values of `check (<column> in (...))` for a named constraint."""
    match = re.search(rf"constraint {constraint} check \((.*?)\),?\n", code())
    assert match is not None, constraint
    return re.findall(r"'([^']*)'", match.group(1))


# ---- the file itself -------------------------------------------------------------------------


def test_the_file_is_utf8_without_bom_with_lf_only_and_one_final_newline() -> None:
    data = NEW_PATH.read_bytes()
    assert not data.startswith(b"\xef\xbb\xbf")
    data.decode("utf-8")
    assert b"\r" not in data
    assert data.endswith(b"\n")
    assert not data.endswith(b"\n\n")


def test_git_keeps_the_file_byte_exact() -> None:
    attributes = (MIGRATIONS / ".gitattributes").read_text(encoding="utf-8")
    assert f"{NEW_NAME} -text" in attributes.splitlines()
    for name in EARLIER[1:]:
        assert f"{name} -text" in attributes.splitlines()


def test_the_comment_block_at_the_top_says_what_the_table_is() -> None:
    lines = NEW_PATH.read_text(encoding="utf-8").splitlines()
    top = []
    for line in lines:
        if not line.startswith("--"):
            break
        top.append(line.lower())
    text = " ".join(top)
    assert "match_events" in text
    assert "never deleted" in text
    assert "voided" in text
    assert "no policy" in text
    assert "b09" in text


# ---- file name, order, checksums -------------------------------------------------------------


def test_the_file_name_follows_the_numbering_and_only_a_later_migration_follows_it() -> None:
    assert FILE_NAME.match(NEW_NAME) is not None
    names = sorted(path.name for path in MIGRATIONS.glob("*.sql"))
    assert names == [*EARLIER, NEW_NAME, *LATER]
    assert NEW_NAME.split("_", 1)[0] > EARLIER[-1].split("_", 1)[0]


def test_the_runner_lists_the_new_file_after_the_earlier_ones_with_its_checksum() -> None:
    found = discover_migrations(MIGRATIONS)
    assert [migration.path.name for migration in found] == [*EARLIER, NEW_NAME, *LATER]
    assert found[3].name == "create_match_events"
    assert found[3].version == NEW_NAME.split("_", 1)[0]
    assert found[3].checksum == compute_checksum(NEW_PATH.read_bytes())
    versions = [migration.version for migration in found]
    assert versions == sorted(set(versions))


def test_the_runner_plans_only_the_new_file_when_the_earlier_three_are_applied() -> None:
    found = discover_migrations(MIGRATIONS)
    applied = {migration.version: migration.checksum for migration in found[:3]}
    assert plan_migrations(found, {}) == found
    assert plan_migrations(found, applied) == found[3:]
    applied.update({m.version: m.checksum for m in found[3:]})
    assert plan_migrations(found, applied) == []


def test_the_earlier_files_are_unchanged() -> None:
    for name, expected in EARLIER_SHA256.items():
        digest = hashlib.sha256((MIGRATIONS / name).read_bytes()).hexdigest()
        assert digest == expected, name


# ---- what the SQL does -----------------------------------------------------------------------


def test_the_file_creates_one_table_two_indexes_and_enables_row_level_security() -> None:
    kinds = [statement.split(" (")[0] for statement in statements()]
    assert kinds == [
        "create table if not exists public.match_events",
        "create index if not exists match_events_match_order_idx on public.match_events",
        "create index if not exists match_events_match_source_idx on public.match_events",
        "alter table public.match_events enable row level security",
    ]


def test_every_statement_is_safe_to_run_twice_and_nothing_deletes() -> None:
    for statement in statements():
        if statement.startswith("create "):
            assert " if not exists " in statement, statement
        else:
            assert statement == "alter table public.match_events enable row level security"
    sql = code()
    for word in (
        "drop ",
        "create or replace",
        "truncate",
        "delete ",
        "update ",
        "insert ",
        "on delete cascade",
        "cascade",
    ):
        assert word not in sql, word
    assert not re.search(r"^\s*(begin|commit|rollback)\b", sql, re.MULTILINE)


def test_row_level_security_is_enabled_and_no_policy_is_created() -> None:
    sql = code()
    assert "alter table public.match_events enable row level security" in sql
    for word in ("create policy", "alter policy", "grant ", "revoke ", "force row level"):
        assert word not in sql, word


def test_no_supabase_only_role_function_or_extension_is_used() -> None:
    sql = code()
    for word in ("auth.", "anon", "authenticated", "service_role", "supabase_", "realtime"):
        assert word not in sql, word
    for word in ("create extension", "create schema", "create type", "create function"):
        assert word not in sql, word
    # The one function is built into PostgreSQL 13 and later.
    assert re.findall(r"\b(gen_random_uuid)\(", sql) == ["gen_random_uuid"]


def test_the_earlier_tables_are_not_changed_only_referenced() -> None:
    sql = code()
    assert re.findall(r"create table (?:if not exists )?([\w.]+)", sql) == ["public.match_events"]
    assert re.findall(r"alter table ([\w.]+)", sql) == ["public.match_events"]
    assert re.findall(r"create index (?:if not exists )?\w+\s+on ([\w.]+)", sql) == [
        "public.match_events",
        "public.match_events",
    ]
    assert re.findall(r"references ([\w.]+) \(", sql) == ["public.matches", "public.teams"]
    for table in ("leagues", "team_aliases", "source_mappings"):
        assert f"public.{table}" not in sql


def test_the_table_has_the_expected_columns_in_order_with_their_types() -> None:
    names = re.findall(r"^\s{4}(\w+) (text|integer|timestamptz)\b", table_body(), re.MULTILINE)
    assert names == COLUMNS


def test_the_required_columns_are_not_null_and_the_optional_ones_are_nullable() -> None:
    body = table_body()
    required = (
        "match_id",
        "type",
        "minute",
        "team_id",
        "status",
        "source",
        "dedupe_key",
        "created_at",
        "updated_at",
    )
    optional = (
        "added_time",
        "player_name",
        "assist_player_name",
        "colour",
        "player_on_name",
        "player_off_name",
        "voided_at",
        "source_event_id",
        "raw_kind",
    )
    for name in required:
        assert re.search(rf"^\s{{4}}{name} \w+ (?:references [\w.]+ \(id\) )?not null", body, re.M)
    for name in optional:
        line = re.search(rf"^\s{{4}}{name} \w+(.*)$", body, re.MULTILINE)
        assert line is not None, name
        assert "not null" not in line.group(1), name
    assert "id text primary key default gen_random_uuid()::text" in body
    assert "status text not null default 'valid'" in body
    assert "created_at timestamptz not null default now()" in body
    # `updated_at` is set by the application, only when the content changes.
    assert "updated_at timestamptz not null," in body
    assert "updated_at timestamptz not null default" not in body


def test_every_constraint_is_named_and_the_list_is_exact() -> None:
    assert re.findall(r"constraint (\w+) ", table_body()) == CONSTRAINTS
    assert len(set(CONSTRAINTS)) == len(CONSTRAINTS)
    # No unnamed check or unique clause that the tests could not point at.
    body = table_body()
    assert body.count("check (") == len([c for c in CONSTRAINTS if "unique" not in c])
    assert body.count("unique (") == 1


def test_the_unique_key_is_the_match_and_the_dedupe_key() -> None:
    assert "constraint match_events_match_key_unique unique (match_id, dedupe_key)" in flat()


def test_the_enums_of_a02_and_the_checks_hold_the_same_values() -> None:
    assert check_values("match_events_type_valid") == [kind.value for kind in EventType]
    assert check_values("match_events_status_valid") == [status.value for status in EventStatus]
    assert check_values("match_events_source_valid") == [source.value for source in Source]
    assert check_values("match_events_colour_valid") == [colour.value for colour in CardColour]


def test_the_minute_and_added_time_rules_are_the_a02_field_rules() -> None:
    # A02: `minute: int = Field(ge=0)` and `added_time: int | None = Field(default=None, ge=1)`.
    flat_sql = flat()
    assert "check (minute >= 0)" in flat_sql
    assert "check (added_time is null or added_time >= 1)" in flat_sql


@pytest.mark.parametrize(
    ("constraint", "text"),
    [
        # status and voided_at agree (A14: void sets voided_at, reinstate clears it)
        ("match_events_voided_at_matches_status", "(status = 'voided') = (voided_at is not null)"),
        # A02 per-kind rules: the player is for a goal and a card, never for a substitution
        ("match_events_player_by_type", "(type = 'substitution') = (player_name is null)"),
        # only a goal has an assist
        ("match_events_assist_only_goal", "assist_player_name is null or type = 'goal'"),
        # only a card has a colour, and a card always has one
        ("match_events_colour_by_type", "(type = 'card') = (colour is not null)"),
        # a substitution has a player on and a player off, and only a substitution
        (
            "match_events_player_on_by_type",
            "(type = 'substitution') = (player_on_name is not null)",
        ),
        (
            "match_events_player_off_by_type",
            "(type = 'substitution') = (player_off_name is not null)",
        ),
        # a player cannot assist their own goal; a substitution has two different players
        (
            "match_events_assist_not_scorer",
            "assist_player_name is null or lower(assist_player_name) <> lower(player_name)",
        ),
        (
            "match_events_players_differ",
            "player_on_name is null or lower(player_on_name) <> lower(player_off_name)",
        ),
    ],
)
def test_each_a02_rule_is_mirrored_by_its_named_check(constraint: str, text: str) -> None:
    pattern = rf"constraint {constraint} check \( ?{re.escape(text)} ?\)"
    assert re.search(pattern, flat()), constraint


def test_the_text_columns_are_stored_trimmed_and_never_blank() -> None:
    flat_sql = flat()
    for column in (
        "player_name",
        "assist_player_name",
        "player_on_name",
        "player_off_name",
        "source_event_id",
        "raw_kind",
    ):
        assert f"btrim({column}) <> '' and {column} = btrim({column})" in flat_sql, column
    assert "btrim(dedupe_key) <> '' and dedupe_key = btrim(dedupe_key)" in flat_sql


def test_the_indexes_serve_the_two_reads() -> None:
    flat_sql = flat()
    assert (
        "create index if not exists match_events_match_order_idx on public.match_events "
        "(match_id, minute, added_time nulls first, id)"
    ) in flat_sql
    assert (
        "create index if not exists match_events_match_source_idx on public.match_events "
        "(match_id, source)"
    ) in flat_sql


def test_the_foreign_keys_have_no_cascade_so_a_match_or_team_with_events_cannot_vanish() -> None:
    flat_sql = flat()
    assert "match_id text not null references public.matches (id)," in flat_sql
    assert "team_id text not null references public.teams (id)," in flat_sql
    assert "on delete" not in flat_sql
    assert "on update" not in flat_sql


# ---- the A14 key fits the column -------------------------------------------------------------


def test_an_a14_key_fits_the_dedupe_key_column_and_its_check() -> None:
    """The A02 field rule is 'not empty after trimming'. An A14 key is 67 characters, `v1:` and
    64 hex digits, with no spaces. The column is plain `text`, so there is no length limit."""
    context = MatchContext("made-up-match", "t-a", "t-b", "Made Up Home", "Made Up Away")
    record = GoalRecord(
        source=Source.FLASHSCORE,
        fetched_at=datetime(2026, 12, 19, 10, 0, tzinfo=UTC),
        match_id="made-up-source-match",
        minute=6,
        team_name="Made Up Home",
        player_name="Made Up Player",
        source_event_id="madeUp01",
    )
    key = event_dedupe_key(context, record)
    assert re.fullmatch(r"v1:[0-9a-f]{64}", key)
    assert len(key) == 67
    assert key == key.strip()
    assert "dedupe_key text not null," in table_body()
    assert "varchar" not in code()
    assert "char(" not in code()
