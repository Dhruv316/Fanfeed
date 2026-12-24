"""Repository functions and the pool against a real PostgreSQL.

All names, ids and scores are MADE UP for a schema test.
"""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, LiteralString

import psycopg
import pytest

from fanfeed.db.pool import Database
from fanfeed.db.repositories import (
    AliasConflictError,
    WriteOutcome,
    add_team_alias,
    find_team_by_alias,
    get_league,
    get_match,
    get_team,
    upsert_league,
    upsert_match,
    upsert_team,
)
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import DatabaseConstraintError
from fanfeed.domain.models import League, Match, Team
from fanfeed.monitoring import DatabaseHealthChecker

Runner = Callable[[Callable[[Database], Awaitable[None]]], None]
Conn = psycopg.Connection[Any]

KICKOFF = datetime(2030, 1, 1, 15, 0, tzinfo=UTC)
SEEN = datetime(2030, 1, 1, 10, 0, tzinfo=UTC)
# The seed migration (A08) puts 40 real teams, with one alias each, into every migrated database.
SEEDED_TEAMS = 40
# A18 step 3 adds one 365Scores alias per team.
SEEDED_ALIASES = 80


def make_match(**overrides: Any) -> Match:
    values: dict[str, Any] = {
        "id": "m-1",
        "league_id": "premier-league",
        "kickoff": KICKOFF,
        "home_team_id": "t-a",
        "away_team_id": "t-b",
        "status": MatchStatus.NOT_STARTED,
        "minute": None,
        "added_time": None,
        "home_score": None,
        "away_score": None,
        "source": Source.FLASHSCORE,
        "updated_at": SEEN,
    }
    values.update(overrides)
    return Match(**values)


async def seed_teams(db: Database) -> None:
    async with db.connection() as conn:
        await upsert_team(conn, Team(id="t-a", name="Made Up A"))
        await upsert_team(conn, Team(id="t-b", name="Made Up B"))


def lit(text: str) -> LiteralString:
    """Table names below are fixed strings of this file, so this is safe for a test."""
    return text


def xmin(conn: Conn, table: str, row_id: str) -> str:
    query = lit(f"SELECT xmin::text FROM public.{table} WHERE id = %s")
    row = conn.execute(query, (row_id,)).fetchone()
    assert row is not None
    return str(row[0])


def count(conn: Conn, table: str) -> int:
    row = conn.execute(lit(f"SELECT count(*) FROM public.{table}")).fetchone()
    assert row is not None
    return int(row[0])


def test_upserting_the_same_match_twice_leaves_one_row_and_writes_once(
    migrated: Conn, run_with_db: Runner
) -> None:
    outcomes: list[WriteOutcome] = []
    versions: list[str] = []

    async def scenario(db: Database) -> None:
        await seed_teams(db)
        for _ in range(2):
            async with db.connection() as conn:
                outcomes.append(await upsert_match(conn, make_match()))
            versions.append(xmin(migrated, "matches", "m-1"))

    run_with_db(scenario)
    assert outcomes == [WriteOutcome.INSERTED, WriteOutcome.UNCHANGED]
    assert versions[0] == versions[1], "an unchanged upsert must not write a new row version"
    assert count(migrated, "matches") == 1


def test_a_new_updated_at_or_source_alone_is_not_a_content_change(
    migrated: Conn, run_with_db: Runner
) -> None:
    results: list[tuple[WriteOutcome, str]] = []

    async def scenario(db: Database) -> None:
        await seed_teams(db)
        async with db.connection() as conn:
            await upsert_match(conn, make_match())
        before = xmin(migrated, "matches", "m-1")
        for changed in (
            make_match(updated_at=SEEN + timedelta(minutes=5)),
            make_match(source=Source.SCORES365),
            make_match(source=Source.SCORES365, updated_at=SEEN + timedelta(hours=1)),
        ):
            async with db.connection() as conn:
                outcome = await upsert_match(conn, changed)
            results.append((outcome, before))
            assert xmin(migrated, "matches", "m-1") == before
        async with db.connection() as conn:
            stored = await get_match(conn, "m-1")
        assert stored is not None
        assert stored.updated_at == SEEN
        assert stored.source is Source.FLASHSCORE

    run_with_db(scenario)
    assert [outcome for outcome, _ in results] == [WriteOutcome.UNCHANGED] * 3


def test_a_real_change_updates_the_row_with_its_new_source_and_time(
    migrated: Conn, run_with_db: Runner
) -> None:
    later = SEEN + timedelta(hours=5)

    async def scenario(db: Database) -> None:
        await seed_teams(db)
        async with db.connection() as conn:
            await upsert_match(conn, make_match())
        before = xmin(migrated, "matches", "m-1")
        live = make_match(
            status=MatchStatus.LIVE,
            minute=12,
            home_score=1,
            away_score=0,
            source=Source.SCORES365,
            updated_at=later,
        )
        async with db.connection() as conn:
            assert await upsert_match(conn, live) is WriteOutcome.UPDATED
        assert xmin(migrated, "matches", "m-1") != before
        async with db.connection() as conn:
            assert await get_match(conn, "m-1") == live
            # the same data again, and a tiny minute change that IS content
            assert await upsert_match(conn, live) is WriteOutcome.UNCHANGED
            assert await upsert_match(conn, live.model_copy(update={"minute": 13})) is (
                WriteOutcome.UPDATED
            )

    run_with_db(scenario)
    assert count(migrated, "matches") == 1


