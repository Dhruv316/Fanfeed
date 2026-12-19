"""MEASUREMENTS of the full event loop (read, decide, save) on a real PostgreSQL (A14c step 4).

Runs only when TEST_DATABASE_URL is set. It asserts the COUNTS (statements, rows written) and prints
the TIMES; it asserts no time, because a time depends on the machine. Run with `-s` to see them:

    uv run pytest tests\\integration\\test_event_loop_measurements_integration.py -s

Every figure comes from `time.perf_counter()` (wall clock) and `time.process_time()` (the CPU
time of this Python process, which is what the Render service pays; the database work is on the
server). The database here is local, so a network round trip to Supabase is NOT in the wall times.

MADE UP data (labeled): the events are generated, shaped like the real ones (goals with an assist,
cards, substitutions), for the real teams of real matches of the real La Liga fixtures page.
"""

import statistics
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import pytest

from fanfeed.db.event_store import DatabaseEventStore
from fanfeed.db.pool import Database
from fanfeed.domain.enums import CardColour, Source
from fanfeed.sources.records import CardRecord, EventRecord, GoalRecord, SubstitutionRecord
from fanfeed.validate.event_update_types import EventHoldState, MatchContext
from tests.flows.db_kit import LA_LIGA_PAGE, Conn, StatementCounter, load_real_fixtures
from tests.flows.kit import FETCHED_AT, FIRST_POLL, FIXTURES, run_loop

Scenario = Callable[[Database], Any]
REPEATS = 9
SOURCE = Source.SCORES365


def _letters(number: int) -> str:
    """A name made only of letters (a number written in letters), so every name is distinct."""
    text = ""
    number += 1
    while number:
        number, rest = divmod(number - 1, 26)
        text = chr(ord("A") + rest) + text
    return text


def made_up_events(home: str, away: str, count: int) -> list[EventRecord]:
    """MADE UP: `count` events of every kind, alternating teams, minutes spread over 1 to 90."""
    records: list[EventRecord] = []
    for i in range(count):
        team = home if i % 2 == 0 else away
        common: dict[str, Any] = {
            "source": SOURCE,
            "fetched_at": FETCHED_AT,
            "match_id": "made-up-source-match",
            "minute": 1 + (i * 89) // max(count, 1),
            "team_name": team,
        }
        kind = i % 4
        if kind == 0:
            records.append(
                GoalRecord(
                    **common,
                    player_name=f"Maker {_letters(i)}",
                    assist_player_name=f"Helper {_letters(i)}",
                )
            )
        elif kind == 1:
            records.append(
                CardRecord(**common, player_name=f"Maker {_letters(i)}", colour=CardColour.YELLOW)
            )
        else:
            records.append(
                SubstitutionRecord(
                    **common,
                    player_on_name=f"Maker {_letters(i)}",
                    player_off_name=f"Helper {_letters(i)}",
                )
            )
    return records


@dataclass(frozen=True)
class Timing:
    wall_ms: float
    cpu_ms: float
    reads: int
    writes: int
    written: int


async def timed_loop(
    database: Database,
    context: MatchContext,
    records: Sequence[EventRecord],
    number: int,
) -> Timing:
    """One full loop, from taking a pooled connection to the end of the save."""
    wall = time.perf_counter()
    cpu = time.process_time()
    async with database.connection() as conn:
        with StatementCounter(conn) as counter:
            done = await run_loop(
                DatabaseEventStore(conn),
                context,
                SOURCE,
                records,
                FIRST_POLL.replace(minute=number % 60),
                EventHoldState(),
            )
    return Timing(
        (time.perf_counter() - wall) * 1000,
        (time.process_time() - cpu) * 1000,
        counter.reads,
        counter.writes,
        done.report.written,
    )


def summary(name: str, values: list[float]) -> str:
    return (
        f"{name}: median {statistics.median(values):.1f} ms, "
        f"min {min(values):.1f}, max {max(values):.1f} (n={len(values)})"
    )


