"""Lineups storage against a real PostgreSQL (A14a): the table, the repository, the save step.

Runs only when TEST_DATABASE_URL is set (see conftest.py). Each test starts from an empty database
to which ALL real migrations were applied TWICE (the second run must apply nothing), then runs the
real rules, the real repository and the real save step through the real `Database` pool.

Two kinds of data, each marked:
- REAL: the lineup records of the samples in `tests/fixtures/flashscore` and
  `tests/fixtures/scores365` (read only, parsed by the real parsers). The Arsenal v Manchester
  Utd, Atletico v Betis and 365Scores lineups are not part of the A08 match replay, so the
  matches and teams they are stored for are MADE UP rows (internal ids `m-1`..., `t-a`, `t-b`),
  with the REAL team names in the rules' context.
- MADE UP: every late-change sequence (no real sample shows a lineup that changed before
  kickoff), built from real records, and the rows used to try the table's constraints.
A module check proves that no sample file changed.
"""

import asyncio
import hashlib
from collections.abc import Awaitable, Callable, Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import psycopg.errors
import pytest

from fanfeed.config.settings import Settings
from fanfeed.db.lineup_store import DatabaseLineupStore
from fanfeed.db.match_lineups import (
    MAX_APPLY_STATEMENTS,
    READ_QUERIES,
    LineupApplyCounts,
    LineupColumn,
    LineupColumnChange,
    LineupInsert,
    LineupRemoval,
    LineupUpdate,
    LineupWrite,
    apply_lineup_writes,
    get_stored_lineups,
)
from fanfeed.db.pool import Database
from fanfeed.domain.enums import LineupRole, MatchStatus, Source
from fanfeed.domain.errors import DatabaseConstraintError
from fanfeed.pipeline.save_lineups import (
    LineupSaveReport,
    read_stored_lineups,
    save_lineup_decisions,
)
from fanfeed.sources.parsing import LineupAvailability, ParseResult
from fanfeed.sources.records import LineupEntryRecord
from fanfeed.validate.lineup_update import decide_lineup_update
from fanfeed.validate.lineup_update_flags import LineupFlagCode
from fanfeed.validate.lineup_update_types import LineupHoldState, LineupMatchContext
from tests.unit.lineup_update_helpers import (
    FINISHED_SAMPLE,
    PREDICTED_SAMPLE,
    SCORES365_FINISHED,
    SETTINGS,
    edited,
    find,
    official,
    real_flashscore,
    real_scores365,
    replace_one,
    result_of,
    without,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
Conn = psycopg.Connection[Any]
RunDb = Callable[[Callable[[Database], Awaitable[None]]], None]

T0 = datetime(2030, 1, 1, 10, 0, tzinfo=UTC)  # MADE UP
KICKOFF = datetime(2030, 1, 1, 15, 0, tzinfo=UTC)
FLASH = Source.FLASHSCORE
STARTER, BENCH = LineupRole.STARTER, LineupRole.BENCH


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def hash_samples() -> dict[str, str]:
    return {
        path.relative_to(FIXTURES).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(FIXTURES.rglob("*"))
        if path.is_file()
    }


@pytest.fixture(scope="module", autouse=True)
def samples_stay_unchanged() -> Iterator[None]:
    if not FIXTURES.is_dir():
        pytest.skip("tests/fixtures is absent, so there are no samples to protect")
    before = hash_samples()
    yield
    assert hash_samples() == before


@pytest.fixture
def run_db(
    migrated_twice: Conn, test_database_url: str
) -> Callable[[Callable[[Database], Awaitable[None]]], None]:
    """Run an async scenario against a `Database` (pool) on a selector event loop."""

    def run(scenario: Callable[[Database], Awaitable[None]]) -> None:
        async def main() -> None:
            database = Database(Settings(database_url=test_database_url))
            await database.open()
            try:
                async with asyncio.timeout(120):
                    await scenario(database)
            finally:
                await database.close()

        asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)

    return run