def test_a_rescheduled_match_keeps_its_id_and_changes_kickoff(
    migrated: Conn, run_with_db: Runner
) -> None:
    async def scenario(db: Database) -> None:
        await seed_teams(db)
        async with db.connection() as conn:
            await upsert_match(conn, make_match())
            moved = make_match(kickoff=KICKOFF + timedelta(days=2))
            assert await upsert_match(conn, moved) is WriteOutcome.UPDATED

    run_with_db(scenario)
    assert count(migrated, "matches") == 1


def test_a_second_id_for_the_same_fixture_is_rejected(migrated: Conn, run_with_db: Runner) -> None:
    async def scenario(db: Database) -> None:
        await seed_teams(db)
        async with db.connection() as conn:
            await upsert_match(conn, make_match())
        with pytest.raises(DatabaseConstraintError) as info:
            async with db.connection() as conn:
                await upsert_match(conn, make_match(id="m-2"))
        assert info.value.constraint == "matches_natural_key"

    run_with_db(scenario)
    assert count(migrated, "matches") == 1


def test_a_match_with_an_unknown_league_is_rejected(migrated: Conn, run_with_db: Runner) -> None:
    async def scenario(db: Database) -> None:
        await seed_teams(db)
        with pytest.raises(DatabaseConstraintError):
            async with db.connection() as conn:
                await upsert_match(conn, make_match(league_id="no-such-league"))

    run_with_db(scenario)
    assert count(migrated, "matches") == 0


def test_league_and_team_upserts_are_idempotent(migrated: Conn, run_with_db: Runner) -> None:
    async def scenario(db: Database) -> None:
        async with db.connection() as conn:
            seeded = await get_league(conn, "la-liga")
            assert seeded == League(id="la-liga", name="La Liga")
            assert await get_league(conn, "nope") is None
            assert seeded is not None
            assert await upsert_league(conn, seeded) is WriteOutcome.UNCHANGED
            new_league = League(id="made-up-league", name="Made Up League")
            assert await upsert_league(conn, new_league) is WriteOutcome.INSERTED
            renamed = League(id="made-up-league", name="Made Up League 2")
            assert await upsert_league(conn, renamed) is WriteOutcome.UPDATED
            team = Team(id="t-x", name="Made Up X")
            assert await upsert_team(conn, team) is WriteOutcome.INSERTED
            assert await upsert_team(conn, team) is WriteOutcome.UNCHANGED
            assert await get_team(conn, "t-x") == team
            assert await get_team(conn, "nope") is None

    run_with_db(scenario)
    assert count(migrated, "leagues") == 3
    assert count(migrated, "teams") == SEEDED_TEAMS + 1


def test_aliases_can_be_added_looked_up_and_never_moved(
    migrated: Conn, run_with_db: Runner
) -> None:
    async def scenario(db: Database) -> None:
        await seed_teams(db)
        async with db.connection() as conn:
            assert await add_team_alias(conn, Source.FLASHSCORE, "  Made Up A FC ", "t-a") is True
            assert await add_team_alias(conn, Source.FLASHSCORE, "Made Up A FC", "t-a") is False
            found = await find_team_by_alias(conn, Source.FLASHSCORE, "Made Up A FC")
            assert found == Team(id="t-a", name="Made Up A")
            assert await find_team_by_alias(conn, Source.SCORES365, "Made Up A FC") is None
        with pytest.raises(AliasConflictError):
            async with db.connection() as conn:
                await add_team_alias(conn, Source.FLASHSCORE, "Made Up A FC", "t-b")
        with pytest.raises(DatabaseConstraintError):
            async with db.connection() as conn:
                await add_team_alias(conn, Source.FLASHSCORE, "Ghost", "no-such-team")

    run_with_db(scenario)
    assert count_aliases(migrated) == SEEDED_ALIASES + 1


def count_aliases(conn: Conn) -> int:
    row = conn.execute("SELECT count(*) FROM public.team_aliases").fetchone()
    assert row is not None
    return int(row[0])


def test_a_failed_call_rolls_back_the_whole_block(migrated: Conn, run_with_db: Runner) -> None:
    async def scenario(db: Database) -> None:
        with pytest.raises(DatabaseConstraintError):
            async with db.connection() as conn:
                await upsert_team(conn, Team(id="t-rolled-back", name="Made Up"))
                await add_team_alias(conn, Source.FLASHSCORE, "Ghost", "no-such-team")

    run_with_db(scenario)
    assert count(migrated, "teams") == SEEDED_TEAMS


def test_the_health_probe_reports_ok_with_a_latency(migrated: Conn, run_with_db: Runner) -> None:
    async def scenario(db: Database) -> None:
        health = await DatabaseHealthChecker(db.probe).check()
        assert health.status == "ok"
        assert health.latency_ms is not None
        assert health.latency_ms >= 0

    run_with_db(scenario)