@pytest.fixture
def real_matches(migrated: Conn, test_database_url: str) -> list[tuple[str, str, str, str, str]]:
    if not (FIXTURES / "flashscore" / LA_LIGA_PAGE).is_file():
        pytest.skip(f"real sample {LA_LIGA_PAGE} is absent")
    migrated.execute("SET TIME ZONE 'UTC'")
    load_real_fixtures(test_database_url)
    rows = migrated.execute(
        "SELECT m.id, m.home_team_id, m.away_team_id, h.name, a.name FROM public.matches m "
        "JOIN public.teams h ON h.id = m.home_team_id JOIN public.teams a ON a.id = m.away_team_id "
        "ORDER BY m.id LIMIT 20"
    ).fetchall()
    assert len(rows) == 20
    return [tuple(row) for row in rows]


def test_measure_one_loop_of_80_events_into_an_empty_table_and_the_same_again(
    migrated: Conn,
    real_matches: list[tuple[str, str, str, str, str]],
    run_with_db: Callable[[Scenario], None],
) -> None:
    match_id, home_id, away_id, home, away = real_matches[0]
    records = made_up_events(home, away, 80)
    context = MatchContext(match_id, home_id, away_id, home, away)
    first: list[Timing] = []
    second: list[Timing] = []

    async def scenario(database: Database) -> None:
        for run in range(REPEATS + 1):  # run 0 is a warm-up (pool, caches) and is not counted
            migrated.execute("TRUNCATE public.match_events")  # the test empties the table
            one = await timed_loop(database, context, records, run)
            again = await timed_loop(database, context, records, run + 1)
            assert (one.reads, one.writes, one.written) == (1, 1, 80)
            assert (again.reads, again.writes, again.written) == (1, 0, 0)  # writes nothing
            if run:
                first.append(one)
                second.append(again)
        count = migrated.execute("SELECT count(*) FROM public.match_events").fetchone()
        assert count == (80,)

    run_with_db(scenario)
    print("MEASURED 80 events, empty table, first loop (insert 80): 1 read + 1 write statement")
    print("  " + summary("wall", [t.wall_ms for t in first]))
    print("  " + summary("process CPU", [t.cpu_ms for t in first]))
    print("MEASURED the SAME 80 events again (writes nothing): 1 read + 0 write statements")
    print("  " + summary("wall", [t.wall_ms for t in second]))
    print("  " + summary("process CPU", [t.cpu_ms for t in second]))


def test_measure_one_no_change_round_of_20_matches_with_10_events_each_sequentially(
    migrated: Conn,
    real_matches: list[tuple[str, str, str, str, str]],
    run_with_db: Callable[[Scenario], None],
) -> None:
    jobs: list[tuple[MatchContext, list[EventRecord]]] = []
    for match_id, home_id, away_id, home, away in real_matches:
        jobs.append(
            (
                MatchContext(match_id, home_id, away_id, home, away),
                made_up_events(home, away, 10),
            )
        )
    wall: list[float] = []
    cpu: list[float] = []

    async def scenario(database: Database) -> None:
        for context, records in jobs:  # set-up: save the 200 events (not measured)
            saved = await timed_loop(database, context, records, 0)
            assert saved.written == 10
        before = migrated.execute(
            "SELECT count(*), max(xmin::text), max(updated_at) FROM public.match_events"
        ).fetchone()
        assert before is not None and before[0] == 200
        for run in range(REPEATS + 1):  # run 0 is a warm-up
            started_wall = time.perf_counter()
            started_cpu = time.process_time()
            timings = [
                await timed_loop(database, context, records, run + 1) for context, records in jobs
            ]
            elapsed_wall = (time.perf_counter() - started_wall) * 1000
            elapsed_cpu = (time.process_time() - started_cpu) * 1000
            assert all((t.reads, t.writes, t.written) == (1, 0, 0) for t in timings)
            if run:
                wall.append(elapsed_wall)
                cpu.append(elapsed_cpu)
        after = migrated.execute(
            "SELECT count(*), max(xmin::text), max(updated_at) FROM public.match_events"
        ).fetchone()
        assert after == before  # the whole round wrote nothing

    run_with_db(scenario)
    print("MEASURED one no-change round: 20 matches x 10 events, one after the other")
    print("  1 read + 0 write statements per match = 20 read statements, 0 writes")
    print("  " + summary("wall (20 matches)", wall))
    print("  " + summary("process CPU (20 matches)", cpu))
    per_wall = statistics.median(wall) / 20
    per_cpu = statistics.median(cpu) / 20
    print(f"  per match: wall {per_wall:.2f} ms, CPU {per_cpu:.2f} ms")