@pytest.fixture
def base(migrated_twice: Conn) -> Conn:
    """MADE UP teams t-a (home), t-b (away) and twelve matches m-1 ... m-12, none started."""
    migrated_twice.execute("INSERT INTO public.teams (id, name) VALUES ('t-a', 'A'), ('t-b', 'B')")
    for number in range(1, 13):
        migrated_twice.execute(
            "INSERT INTO public.matches (id, league_id, kickoff, home_team_id, away_team_id, "
            "status, source, updated_at) VALUES "
            "(%s, 'premier-league', %s, 't-a', 't-b', 'not_started', 'flashscore', %s)",
            (f"m-{number}", KICKOFF + timedelta(days=number), T0),
        )
    return migrated_twice


def context(
    match_id: str = "m-1",
    home: str = "Arsenal",
    away: str = "Manchester Utd",
    status: MatchStatus = MatchStatus.NOT_STARTED,
) -> LineupMatchContext:
    return LineupMatchContext(match_id, status, KICKOFF, "t-a", "t-b", home, away)


def rows_of(
    conn: Conn, match_id: str | None = None
) -> dict[tuple[str, str, str, str], dict[str, Any]]:
    """Every row with its `xmin` (row version), keyed by (match, source, team, key)."""
    found = conn.execute(
        "SELECT match_id, source, team_id, lineup_key, xmin::text, to_jsonb(l) "
        "FROM public.match_lineups l WHERE %s::text IS NULL OR match_id = %s",
        (match_id, match_id),
    ).fetchall()
    return {(m, s, t, k): {**row, "xmin": xmin} for m, s, t, k, xmin, row in found}


async def poll(
    database: Database,
    parsed: ParseResult[LineupEntryRecord],
    ctx: LineupMatchContext,
    state: LineupHoldState,
    when: datetime,
) -> tuple[LineupHoldState, LineupSaveReport]:
    """One poll of one match: read, decide, save. The three lines of A14b."""
    async with database.connection() as conn:
        store = DatabaseLineupStore(conn)
        stored = await read_stored_lineups(store, parsed.source, ctx)
        decided = decide_lineup_update(
            ctx, stored, parsed, hold_state=state, now=when, settings=SETTINGS
        )
        report = await save_lineup_decisions(
            store, decided, context=ctx, source=parsed.source, now=when
        )
    return decided.hold_state, report


def entries(
    records: Sequence[LineupEntryRecord], team: str
) -> set[tuple[str | None, str, str, int | None, str | None]]:
    return {
        (r.source_player_id, r.player_name, r.role.value, r.shirt_number, r.position)
        for r in records
        if r.team_name == team
    }


# ---- the migration -----------------------------------------------------------------------------


def test_all_migrations_applied_twice_leave_the_table_with_its_constraints_and_indexes(
    base: Conn,
) -> None:
    constraints = {
        row[0]
        for row in base.execute(
            "SELECT conname FROM pg_constraint WHERE conrelid = 'public.match_lineups'::regclass"
        )
    }
    assert {
        "match_lineups_entry_unique",
        "match_lineups_role_valid",
        "match_lineups_source_valid",
        "match_lineups_shirt_number_range",
    } <= constraints
    indexes = {
        row[0]
        for row in base.execute(
            "SELECT indexname FROM pg_indexes WHERE tablename = 'match_lineups'"
        )
    }
    assert {
        "match_lineups_shirt_number_unique",
        "match_lineups_match_order_idx",
        "match_lineups_match_source_idx",
    } <= indexes
    rls = base.execute(
        "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.match_lineups'::regclass"
    ).fetchone()
    assert rls == (True,)
    policies = base.execute("SELECT count(*) FROM pg_policies WHERE tablename = 'match_lineups'")
    assert policies.fetchone() == (0,)


