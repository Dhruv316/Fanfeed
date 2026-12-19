"""The events repository against a real PostgreSQL (A14c step 2).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Each test starts from an empty
database to which ALL real migrations are applied, and runs the repository through the real
`Database` pool. The table rules themselves are proven by the step 1 tests; here the question
is what the REPOSITORY does with them: writes only on a real change, counts what it did, rolls
a failing batch back, uses a constant number of statements.

Two kinds of data, each marked:
- MADE UP: the events, players, teams and matches of the hand-built cases (teams and matches
  made with the same helper style as `test_match_events_integration.py`). The SHAPES are those
  of real events of the finished Atletico Madrid v Real Betis match: a goal with an assist (6'),
  a yellow card (90+5') and a substitution (73').
- REAL: that finished match in `tests/fixtures/flashscore` and `tests/fixtures/scores365`
  (read only, parsed by the real parsers, keyed by the real A14 key function). Only the INTERNAL
  match and team ids are made up. A test that needs them skips with a reason when a sample is
  absent, and a module check proves that no sample file changed.
"""

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable, Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest

from fanfeed.db.match_events import (
    MAX_APPLY_STATEMENTS,
    READ_QUERIES,
    EventApplyCounts,
    EventColumn,
    EventColumnChange,
    EventInsert,
    EventReinstate,
    EventUpdate,
    EventVoid,
    EventWrite,
    apply_event_writes,
    get_stored_events,
)
from fanfeed.db.pool import Database
from fanfeed.domain.enums import CardColour, EventStatus, EventType, Source
from fanfeed.domain.errors import DatabaseConstraintError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.events_parser import parse_match_events
from fanfeed.sources.records import CardRecord, EventRecord, GoalRecord, SubstitutionRecord
from fanfeed.sources.scores365.events_parser import parse_scores365_match_events
from fanfeed.validate.event_identity import event_dedupe_keys
from fanfeed.validate.event_update_types import MatchContext

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
FLASHSCORE_SAMPLE = FIXTURES / "flashscore" / "lineups_finished_20261207-105333.json"
SCORES365_SAMPLE = FIXTURES / "scores365" / "match_detail_finished_20261211-103835.json"
Conn = psycopg.Connection[Any]
RunWithDb = Callable[[Callable[[Database], Awaitable[None]]], None]

T0 = datetime(2030, 1, 1, 10, 0, tzinfo=UTC)
T1 = T0 + timedelta(minutes=5)
T2 = T0 + timedelta(minutes=10)
FETCHED_AT = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)


def hash_samples() -> dict[str, str]:
    """SHA-256 of every file under tests/fixtures, keyed by its path."""
    return {
        path.relative_to(FIXTURES).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(FIXTURES.rglob("*"))
        if path.is_file()
    }


@pytest.fixture(scope="module", autouse=True)
def samples_stay_unchanged() -> Iterator[None]:
    """No test in this module may change a real sample (hashes before and after)."""
    if not FIXTURES.is_dir():
        pytest.skip("tests/fixtures is absent, so there are no samples to protect")
    before = hash_samples()
    yield
    assert hash_samples() == before


# ---- MADE UP rows ------------------------------------------------------------------------------


def add_teams_and_matches(conn: Conn, matches: int = 2) -> None:
    """MADE UP teams t-a and t-b and the matches m-1 ... m-N (one a week apart)."""
    conn.execute("INSERT INTO public.teams (id, name) VALUES ('t-a', 'Made Up A'), ('t-b', 'B')")
    for number in range(1, matches + 1):
        kickoff = datetime(2030, 1, 1, 15, 0, tzinfo=UTC) + timedelta(days=7 * (number - 1))
        conn.execute(
            "INSERT INTO public.matches (id, league_id, kickoff, home_team_id, away_team_id, "
            "status, source, updated_at) VALUES "
            "(%s, 'premier-league', %s, 't-a', 't-b', 'not_started', 'flashscore', %s)",
            (f"m-{number}", kickoff, T0),
        )


def goal(key: str = "k-goal", **overrides: Any) -> EventInsert:
    """MADE UP goal; shape of the real 6' goal with an assist."""
    values: dict[str, Any] = {
        "match_id": "m-1",
        "dedupe_key": key,
        "type": EventType.GOAL,
        "minute": 6,
        "team_id": "t-a",
        "source": Source.FLASHSCORE,
        "updated_at": T0,
        "player_name": "Made Up Scorer",
        "source_event_id": "made-up-incident-goal",
    }
    values.update(overrides)
    return EventInsert(**values)


