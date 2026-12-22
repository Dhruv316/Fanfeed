"""The `match_lineups` table against a real PostgreSQL (A14a step 1).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Each test starts from an empty database
to which ALL real migrations were applied TWICE. Teams, matches and hand-built rows are MADE UP.
One test builds rows from the REAL official Flashscore lineup of Arsenal v Manchester United
(all 40 entries), filed under a made-up match and made-up teams.
"""

import hashlib
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, LiteralString

import psycopg
import psycopg.errors
import pytest

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.lineups_parser import parse_lineups
from fanfeed.validate.lineup_identity import lineup_keys

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "tests" / "fixtures" / "flashscore" / "lineups_not_started_20261220-153544.json"
MIGRATION = ROOT / "supabase" / "migrations" / "20261221120000_create_match_lineups.sql"
UPDATED = datetime(2030, 1, 1, 10, 0, tzinfo=UTC)
Conn = psycopg.Connection[Any]


@pytest.fixture(scope="module", autouse=True)
def samples_stay_unchanged() -> Iterator[None]:
    fixtures = ROOT / "tests" / "fixtures"

    def hashes() -> dict[str, str]:
        return {
            path.as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(fixtures.rglob("*"))
            if path.is_file()
        }

    before = hashes()
    yield
    assert hashes() == before


@pytest.fixture
def base(migrated_twice: Conn) -> Conn:
    """MADE UP teams t-a and t-b and matches m-1 and m-2."""
    conn = migrated_twice
    conn.execute("INSERT INTO public.teams (id, name) VALUES ('t-a', 'Made Up A'), ('t-b', 'B')")
    for match_id, kickoff in (("m-1", "2030-01-01T15:00:00Z"), ("m-2", "2030-01-08T15:00:00Z")):
        conn.execute(
            "INSERT INTO public.matches (id, league_id, kickoff, home_team_id, away_team_id, "
            "status, source, updated_at) VALUES "
            "(%s, 'premier-league', %s, 't-a', 't-b', 'not_started', 'flashscore', %s)",
            (match_id, kickoff, UPDATED),
        )
    return conn


def row(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "match_id": "m-1",
        "team_id": "t-a",
        "player_name": "Made Up A.",
        "lineup_key": "v1:id:madeUp01",
        "source_player_id": "madeUp01",
        "role": "starter",
        "shirt_number": 7,
        "position": None,
        "source": "flashscore",
        "updated_at": UPDATED,
    }
    values.update(overrides)
    return values


def other(**overrides: Any) -> dict[str, Any]:
    """A second, different player (another key and another number)."""
    values = row(lineup_key="v1:id:madeUp02", source_player_id="madeUp02", shirt_number=8)
    values.update(overrides)
    return values


def insert(conn: Conn, values: dict[str, Any]) -> None:
    columns: LiteralString = (
        "match_id, team_id, player_name, lineup_key, source_player_id, role, shirt_number, "
        "position, source, updated_at"
    )
    conn.execute(
        f"INSERT INTO public.match_lineups ({columns}) VALUES "
        "(%(match_id)s, %(team_id)s, %(player_name)s, %(lineup_key)s, %(source_player_id)s, "
        "%(role)s, %(shirt_number)s, %(position)s, %(source)s, %(updated_at)s)",
        values,
    )


def count(conn: Conn) -> int:
    found = conn.execute("SELECT count(*) FROM public.match_lineups").fetchone()
    assert found is not None
    return int(found[0])


def test_the_columns_types_and_nullability(migrated_twice: Conn) -> None:
    found = migrated_twice.execute(
        "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = 'match_lineups' ORDER BY ordinal_position"
    ).fetchall()
    stamp = "timestamp with time zone"
    assert found == [
        ("id", "text", "NO"),
        ("match_id", "text", "NO"),
        ("team_id", "text", "NO"),
        ("player_name", "text", "NO"),
        ("lineup_key", "text", "NO"),
        ("source_player_id", "text", "YES"),
        ("role", "text", "NO"),
        ("shirt_number", "smallint", "YES"),
        ("position", "text", "YES"),
        ("source", "text", "NO"),
        ("created_at", stamp, "NO"),
        ("updated_at", stamp, "NO"),
    ]