def test_the_database_itself_rejects_bad_rows(base: Conn) -> None:
    columns = "(match_id, team_id, player_name, lineup_key, role, shirt_number, source, updated_at)"

    def put(**o: Any) -> None:
        v: dict[str, Any] = {
            "m": "m-1", "t": "t-a", "n": "Made Up", "k": "k-1", "r": "starter", "s": 7,
            "src": "flashscore",
        }  # fmt: skip
        v.update(o)
        base.execute(
            f"INSERT INTO public.match_lineups {columns} "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, now())",
            (v["m"], v["t"], v["n"], v["k"], v["r"], v["s"], v["src"]),
        )

    put()  # a good row
    put(k="k-2", s=8)
    put(k="k-3", s=None)  # no shirt number is fine, and twice is fine
    put(k="k-4", s=None)
    put(k="k-1", src="scores365")  # the same key and shirt in another source is another row
    bad: list[tuple[type[Exception], dict[str, Any]]] = [
        (psycopg.errors.UniqueViolation, {"k": "k-1", "s": 9}),  # a duplicate key
        (psycopg.errors.UniqueViolation, {"k": "k-9", "s": 7}),  # a duplicate shirt number
        (psycopg.errors.CheckViolation, {"k": "k-9", "r": "referee"}),  # an unknown role
        (psycopg.errors.CheckViolation, {"k": "k-9", "src": "bbc"}),  # an unknown source
        (psycopg.errors.CheckViolation, {"k": "k-9", "s": 100}),  # a shirt number of 100
        (psycopg.errors.CheckViolation, {"k": "k-9", "s": -1}),
        (psycopg.errors.CheckViolation, {"k": "k-9", "n": " padded"}),
        (psycopg.errors.CheckViolation, {"k": "  "}),
        (psycopg.errors.ForeignKeyViolation, {"k": "k-9", "m": "m-none"}),  # no such match
        (psycopg.errors.ForeignKeyViolation, {"k": "k-9", "t": "t-none"}),
    ]
    for error, change in bad:
        with pytest.raises(error):
            put(**change)
    assert base.execute("SELECT count(*) FROM public.match_lineups").fetchone() == (5,)


# ---- REAL lineups through the whole path -------------------------------------------------------


def test_the_real_official_lineup_is_stored_exactly_and_the_second_save_writes_nothing(
    base: Conn, run_db: RunDb
) -> None:
    async def scenario(database: Database) -> None:
        ctx = context()
        parsed = official()
        state, first = await poll(database, parsed, ctx, LineupHoldState(), at(0))
        assert (first.received, first.inserted, first.written) == (40, 40, 40)
        stored = rows_of(base)
        assert len(stored) == 40
        # The rows equal the real entries: eleven starters per team, the bench, the right team.
        for team_id, team_name in (("t-a", "Arsenal"), ("t-b", "Manchester Utd")):
            mine = [r for k, r in stored.items() if k[2] == team_id]
            assert sum(1 for r in mine if r["role"] == "starter") == 11
            assert sum(1 for r in mine if r["role"] == "bench") == 9
            got = {
                (
                    r["source_player_id"],
                    r["player_name"],
                    r["role"],
                    r["shirt_number"],
                    r["position"],
                )
                for r in mine
            }
            assert got == entries(parsed.records, team_name)
        assert all(r["source"] == "flashscore" and r["updated_at"] == "2030-01-01T10:00:00+00:00"
                   for r in stored.values())  # fmt: skip
        # A SECOND identical save, later: nothing is written, no row gets a new version.
        _, second = await poll(database, parsed, ctx, state, at(5))
        assert (second.written, second.no_change, second.unchanged) == (0, 40, 0)
        assert rows_of(base) == stored  # same xmin, same updated_at, same everything
        # And the DATABASE side says the same when the same writes are sent again (counts).
        again = [
            LineupInsert(
                "m-1", "t-a" if r.team_name == "Arsenal" else "t-b", r.source_player_id or "",
                r.player_name, r.role, FLASH, at(9), r.shirt_number, r.position,
                r.source_player_id,
            )
            for r in parsed.records
        ]  # fmt: skip
        async with database.connection() as conn:
            counts = await apply_lineup_writes(conn, again)
        assert counts == LineupApplyCounts(unchanged=40)
        assert rows_of(base) == stored

    run_db(scenario)