def card(key: str = "k-card", **overrides: Any) -> EventInsert:
    """MADE UP yellow card; shape of the real 90+5' card."""
    values: dict[str, Any] = {
        "match_id": "m-1",
        "dedupe_key": key,
        "type": EventType.CARD,
        "minute": 90,
        "added_time": 5,
        "team_id": "t-b",
        "source": Source.FLASHSCORE,
        "updated_at": T0,
        "player_name": "Made Up Booked",
        "colour": CardColour.YELLOW,
    }
    values.update(overrides)
    return EventInsert(**values)


def substitution(key: str = "k-sub", **overrides: Any) -> EventInsert:
    """MADE UP substitution; shape of the real 73' substitution (one on, one off)."""
    values: dict[str, Any] = {
        "match_id": "m-1",
        "dedupe_key": key,
        "type": EventType.SUBSTITUTION,
        "minute": 73,
        "team_id": "t-a",
        "source": Source.FLASHSCORE,
        "updated_at": T0,
        "player_on_name": "Made Up On",
        "player_off_name": "Made Up Off",
    }
    values.update(overrides)
    return EventInsert(**values)


def three_events() -> list[EventWrite]:
    return [goal(), card(), substitution()]


def set_(column: EventColumn, value: Any) -> EventColumnChange:
    return EventColumnChange(column, value)


def update(key: str, *changes: EventColumnChange, at: datetime = T1, **where: Any) -> EventUpdate:
    return EventUpdate(
        where.get("match_id", "m-1"), key, where.get("source", Source.FLASHSCORE), changes, at
    )


def void(key: str, at: datetime = T1, **where: Any) -> EventVoid:
    return EventVoid(where.get("match_id", "m-1"), key, where.get("source", Source.FLASHSCORE), at)


def reinstate(key: str, at: datetime = T2, **where: Any) -> EventReinstate:
    return EventReinstate(
        where.get("match_id", "m-1"), key, where.get("source", Source.FLASHSCORE), at
    )


def rows_of(conn: Conn) -> dict[tuple[str, str], dict[str, Any]]:
    """Every row of the table with its `xmin` (the row version), keyed by (match, key)."""
    found = conn.execute(
        "SELECT match_id, dedupe_key, xmin::text, to_jsonb(e) FROM public.match_events e"
    ).fetchall()
    return {(m, k): {**row, "xmin": xmin} for m, k, xmin, row in found}


def changed_columns(before: dict[str, Any], after: dict[str, Any]) -> set[str]:
    return {name for name in after if after[name] != before.get(name)} - {"xmin"}


@pytest.fixture
def base(migrated: Conn) -> Conn:
    migrated.execute("SET TIME ZONE 'UTC'")  # the times read back as text are the same everywhere
    add_teams_and_matches(migrated)
    return migrated


async def apply(database: Database, writes: Sequence[EventWrite]) -> EventApplyCounts:
    async with database.connection() as conn:
        return await apply_event_writes(conn, writes)


# ---- (a) INSERT --------------------------------------------------------------------------------