def test_row_level_security_is_on_with_no_policy_and_the_indexes_exist(
    migrated_twice: Conn,
) -> None:
    enabled = migrated_twice.execute(
        "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.match_lineups'::regclass"
    ).fetchone()
    assert enabled == (True,)
    policies = migrated_twice.execute(
        "SELECT count(*) FROM pg_policies WHERE tablename = 'match_lineups'"
    ).fetchone()
    assert policies == (0,)
    indexes = migrated_twice.execute(
        "SELECT indexname FROM pg_indexes WHERE tablename = 'match_lineups' ORDER BY indexname"
    ).fetchall()
    assert [name for (name,) in indexes] == [
        "match_lineups_match_idx",
        "match_lineups_match_source_idx",
        "match_lineups_pkey",
        "match_lineups_player_unique",
        "match_lineups_shirt_number_unique",
    ]


def test_the_sql_itself_is_harmless_to_run_again(base: Conn) -> None:
    insert(base, row())
    text: Any = MIGRATION.read_text(encoding="utf-8")
    base.execute(text)
    base.execute(text)
    assert count(base) == 1


@pytest.mark.parametrize(
    ("second", "constraint"),
    [
        (row(shirt_number=8), "match_lineups_player_unique"),
        (other(shirt_number=7), "match_lineups_shirt_number_unique"),
        (other(role="captain"), "match_lineups_role_valid"),
        (other(source="made_up_source"), "match_lineups_source_valid"),
        (other(shirt_number=100), "match_lineups_shirt_number_range"),
        (other(shirt_number=-1), "match_lineups_shirt_number_range"),
        (other(match_id="no-such-match"), "match_lineups_match_id_fkey"),
        (other(team_id="no-such-team"), "match_lineups_team_id_fkey"),
        (other(lineup_key=" "), "match_lineups_lineup_key_clean"),
        (other(player_name=" padded "), "match_lineups_text_clean"),
        (other(source_player_id=""), "match_lineups_text_clean"),
        (other(position=""), "match_lineups_text_clean"),
    ],
    ids=[
        "duplicate-key",
        "duplicate-shirt-number",
        "unknown-role",
        "unknown-source",
        "shirt-100",
        "shirt-negative",
        "no-match",
        "no-team",
        "blank-key",
        "padded-name",
        "blank-player-id",
        "blank-position",
    ],
)
def test_the_database_rejects(base: Conn, second: dict[str, Any], constraint: str) -> None:
    insert(base, row())
    with pytest.raises(psycopg.errors.IntegrityError) as caught:
        insert(base, second)
    assert caught.value.diag.constraint_name == constraint
    assert count(base) == 1


@pytest.mark.parametrize(
    "rows",
    [
        [row(), other(role="bench")],
        [row(shirt_number=None), other(shirt_number=None)],
        [row(), row(team_id="t-b")],
        [row(), row(match_id="m-2")],
        [row(), row(source="scores365")],
        [row(shirt_number=0), other(shirt_number=99)],
    ],
    ids=[
        "starter-and-bench",
        "two-without-number",
        "same-number-two-teams",
        "same-key-two-matches",
        "same-player-two-sources",
        "shirt-bounds",
    ],
)
def test_the_database_accepts(base: Conn, rows: list[dict[str, Any]]) -> None:
    for values in rows:
        insert(base, values)
    assert count(base) == len(rows)


def test_the_database_accepts_the_real_official_lineup(base: Conn) -> None:
    if not SAMPLE.is_file():
        pytest.skip(f"real sample {SAMPLE.name} is absent")
    raw = RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/sample",
        status=200,
        headers={"content-type": "application/json"},
        body=SAMPLE.read_bytes(),
        fetched_at=UPDATED,
        elapsed_ms=0,
    )
    records = parse_lineups(
        raw, match_id="byL7b0nn", home_team_name="Arsenal", away_team_name="Manchester Utd"
    ).records
    assert len(records) == 40
    teams = {"Arsenal": "t-a", "Manchester Utd": "t-b"}
    for record, key in zip(records, lineup_keys(records), strict=True):
        insert(
            base,
            row(
                team_id=teams[record.team_name],
                player_name=record.player_name,
                lineup_key=key,
                source_player_id=record.source_player_id,
                role=record.role.value,
                shirt_number=record.shirt_number,
                position=record.position,
            ),
        )
    found = base.execute(
        "SELECT team_id, role, count(*) FROM public.match_lineups GROUP BY 1, 2 ORDER BY 1, 2"
    ).fetchall()
    assert found == [
        ("t-a", "bench", 9),
        ("t-a", "starter", 11),
        ("t-b", "bench", 9),
        ("t-b", "starter", 11),
    ]