def test_the_real_predicted_lineup_writes_nothing(base: Conn, run_db: RunDb) -> None:
    async def scenario(database: Database) -> None:
        ctx = context("m-1", "Liverpool", "Tottenham")
        predicted = real_flashscore(PREDICTED_SAMPLE, "Liverpool", "Tottenham")
        assert predicted.availability is LineupAvailability.PREDICTED
        _, report = await poll(database, predicted, ctx, LineupHoldState(), at(0))
        assert report.availability is LineupAvailability.PREDICTED
        assert (report.received, report.written) == (0, 0) and rows_of(base) == {}
        # Even on top of a stored official lineup a predicted answer changes nothing.
        await poll(database, official(), context(), LineupHoldState(), at(1))
        before = rows_of(base)
        _, again = await poll(database, predicted, context(), LineupHoldState(), at(2))
        assert (again.no_change, again.written) == (40, 0) and rows_of(base) == before

    run_db(scenario)


def test_the_real_scores365_lineup_is_added_as_separate_rows_of_the_other_source(
    base: Conn, run_db: RunDb
) -> None:
    async def scenario(database: Database) -> None:
        flash_ctx = context("m-2", "Atl. Madrid", "Betis")
        scores_ctx = context("m-2", "Atletico Madrid", "Real Betis")
        flash = real_flashscore(FINISHED_SAMPLE, "Atl. Madrid", "Betis")
        scores = real_scores365(SCORES365_FINISHED)
        state, one = await poll(database, flash, flash_ctx, LineupHoldState(), at(0))
        flash_rows = rows_of(base, "m-2")
        assert one.inserted == 46 and len(flash_rows) == 46
        _, two = await poll(database, scores, scores_ctx, LineupHoldState(), at(1))
        assert two.inserted == 46 and two.availability is LineupAvailability.OFFICIAL
        both = rows_of(base, "m-2")
        assert len(both) == 92
        # The first source's rows are untouched (same row versions).
        assert {k: v for k, v in both.items() if k[1] == "flashscore"} == flash_rows
        assert {k[1] for k in both} == {"flashscore", "scores365"}
        # Both sources repeated: nothing is written for either.
        _, three = await poll(database, scores, scores_ctx, LineupHoldState(), at(2))
        _, four = await poll(database, flash, flash_ctx, state, at(3))
        assert three.written == 0 and four.written == 0 and rows_of(base, "m-2") == both

    run_db(scenario)


# ---- late changes (MADE UP sequences built from real records) ----------------------------------


def test_made_up_late_replacement_old_player_is_held_then_really_removed(
    base: Conn, run_db: RunDb
) -> None:
    async def scenario(database: Database) -> None:
        ctx = context()
        records = official().records
        state, _ = await poll(database, official(), ctx, LineupHoldState(), at(0))
        before = rows_of(base)
        out = find(records, "Arsenal", STARTER, 7)
        new = edited(
            out, player_name="Replacement R.", source_player_id="madeUp01", shirt_number=77
        )
        changed = result_of(replace_one(records, out, new))
        state, one = await poll(database, changed, ctx, state, at(1))
        assert (one.inserted, one.held, one.removed) == (1, 1, 0)
        assert one.held_flags == ((LineupFlagCode.LINEUP_PLAYER_MISSING, 1),)
        mid = rows_of(base)
        assert len(mid) == 41 and ("m-1", "flashscore", "t-a", out.source_player_id or "") in mid
        # The held removal wrote nothing: every old row has the same version.
        assert all(mid[k] == v for k, v in before.items())
        state, two = await poll(database, changed, ctx, state, at(2))
        assert (two.removed, two.held, two.inserted) == (1, 0, 0)
        after = rows_of(base)
        assert len(after) == 40
        assert ("m-1", "flashscore", "t-a", out.source_player_id or "") not in after  # really gone
        # `updated_at` and the row version of every other row are unchanged.
        assert all(after[k] == v for k, v in mid.items() if k in after)
        _, three = await poll(database, changed, ctx, state, at(3))
        assert three.written == 0 and rows_of(base) == after

    run_db(scenario)