def test_insert_a_batch_then_the_same_batch_again_writes_nothing(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        first = await apply(database, three_events())
        assert first == EventApplyCounts(inserted=3)
        stored = rows_of(base)
        assert len(stored) == 3
        for row in stored.values():
            assert row["status"] == "valid" and row["voided_at"] is None
            assert row["updated_at"] == "2030-01-01T10:00:00+00:00"
            assert row["created_at"] is not None and row["id"]
        goal_row = stored[("m-1", "k-goal")]
        assert goal_row["source_event_id"] == "made-up-incident-goal"
        assert goal_row["team_id"] == "t-a" and goal_row["type"] == "goal"
        assert stored[("m-1", "k-card")]["colour"] == "yellow"
        assert stored[("m-1", "k-sub")]["player_on_name"] == "Made Up On"
        # The SAME batch again, with a LATER time: no row is written, none gets a new version.
        later = [
            goal(updated_at=T2),
            card(updated_at=T2),
            substitution(updated_at=T2),
        ]
        second = await apply(database, later)
        assert second == EventApplyCounts(unchanged=3)
        assert second.written == 0
        again = rows_of(base)
        assert again == stored  # same xmin, same updated_at, same everything
        # Applied a third time, the same.
        assert await apply(database, three_events()) == EventApplyCounts(unchanged=3)
        assert rows_of(base) == stored

    run_with_db(scenario)


def test_a_partly_known_batch_inserts_only_the_new_events(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        await apply(database, [goal()])
        before = rows_of(base)[("m-1", "k-goal")]
        counts = await apply(database, [goal(), card(), substitution()])
        assert counts == EventApplyCounts(inserted=2, unchanged=1)
        assert rows_of(base)[("m-1", "k-goal")] == before

    run_with_db(scenario)


# ---- (b) UPDATE --------------------------------------------------------------------------------


def test_an_update_changes_only_its_column_and_updated_at_and_a_repeat_writes_nothing(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        await apply(database, three_events())
        before = rows_of(base)
        change = update("k-goal", set_(EventColumn.ASSIST_PLAYER_NAME, "Made Up Assist"), at=T1)
        counts = await apply(database, [change])
        assert counts == EventApplyCounts(updated=1)
        after = rows_of(base)
        key = ("m-1", "k-goal")
        assert changed_columns(before[key], after[key]) == {"assist_player_name", "updated_at"}
        assert after[key]["assist_player_name"] == "Made Up Assist"
        assert after[key]["updated_at"] == "2030-01-01T10:05:00+00:00"
        assert after[key]["xmin"] != before[key]["xmin"]
        for column in ("id", "match_id", "dedupe_key", "source", "created_at", "status"):
            assert after[key][column] == before[key][column]
        # The other rows are untouched (same version).
        for other in (("m-1", "k-card"), ("m-1", "k-sub")):
            assert after[other] == before[other]
        # The same update again, with a LATER time: nothing is written.
        again = update("k-goal", set_(EventColumn.ASSIST_PLAYER_NAME, "Made Up Assist"), at=T2)
        assert await apply(database, [again]) == EventApplyCounts(unchanged=1)
        assert rows_of(base) == after

    run_with_db(scenario)


def test_an_update_can_clear_a_column_set_several_and_leave_the_rest(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        await apply(database, [goal(assist_player_name="Made Up Assist", added_time=2)])
        before = rows_of(base)[("m-1", "k-goal")]
        counts = await apply(
            database,
            [
                update(
                    "k-goal",
                    set_(EventColumn.ASSIST_PLAYER_NAME, None),
                    set_(EventColumn.ADDED_TIME, None),
                    set_(EventColumn.MINUTE, 7),
                )
            ],
        )
        assert counts.updated == 1
        after = rows_of(base)[("m-1", "k-goal")]
        assert changed_columns(before, after) == {
            "assist_player_name",
            "added_time",
            "minute",
            "updated_at",
        }
        assert after["assist_player_name"] is None and after["added_time"] is None
        assert after["minute"] == 7 and after["player_name"] == "Made Up Scorer"

    run_with_db(scenario)


def test_an_update_listing_only_equal_values_writes_nothing(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        await apply(database, three_events())
        before = rows_of(base)
        same = update(
            "k-goal",
            set_(EventColumn.MINUTE, 6),
            set_(EventColumn.ASSIST_PLAYER_NAME, None),  # NULL against NULL is "not distinct"
            set_(EventColumn.PLAYER_NAME, "Made Up Scorer"),
        )
        assert await apply(database, [same]) == EventApplyCounts(unchanged=1)
        assert rows_of(base) == before

    run_with_db(scenario)


def test_an_update_can_change_the_kind_with_all_its_fields_in_one_statement(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        await apply(database, [goal()])
        counts = await apply(
            database,
            [
                update(
                    "k-goal",
                    set_(EventColumn.TYPE, EventType.CARD),
                    set_(EventColumn.COLOUR, CardColour.RED),
                )
            ],
        )
        assert counts.updated == 1
        row = rows_of(base)[("m-1", "k-goal")]
        assert (row["type"], row["colour"], row["source"]) == ("card", "red", "flashscore")

    run_with_db(scenario)


# ---- (c) VOID ----------------------------------------------------------------------------------


def test_a_void_marks_the_row_and_keeps_it_and_a_repeat_writes_nothing(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        other_source = [
            goal("k-other", source=Source.SCORES365),
            goal("k-goal"),
            card(),
        ]
        await apply(database, other_source)
        before = rows_of(base)
        counts = await apply(database, [void("k-goal", T1)])
        assert counts == EventApplyCounts(voided=1)
        after = rows_of(base)
        assert len(after) == 3  # the row is still there
        key = ("m-1", "k-goal")
        assert after[key]["status"] == "voided"
        assert after[key]["voided_at"] == "2030-01-01T10:05:00+00:00"
        assert after[key]["updated_at"] == "2030-01-01T10:05:00+00:00"
        assert changed_columns(before[key], after[key]) == {"status", "voided_at", "updated_at"}
        for other in (("m-1", "k-card"), ("m-1", "k-other")):
            assert after[other] == before[other]
        # The same void again, later: nothing is written, `voided_at` keeps the FIRST time.
        assert await apply(database, [void("k-goal", T2)]) == EventApplyCounts(unchanged=1)
        assert rows_of(base) == after

    run_with_db(scenario)


def test_a_void_with_the_wrong_source_or_match_finds_no_row(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        await apply(database, [goal("k-goal")])
        before = rows_of(base)
        wrong: list[EventWrite] = [
            void("k-goal", source=Source.SCORES365),
            reinstate("k-goal", match_id="m-2"),
        ]
        counts = await apply(database, wrong)
        assert counts == EventApplyCounts(not_found=2)
        assert rows_of(base) == before

    run_with_db(scenario)


# ---- (d) REINSTATE -----------------------------------------------------------------------------


def test_a_reinstate_makes_the_row_valid_again_and_a_repeat_writes_nothing(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        await apply(database, three_events())
        await apply(database, [void("k-goal", T1)])
        voided = rows_of(base)
        counts = await apply(database, [reinstate("k-goal", T2)])
        assert counts == EventApplyCounts(reinstated=1)
        after = rows_of(base)
        key = ("m-1", "k-goal")
        assert after[key]["status"] == "valid" and after[key]["voided_at"] is None
        assert after[key]["updated_at"] == "2030-01-01T10:10:00+00:00"
        assert changed_columns(voided[key], after[key]) == {"status", "voided_at", "updated_at"}
        for other in (("m-1", "k-card"), ("m-1", "k-sub")):
            assert after[other] == voided[other]
        assert await apply(database, [reinstate("k-goal", T2 + timedelta(hours=1))]) == (
            EventApplyCounts(unchanged=1)
        )
        assert rows_of(base) == after

    run_with_db(scenario)


def test_a_reinstate_of_a_row_that_was_never_voided_changes_nothing(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        await apply(database, three_events())
        before = rows_of(base)
        assert await apply(database, [reinstate("k-card")]) == EventApplyCounts(unchanged=1)
        assert rows_of(base) == before

    run_with_db(scenario)


# ---- (e) NOT FOUND -----------------------------------------------------------------------------


def test_a_write_without_a_target_row_is_counted_as_not_found_and_changes_nothing(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        await apply(database, three_events())
        before = rows_of(base)
        missing: list[EventWrite] = [
            update("k-nope-1", set_(EventColumn.MINUTE, 9)),
            void("k-nope-2"),
            reinstate("k-nope-3"),
        ]
        counts = await apply(database, missing)
        assert counts == EventApplyCounts(not_found=3)
        assert counts.total == 3
        assert rows_of(base) == before

    run_with_db(scenario)


def test_a_missing_target_next_to_real_changes_is_reported_and_the_rest_is_written(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        await apply(database, three_events())
        writes: list[EventWrite] = [
            card("k-card-2"),  # new
            void("k-goal"),  # real
            void("k-nope"),  # missing
            update("k-sub", set_(EventColumn.MINUTE, 74)),  # real
            update("k-card", set_(EventColumn.MINUTE, 90)),  # same value
        ]
        counts = await apply(database, writes)
        assert counts == EventApplyCounts(inserted=1, voided=1, updated=1, unchanged=1, not_found=1)
        assert counts.total == len(writes)

    run_with_db(scenario)


# ---- (f) ATOMICITY -----------------------------------------------------------------------------


def test_a_batch_whose_last_statement_fails_leaves_nothing_behind(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        await apply(database, three_events())
        await apply(database, [void("k-sub", T1)])
        before = rows_of(base)
        batch: list[EventWrite] = [
            goal("k-new-1", minute=11),  # statement 1: would be written
            card("k-new-2"),
            void("k-goal", T2),  # statement 2: would be written
            reinstate("k-sub", T2),  # statement 3: would be written
            update("k-card", set_(EventColumn.MINUTE, -1)),  # statement 4, LAST: fails
        ]
        with pytest.raises(DatabaseConstraintError) as raised:
            await apply(database, batch)
        assert "match_events_minute_not_negative" in str(raised.value)
        assert rows_of(base) == before  # not one row, version or time changed

    run_with_db(scenario)


@pytest.mark.parametrize("bad", ["insert", "update"])
def test_a_failing_statement_anywhere_rolls_the_whole_batch_back(
    base: Conn, run_with_db: RunWithDb, bad: str
) -> None:
    async def scenario(database: Database) -> None:
        await apply(database, three_events())
        before = rows_of(base)
        batch: list[EventWrite] = [void("k-goal"), goal("k-new")]
        if bad == "insert":
            batch.append(goal("k-bad", minute=-5))
        else:
            batch.append(update("k-card", set_(EventColumn.COLOUR, None)))  # a card needs one
        with pytest.raises(DatabaseConstraintError):
            await apply(database, batch)
        assert rows_of(base) == before

    run_with_db(scenario)


def test_the_connection_is_still_usable_after_a_failed_batch(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        async with database.connection() as conn:
            with pytest.raises(DatabaseConstraintError):
                await apply_event_writes(conn, [goal("k-1"), goal("k-bad", minute=-1)])
            # Inside the SAME outer transaction: the failed batch left no aborted state behind.
            counts = await apply_event_writes(conn, [goal("k-2")])
            assert counts.inserted == 1
        assert {key for _, key in rows_of(base)} == {"k-2"}

    run_with_db(scenario)


def test_the_batch_is_atomic_on_its_own_even_without_an_outer_transaction(
    base: Conn, run_with_db: RunWithDb, test_database_url: str
) -> None:
    """On an autocommit connection nothing but the repository's own transaction can undo the
    first statements of a batch whose last statement fails."""

    async def scenario(_database: Database) -> None:
        await apply(_database, three_events())
        before = rows_of(base)
        async with await psycopg.AsyncConnection.connect(
            test_database_url, autocommit=True
        ) as plain:
            batch: list[EventWrite] = [
                goal("k-new"),
                void("k-goal"),
                update("k-card", set_(EventColumn.MINUTE, -1)),  # LAST statement: fails
            ]
            with pytest.raises(DatabaseConstraintError):
                await apply_event_writes(plain, batch)
            assert plain.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
        assert rows_of(base) == before

    run_with_db(scenario)


# ---- (g) the BATCH READ ------------------------------------------------------------------------


def test_the_read_returns_only_the_requested_source_and_matches_with_every_field(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        await apply(
            database,
            [
                goal("a-goal", assist_player_name="Made Up Assist", added_time=1, minute=45),
                card("a-card", source_event_id="made-up-incident-card", raw_kind="made up kind"),
                substitution("a-sub"),
                goal("b-goal", match_id="m-2"),
                goal("s-goal", source=Source.SCORES365),
                goal("s-goal-2", match_id="m-2", source=Source.SCORES365),
            ],
        )
        await apply(database, [void("a-card", T1)])
        async with database.connection() as conn:
            both = await get_stored_events(conn, Source.FLASHSCORE, ["m-1", "m-2", "m-none"])
            only_second = await get_stored_events(conn, Source.FLASHSCORE, ["m-2"])
            other = await get_stored_events(conn, Source.SCORES365, ["m-1", "m-2"])
            nothing = await get_stored_events(conn, Source.RUBISCORE, ["m-1", "m-2"])
            empty = await get_stored_events(conn, Source.FLASHSCORE, [])
        assert set(both) == {"m-1", "m-2"}
        assert [e.dedupe_key for e in both["m-1"]] == ["a-goal", "a-sub", "a-card"]
        assert [e.dedupe_key for e in both["m-2"]] == ["b-goal"]
        assert {e.source for events in both.values() for e in events} == {Source.FLASHSCORE}
        assert [e.dedupe_key for e in only_second["m-2"]] == ["b-goal"] and set(only_second) == {
            "m-2"
        }
        assert {e.dedupe_key for events in other.values() for e in events} == {"s-goal", "s-goal-2"}
        assert nothing == {} and empty == {}
        first, sub, booked = both["m-1"]
        assert (first.type, first.status, first.minute, first.added_time) == (
            EventType.GOAL,
            EventStatus.VALID,
            45,
            1,
        )
        assert first.assist_player_name == "Made Up Assist" and first.team_id == "t-a"
        assert first.player_name == "Made Up Scorer" and first.voided_at is None
        assert first.source_event_id == "made-up-incident-goal" and first.match_id == "m-1"
        assert first.id and first.colour is None and first.raw_kind is None
        assert (sub.player_on_name, sub.player_off_name, sub.player_name) == (
            "Made Up On",
            "Made Up Off",
            None,
        )
        assert (booked.type, booked.status, booked.colour) == (
            EventType.CARD,
            EventStatus.VOIDED,
            CardColour.YELLOW,
        )
        assert booked.voided_at == T1 and booked.voided_at.utcoffset() == timedelta(0)
        assert booked.source_event_id == "made-up-incident-card"
        assert booked.raw_kind == "made up kind" and booked.added_time == 5

    run_with_db(scenario)


def test_the_read_orders_by_minute_then_added_time_with_none_first(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        await apply(
            database,
            [
                goal("c", minute=45, added_time=2),
                goal("a", minute=44),
                goal("b", minute=45),
                goal("d", minute=45, added_time=1),
                goal("e", minute=46),
            ],
        )
        async with database.connection() as conn:
            found = await get_stored_events(conn, Source.FLASHSCORE, ["m-1"])
        assert [e.dedupe_key for e in found["m-1"]] == ["a", "b", "d", "c", "e"]

    run_with_db(scenario)


# ---- (h) the NUMBER OF QUERIES is constant -----------------------------------------------------


class _Counter:
    """Counts every statement a connection's cursors execute (the repository's data statements;
    the driver's own BEGIN/COMMIT or SAVEPOINT commands do not go through a cursor)."""

    def __init__(self, conn: Any) -> None:
        self.statements: list[str] = []
        self._conn = conn
        self._previous = conn.cursor_factory

    def __enter__(self) -> "_Counter":
        counter = self

        class CountingCursor(psycopg.AsyncCursor[Any]):
            async def execute(self, query: Any, *args: Any, **kwargs: Any) -> Any:
                counter.statements.append(str(query))
                return await super().execute(query, *args, **kwargs)

        self._conn.cursor_factory = CountingCursor
        return self

    def __exit__(self, *_exc: object) -> None:
        self._conn.cursor_factory = self._previous  # the pool keeps this connection


def _mixed(
    prefix: str, count: int, match_count: int
) -> tuple[list[EventWrite], list[EventWrite], list[EventWrite]]:
    """(setup inserts, setup voids, batch). The setup stores the rows the batch then voids,
    reinstates and updates; the batch also inserts new events. Every kind of write is in the
    batch, spread over the matches."""
    inserts: list[EventWrite] = []
    voids: list[EventWrite] = []
    batch: list[EventWrite] = []
    for n in range(count):
        match_id = f"m-{n % match_count + 1}"
        inserts += [
            goal(f"{prefix}-v{n}", match_id=match_id),
            goal(f"{prefix}-r{n}", match_id=match_id),
            goal(f"{prefix}-u{n}", match_id=match_id),
        ]
        voids.append(void(f"{prefix}-r{n}", T1, match_id=match_id))
        assist = set_(EventColumn.ASSIST_PLAYER_NAME, "Made Up Assist")
        batch += [
            goal(f"{prefix}-i{n}", match_id=match_id, updated_at=T2),
            void(f"{prefix}-v{n}", T2, match_id=match_id),
            reinstate(f"{prefix}-r{n}", T2, match_id=match_id),
            update(f"{prefix}-u{n}", assist, at=T2, match_id=match_id),
        ]
    return inserts, voids, batch


def test_the_number_of_queries_is_the_same_for_5_and_80_events_and_1_and_10_matches(
    migrated: Conn, run_with_db: RunWithDb
) -> None:
    add_teams_and_matches(migrated, matches=10)

    async def scenario(database: Database) -> None:
        measured: dict[str, int] = {}
        for label, events, matches in (
            ("5 events, 1 match", 5, 1),
            ("80 events, 10 matches", 80, 10),
        ):
            prefix = label.replace(" ", "-").replace(",", "")
            inserts, voids, batch = _mixed(prefix, events, matches)
            await apply(database, inserts)
            await apply(database, voids)
            async with database.connection() as conn:
                with _Counter(conn) as counter:
                    counts = await apply_event_writes(conn, batch)
                measured[f"apply {label}"] = len(counter.statements)
                assert counts == EventApplyCounts(
                    inserted=events, voided=events, reinstated=events, updated=events
                ), label
                assert all("jsonb_to_recordset" in s for s in counter.statements)
        for label, ids in (
            ("1 match", ["m-1"]),
            ("10 matches", [f"m-{n}" for n in range(1, 11)]),
        ):
            async with database.connection() as conn:
                with _Counter(conn) as counter:
                    await get_stored_events(conn, Source.FLASHSCORE, ids)
                measured[f"read {label}"] = len(counter.statements)
        print("QUERY COUNTS", measured)
        assert measured["apply 5 events, 1 match"] == measured["apply 80 events, 10 matches"]
        assert measured["apply 80 events, 10 matches"] == MAX_APPLY_STATEMENTS == 4
        assert measured["read 1 match"] == measured["read 10 matches"] == READ_QUERIES == 1

    run_with_db(scenario)


def test_a_batch_of_one_kind_runs_one_statement_and_an_empty_one_runs_none(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        async with database.connection() as conn:
            with _Counter(conn) as counter:
                await apply_event_writes(conn, three_events())
                assert len(counter.statements) == 1
                await apply_event_writes(conn, [])
                await get_stored_events(conn, Source.FLASHSCORE, [])
                assert len(counter.statements) == 1

    run_with_db(scenario)


# ---- (i) the database still rejects bad data through the repository ----------------------------


def test_the_same_key_with_another_incident_id_does_not_make_a_second_row(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        await apply(database, [goal("k-1", source_event_id="made-up-incident-A")])
        before = rows_of(base)
        counts = await apply(
            database,
            [goal("k-1", source_event_id="made-up-incident-B", player_name="Someone Else")],
        )
        assert counts == EventApplyCounts(unchanged=1)
        assert rows_of(base) == before
        assert before[("m-1", "k-1")]["source_event_id"] == "made-up-incident-A"

    run_with_db(scenario)


def test_a_concurrent_insert_of_the_same_event_waits_then_creates_nothing_and_raises_nothing(
    base: Conn, run_with_db: RunWithDb, test_database_url: str
) -> None:
    """Two real connections insert the same key. The second waits for the first transaction to
    finish (the unique index), then finds the event stored: it does nothing and raises nothing."""

    async def scenario(_database: Database) -> None:
        async with (
            await psycopg.AsyncConnection.connect(test_database_url) as first_conn,
            await psycopg.AsyncConnection.connect(test_database_url) as second_conn,
        ):
            async with first_conn.transaction():
                first = await apply_event_writes(first_conn, [goal("k-race")])
                assert first == EventApplyCounts(inserted=1)
                other = goal("k-race", source_event_id="made-up-incident-other")
                task = asyncio.create_task(apply_event_writes(second_conn, [other]))
                await asyncio.sleep(0.5)
                assert not task.done()  # it waits for the first transaction
            second = await asyncio.wait_for(task, 10)
        assert second == EventApplyCounts(unchanged=1)
        stored = rows_of(base)
        assert list(stored) == [("m-1", "k-race")]
        assert stored[("m-1", "k-race")]["source_event_id"] == "made-up-incident-goal"

    run_with_db(scenario)


def test_the_same_key_in_another_match_is_another_event(base: Conn, run_with_db: RunWithDb) -> None:
    async def scenario(database: Database) -> None:
        counts = await apply(database, [goal("k-1"), goal("k-1", match_id="m-2")])
        assert counts.inserted == 2

    run_with_db(scenario)


@pytest.mark.parametrize(
    ("write", "constraint"),
    [
        (goal(minute=-1), "match_events_minute_not_negative"),
        (goal(added_time=0), "match_events_added_time_positive"),
        (goal(player_name=None), "match_events_player_by_type"),
        (card(colour=None), "match_events_colour_by_type"),
        (goal(assist_player_name="made up scorer"), "match_events_assist_not_scorer"),
        (substitution(player_off_name="MADE UP ON"), "match_events_players_differ"),
        (goal(player_name=" padded "), "match_events_text_clean"),
        (goal(team_id="t-nope"), "match_events_team_id_fkey"),
        (goal(match_id="m-nope"), "match_events_match_id_fkey"),
    ],
)
def test_an_insert_the_table_refuses_raises_the_typed_error_and_writes_nothing(
    base: Conn, run_with_db: RunWithDb, write: EventInsert, constraint: str
) -> None:
    async def scenario(database: Database) -> None:
        with pytest.raises(DatabaseConstraintError) as raised:
            await apply(database, [write])
        assert constraint in str(raised.value)
        assert raised.value.constraint == constraint
        # the typed error never repeats a value of the row
        for value in ("Made Up Scorer", "Made Up Booked", "made up scorer", "padded"):
            assert value not in str(raised.value)
        assert rows_of(base) == {}

    run_with_db(scenario)


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        (set_(EventColumn.MINUTE, -4), "match_events_minute_not_negative"),
        (set_(EventColumn.ADDED_TIME, 0), "match_events_added_time_positive"),
        (set_(EventColumn.COLOUR, CardColour.RED), "match_events_colour_by_type"),
        (set_(EventColumn.PLAYER_NAME, None), "match_events_player_by_type"),
        (set_(EventColumn.ASSIST_PLAYER_NAME, "Made Up Scorer"), "match_events_assist_not_scorer"),
        (set_(EventColumn.TEAM_ID, "t-nope"), "match_events_team_id_fkey"),
    ],
)
def test_an_update_the_table_refuses_raises_the_typed_error_and_changes_nothing(
    base: Conn, run_with_db: RunWithDb, change: EventColumnChange, constraint: str
) -> None:
    async def scenario(database: Database) -> None:
        await apply(database, three_events())
        before = rows_of(base)
        with pytest.raises(DatabaseConstraintError) as raised:
            await apply(database, [update("k-goal", change)])
        assert raised.value.constraint == constraint
        assert rows_of(base) == before

    run_with_db(scenario)


def test_an_update_that_empties_a_required_column_raises_the_typed_error(
    base: Conn, run_with_db: RunWithDb
) -> None:
    async def scenario(database: Database) -> None:
        await apply(database, three_events())
        before = rows_of(base)
        with pytest.raises(DatabaseConstraintError) as raised:
            await apply(database, [update("k-goal", set_(EventColumn.MINUTE, None))])
        assert "a required value is missing" in str(raised.value)
        assert rows_of(base) == before

    run_with_db(scenario)


# ---- the REAL events of both sources -----------------------------------------------------------


def _response(source: Source, body: bytes) -> RawResponse:
    return RawResponse(
        source=source,
        url="https://made-up.invalid/sample",
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _real_inserts() -> list[EventInsert]:
    """Every real event of the finished Atletico Madrid v Real Betis match from BOTH sources,
    each with its real A14 key. The internal match id `m-1` and the team ids are MADE UP."""
    for sample in (FLASHSCORE_SAMPLE, SCORES365_SAMPLE):
        if not sample.is_file():
            pytest.skip(f"real sample {sample.name} is absent from {sample.parent}")
    flash = parse_match_events(
        _response(Source.FLASHSCORE, FLASHSCORE_SAMPLE.read_bytes()),
        match_id="tUkaf7Sj",
        home_team_name="Atl. Madrid",
        away_team_name="Betis",
    )
    flash_context = MatchContext("m-1", "t-a", "t-b", "Atl. Madrid", "Betis")
    body = SCORES365_SAMPLE.read_bytes()
    game = json.loads(body)["game"]
    s365 = parse_scores365_match_events(_response(Source.SCORES365, body))
    s365_context = MatchContext(
        "m-1", "t-a", "t-b", game["homeCompetitor"]["name"], game["awayCompetitor"]["name"]
    )
    inserts: list[EventInsert] = []
    for context, records in (
        (flash_context, list(flash.records)),
        (s365_context, list(s365.records)),
    ):
        keys = event_dedupe_keys(context, records)
        inserts += [_insert_of(rec, key, context) for rec, key in zip(records, keys, strict=True)]
    return inserts


def _insert_of(record: EventRecord, key: str, context: MatchContext) -> EventInsert:
    values: dict[str, Any] = {
        "match_id": context.match_id,
        "dedupe_key": key,
        "type": record.type,
        "minute": record.minute,
        "added_time": record.added_time,
        "team_id": context.team_id_of(record.team_name),
        "source": record.source,
        "updated_at": T0,
        "source_event_id": record.source_event_id,
    }
    if isinstance(record, GoalRecord):
        values.update(player_name=record.player_name, assist_player_name=record.assist_player_name)
    elif isinstance(record, CardRecord):
        values.update(player_name=record.player_name, colour=record.colour)
    else:
        assert isinstance(record, SubstitutionRecord)
        values.update(player_on_name=record.player_on_name, player_off_name=record.player_off_name)
    return EventInsert(**values)


def test_every_real_event_of_both_sources_goes_through_the_repository_and_back(
    base: Conn, run_with_db: RunWithDb
) -> None:
    inserts = _real_inserts()
    assert len(inserts) == 44  # 22 Flashscore + 22 365Scores events of the finished match

    async def scenario(database: Database) -> None:
        writes: list[EventWrite] = list(inserts)
        assert await apply(database, writes) == EventApplyCounts(inserted=44)
        stored = rows_of(base)
        assert len(stored) == 44
        # The same 44 again: nothing is written, no row gets a new version.
        assert await apply(database, writes) == EventApplyCounts(unchanged=44)
        assert rows_of(base) == stored
        async with database.connection() as conn:
            flash = await get_stored_events(conn, Source.FLASHSCORE, ["m-1"])
            s365 = await get_stored_events(conn, Source.SCORES365, ["m-1"])
        assert len(flash["m-1"]) == len(s365["m-1"]) == 22
        flash_kinds = [e.type for e in flash["m-1"]]
        assert flash_kinds.count(EventType.GOAL) == 11
        assert flash_kinds.count(EventType.CARD) == 2
        assert flash_kinds.count(EventType.SUBSTITUTION) == 9
        # What was read is what was written, field by field.
        by_key = {w.dedupe_key: w for w in inserts}
        for event in (*flash["m-1"], *s365["m-1"]):
            sent = by_key[event.dedupe_key]
            assert (event.type, event.minute, event.added_time, event.team_id) == (
                sent.type,
                sent.minute,
                sent.added_time,
                sent.team_id,
            )
            assert (event.player_name, event.assist_player_name, event.colour) == (
                sent.player_name,
                sent.assist_player_name,
                sent.colour,
            )
            assert (event.player_on_name, event.player_off_name) == (
                sent.player_on_name,
                sent.player_off_name,
            )
            assert event.source_event_id == sent.source_event_id and event.source is sent.source

    run_with_db(scenario)