def test_made_up_replacement_with_the_same_shirt_number_gets_it_after_the_removal(
    base: Conn, run_db: RunDb
) -> None:
    async def scenario(database: Database) -> None:
        ctx = context()
        records = official().records
        state, _ = await poll(database, official(), ctx, LineupHoldState(), at(0))
        out = find(records, "Arsenal", STARTER, 7)
        new = edited(out, player_name="Replacement R.", source_player_id="madeUp01")
        changed = result_of(replace_one(records, out, new))
        state, one = await poll(database, changed, ctx, state, at(1))  # the table must accept it
        assert (one.inserted, one.held) == (1, 1)
        row = rows_of(base)[("m-1", "flashscore", "t-a", "madeUp01")]
        assert row["shirt_number"] is None
        state, two = await poll(database, changed, ctx, state, at(2))
        assert (two.removed, two.updated) == (1, 1)
        row = rows_of(base)[("m-1", "flashscore", "t-a", "madeUp01")]
        assert row["shirt_number"] == out.shirt_number
        _, three = await poll(database, changed, ctx, state, at(3))
        assert three.written == 0

    run_db(scenario)


def test_made_up_swapping_two_shirt_numbers_never_trips_the_unique_index(
    base: Conn, run_db: RunDb
) -> None:
    async def scenario(database: Database) -> None:
        ctx = context()
        records = official().records
        state = LineupHoldState()
        state, _ = await poll(database, official(), ctx, state, at(0))
        a = find(records, "Arsenal", STARTER, 1)
        b = find(records, "Arsenal", STARTER, 2)
        swapped = replace_one(records, a, edited(a, shirt_number=b.shirt_number))
        swapped = replace_one(swapped, b, edited(b, shirt_number=a.shirt_number))
        for n in range(1, 6):
            state, report = await poll(database, result_of(swapped), ctx, state, at(n))
            if report.written == 0:
                break
        else:
            pytest.fail("the swap did not settle")
        rows = rows_of(base)
        assert (
            rows[("m-1", "flashscore", "t-a", a.source_player_id or "")]["shirt_number"]
            == b.shirt_number
        )
        assert (
            rows[("m-1", "flashscore", "t-a", b.source_player_id or "")]["shirt_number"]
            == a.shirt_number
        )

    run_db(scenario)


def test_made_up_removal_after_kickoff_never_deletes(base: Conn, run_db: RunDb) -> None:
    async def scenario(database: Database) -> None:
        records = official().records
        state, _ = await poll(database, official(), context(), LineupHoldState(), at(0))
        before = rows_of(base)
        gone = find(records, "Arsenal", BENCH, 0)
        live = context(status=MatchStatus.LIVE)
        for n in range(1, 8):
            state, report = await poll(
                database, result_of(without(records, gone)), live, state, at(n)
            )
            assert (report.held, report.removed, report.written) == (1, 0, 0)
            assert (LineupFlagCode.LINEUP_SHRANK_AFTER_KICKOFF, 1) in report.held_flags
        assert rows_of(base) == before

    run_db(scenario)


def test_made_up_a_restart_in_the_middle_of_a_hold_never_removes_early(
    base: Conn, run_db: RunDb
) -> None:
    async def scenario(database: Database) -> None:
        ctx = context()
        records = official().records
        await poll(database, official(), ctx, LineupHoldState(), at(0))
        gone = find(records, "Manchester Utd", BENCH, 0)
        poll_without = result_of(without(records, gone))
        _, one = await poll(database, poll_without, ctx, LineupHoldState(), at(1))
        # The process restarts: the hold state is lost. The row is still there.
        state, two = await poll(database, poll_without, ctx, LineupHoldState(), at(2))
        assert (one.held, two.held, two.removed) == (1, 1, 0) and len(rows_of(base)) == 40
        _, three = await poll(database, poll_without, ctx, state, at(3))
        assert three.removed == 1 and len(rows_of(base)) == 39

    run_db(scenario)


# ---- the repository on a real database ---------------------------------------------------------


def seed(n: int, match_id: str = "m-1") -> list[LineupInsert]:
    return [
        LineupInsert(match_id, "t-a", f"k{n}-{i}", f"Made Up {i}", STARTER, FLASH, at(0), i + 1)
        for i in range(n)
    ]


def test_updates_and_removals_write_only_on_a_real_change_and_count_what_they_did(
    base: Conn, run_db: RunDb
) -> None:
    async def scenario(database: Database) -> None:
        async with database.connection() as conn:
            await apply_lineup_writes(conn, seed(3))
            before = rows_of(base)
            same = LineupUpdate(
                "m-1",
                "t-a",
                "k3-0",
                FLASH,
                (LineupColumnChange(LineupColumn.SHIRT_NUMBER, 1),),
                at(9),
            )
            assert await apply_lineup_writes(conn, [same]) == LineupApplyCounts(unchanged=1)
            assert rows_of(base) == before
            change = LineupUpdate(
                "m-1",
                "t-a",
                "k3-0",
                FLASH,
                (
                    LineupColumnChange(LineupColumn.POSITION, "Goalkeeper"),
                    LineupColumnChange(LineupColumn.ROLE, BENCH),
                ),
                at(9),
            )
            assert await apply_lineup_writes(conn, [change]) == LineupApplyCounts(updated=1)
            after = rows_of(base)
            key = ("m-1", "flashscore", "t-a", "k3-0")
            changed = {n for n in after[key] if after[key][n] != before[key][n]}
            assert changed == {"position", "role", "updated_at", "xmin"}
            assert all(after[k] == before[k] for k in before if k != key)
            # Not found: wrong key, wrong source, wrong team.
            missing: list[LineupWrite] = [
                LineupUpdate(
                    "m-1",
                    "t-a",
                    "nope",
                    FLASH,
                    (LineupColumnChange(LineupColumn.POSITION, "x"),),
                    at(9),
                ),
                LineupUpdate(
                    "m-1",
                    "t-a",
                    "k3-1",
                    Source.SCORES365,
                    (LineupColumnChange(LineupColumn.POSITION, "x"),),
                    at(9),
                ),
                LineupRemoval("m-1", "t-b", "k3-1", FLASH),
            ]
            assert await apply_lineup_writes(conn, missing) == LineupApplyCounts(not_found=3)
            assert rows_of(base) == after
            # A removal takes exactly its row; the same removal again finds nothing.
            gone = LineupRemoval("m-1", "t-a", "k3-1", FLASH)
            assert await apply_lineup_writes(conn, [gone]) == LineupApplyCounts(removed=1)
            assert await apply_lineup_writes(conn, [gone]) == LineupApplyCounts(not_found=1)
            assert set(rows_of(base)) == set(after) - {("m-1", "flashscore", "t-a", "k3-1")}
            # A removal and an update only in the row's own source: the other source is safe.
            await apply_lineup_writes(
                conn,
                [LineupInsert("m-1", "t-a", "k3-2", "Other", STARTER, Source.SCORES365, at(1), 3)],
            )
            assert await apply_lineup_writes(
                conn, [LineupRemoval("m-1", "t-a", "k3-2", FLASH)]
            ) == LineupApplyCounts(removed=1)
            assert ("m-1", "scores365", "t-a", "k3-2") in rows_of(base)

    run_db(scenario)


def test_a_removal_and_an_update_free_numbers_for_the_inserts_of_the_same_batch(
    base: Conn, run_db: RunDb
) -> None:
    """Removals run first, then updates, then inserts (MADE UP rows, shirt numbers 1, 2, 3)."""

    async def scenario(database: Database) -> None:
        async with database.connection() as conn:
            await apply_lineup_writes(conn, seed(3))
            batch: list[LineupWrite] = [
                LineupInsert("m-1", "t-a", "new-1", "New 1", STARTER, FLASH, at(1), 1),  # freed
                LineupInsert("m-1", "t-a", "new-2", "New 2", STARTER, FLASH, at(1), 2),  # freed
                LineupUpdate(
                    "m-1",
                    "t-a",
                    "k3-1",
                    FLASH,
                    (LineupColumnChange(LineupColumn.SHIRT_NUMBER, 5),),
                    at(1),
                ),
                LineupRemoval("m-1", "t-a", "k3-0", FLASH),
            ]
            counts = await apply_lineup_writes(conn, batch)
            assert counts == LineupApplyCounts(inserted=2, updated=1, removed=1)
            numbers = {k[3]: r["shirt_number"] for k, r in rows_of(base).items()}
            assert numbers == {"k3-1": 5, "k3-2": 3, "new-1": 1, "new-2": 2}

    run_db(scenario)


def test_a_number_that_is_still_held_makes_the_table_refuse_and_roll_back(
    base: Conn, run_db: RunDb
) -> None:
    async def scenario(database: Database) -> None:
        async with database.connection() as conn:
            await apply_lineup_writes(conn, seed(3))
            before = rows_of(base)
            clash = LineupInsert("m-1", "t-a", "new", "New", STARTER, FLASH, at(1), 2)
            with pytest.raises(DatabaseConstraintError):
                await apply_lineup_writes(conn, [clash])
            assert rows_of(base) == before

    run_db(scenario)


def test_a_failing_batch_leaves_nothing_of_itself_behind(base: Conn, run_db: RunDb) -> None:
    async def scenario(database: Database) -> None:
        async with database.connection() as conn:
            await apply_lineup_writes(conn, seed(3))
        before = rows_of(base)
        batch: list[LineupWrite] = [
            LineupRemoval("m-1", "t-a", "k3-0", FLASH),
            LineupUpdate(
                "m-1",
                "t-a",
                "k3-1",
                FLASH,
                (LineupColumnChange(LineupColumn.POSITION, "x"),),
                at(2),
            ),
            LineupInsert("m-1", "t-a", "good", "Good", BENCH, FLASH, at(2), 40),
            LineupInsert(
                "m-1", "t-a", "bad", "Made Up Bad", BENCH, FLASH, at(2), 100
            ),  # LAST: fails
        ]
        async with database.connection() as conn:
            with pytest.raises(DatabaseConstraintError) as raised:
                await apply_lineup_writes(conn, batch)
        assert "Made Up Bad" not in str(raised.value) and "postgresql://" not in str(raised.value)
        assert rows_of(base) == before  # the removal, the update and the good insert are undone
        # The failing batch alone through a plain autocommit connection: still atomic.

    run_db(scenario)


def test_a_save_step_failure_leaves_the_stored_lineup_as_it_was(base: Conn, run_db: RunDb) -> None:
    """A race: a row appears between the rules' read and the write (MADE UP). The table refuses
    the second row with that shirt number and the whole batch, even its good part, is undone."""

    async def scenario(database: Database) -> None:
        ctx = context()
        records = official().records
        await poll(database, official(), ctx, LineupHoldState(), at(0))
        first = find(records, "Arsenal", BENCH, 0)
        second = find(records, "Arsenal", BENCH, 1)
        changed = replace_one(records, first, edited(first, shirt_number=98))
        changed = replace_one(changed, second, edited(second, position="Made Up Position"))
        async with database.connection() as conn:
            store = DatabaseLineupStore(conn)
            stored = await read_stored_lineups(store, FLASH, ctx)
            decided = decide_lineup_update(
                ctx,
                stored,
                result_of(changed),
                hold_state=LineupHoldState(),
                now=at(1),
                settings=SETTINGS,
            )
            assert decided.counts.updated == 2
            base.execute(
                "INSERT INTO public.match_lineups (match_id, team_id, player_name, lineup_key, "
                "role, shirt_number, source, updated_at) "
                "VALUES ('m-1', 't-a', 'Squatter', 'squat', 'bench', 98, 'flashscore', now())"
            )
            before = rows_of(base)
            with pytest.raises(DatabaseConstraintError):
                await save_lineup_decisions(store, decided, context=ctx, source=FLASH, now=at(1))
        assert rows_of(base) == before  # not even the good update of the same batch survived

    run_db(scenario)


# ---- the number of queries is constant ---------------------------------------------------------


class Counter:
    """Counts every statement the cursors of a connection execute."""

    def __init__(self, conn: Any) -> None:
        self.statements: list[str] = []
        self._conn = conn
        self._previous = conn.cursor_factory

    def __enter__(self) -> "Counter":
        counter = self

        class CountingCursor(psycopg.AsyncCursor[Any]):
            async def execute(self, query: Any, *args: Any, **kwargs: Any) -> Any:
                counter.statements.append(str(query))
                return await super().execute(query, *args, **kwargs)

        self._conn.cursor_factory = CountingCursor
        return self

    def __exit__(self, *_exc: object) -> None:
        self._conn.cursor_factory = self._previous


async def counted_poll(
    database: Database,
    parsed: ParseResult[LineupEntryRecord],
    ctx: LineupMatchContext,
    state: LineupHoldState,
    when: datetime,
) -> tuple[LineupHoldState, LineupSaveReport, int]:
    async with database.connection() as conn:
        with Counter(conn) as counter:
            store = DatabaseLineupStore(conn)
            stored = await read_stored_lineups(store, parsed.source, ctx)
            decided = decide_lineup_update(
                ctx, stored, parsed, hold_state=state, now=when, settings=SETTINGS
            )
            report = await save_lineup_decisions(
                store, decided, context=ctx, source=parsed.source, now=when
            )
    return decided.hold_state, report, len(counter.statements)


def test_the_queries_per_save_are_within_the_constant_for_one_match_and_for_twelve(
    base: Conn, run_db: RunDb
) -> None:
    limit = READ_QUERIES + MAX_APPLY_STATEMENTS

    async def scenario(database: Database) -> None:
        records = official().records
        out = find(records, "Arsenal", STARTER, 7)
        replaced = result_of(
            replace_one(
                records,
                out,
                edited(out, player_name="R.", source_player_id="made-up-r", shirt_number=77),
            )
        )
        measured: dict[str, int] = {}
        for label, match_ids in (
            ("1 match", ["m-1"]),
            ("12 matches", [f"m-{n}" for n in range(1, 13)]),
        ):
            base.execute("DELETE FROM public.match_lineups")  # a test helper, not the repository
            states: dict[str, LineupHoldState] = {}
            first, repeat, late_one, late_two = [], [], [], []
            for match_id in match_ids:
                ctx = context(match_id)
                st, rep, n = await counted_poll(database, official(), ctx, LineupHoldState(), at(0))
                assert rep.inserted == 40 and n == 2  # 1 read + 1 insert statement
                first.append(n)
                st, rep, n = await counted_poll(database, official(), ctx, st, at(1))
                assert rep.written == 0 and n == 1  # 1 read, no write statement
                repeat.append(n)
                st, rep, n = await counted_poll(database, replaced, ctx, st, at(2))
                assert (rep.inserted, rep.held) == (1, 1) and n == 2
                late_one.append(n)
                st, rep, n = await counted_poll(database, replaced, ctx, st, at(3))
                assert rep.removed == 1 and n <= limit
                late_two.append(n)
                states[match_id] = st
            measured[label] = max(first + repeat + late_one + late_two)
            assert max(first + repeat + late_one + late_two) <= limit
        assert measured["1 match"] == measured["12 matches"]  # does not grow with the matches
        # ONE batch for twelve matches at once: still one read and at most three statements.
        async with database.connection() as conn:
            rows = await get_stored_lineups(conn, FLASH, [f"m-{n}" for n in range(1, 13)])
            assert set(rows) == {f"m-{n}" for n in range(1, 13)}
            with Counter(conn) as counter:
                await get_stored_lineups(conn, FLASH, [f"m-{n}" for n in range(1, 13)])
                assert len(counter.statements) == READ_QUERIES
            writes: list[LineupWrite] = []
            for number in range(1, 13):
                writes += [
                    LineupInsert(f"m-{number}", "t-a", f"x{k}", "X", BENCH, FLASH, at(5))
                    for k in range(50)
                ]
                writes.append(LineupRemoval(f"m-{number}", "t-a", "made-up-r", FLASH))
            with Counter(conn) as counter:
                counts = await apply_lineup_writes(conn, writes)
            assert len(counter.statements) <= MAX_APPLY_STATEMENTS
            assert counts.inserted == 600

    run_db(scenario)
