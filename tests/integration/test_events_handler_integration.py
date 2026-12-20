"""The events poll HANDLER on a real PostgreSQL (A14d step 4).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Every test starts from an empty
database after ALL migrations were applied twice. These tests drive the handler through the
runner's handler protocol (a `JobContext` in, a `JobResult` out), built by its factory from the
pool, an events adapter and the settings. They do NOT repeat the A14c step 4 tests (those test
the loop of read, decide, save); they test the handler: the SQL of the poll list, the choice of
matches, the request per match, the one save, the error rules and the counters.

REAL: the fixtures page (teams, matches, mappings), and the 22 real events of Atletico Madrid v
Real Betis (served by `ReplayFetcher` through the real adapter and parser). EXTERNAL HINT: the
final score 5-6. MADE UP and labeled in each test: the state of the real match row (finished, 5-6,
five minutes ago), every extra match, every list that changes over time, every error, the clocks.
Every real sample is hashed before and after the module.
"""

import re
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime, timedelta

import pytest

from fanfeed.db.pool import Database
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceFormatError,
    SourceTimeoutError,
)
from fanfeed.scheduler.jobs import JobOutcome
from fanfeed.sources.records import EventRecord
from tests.flows.db_kit import Conn, Row, table, valid_goals
from tests.flows.events_handler_kit import (
    FINISHED_AT,
    GRACE,
    REAL_GOALS,
    REAL_KINDS,
    REAL_SAMPLE,
    RUN_AT,
    MadeUp,
    ProbeDatabase,
    ScriptedEvents,
    World,
    add_live,
    at,
    build_world,
    kinds_of,
    make_handler,
    match_row,
    number_of,
    parse_real_events,
    real_events_adapter,
    row_count,
    run_at,
    run_at_moment,
    samples_stay_unchanged,  # noqa: F401
    set_score,
    set_state,
)
from tests.flows.kit import FLASHSCORE_MATCH_ID, corrected, goals_of, without

Scenario = Callable[[Database], Awaitable[None]]
RunWithDb = Callable[[Scenario], None]
Table = dict[tuple[str, str], Row]


@pytest.fixture
def world(migrated_twice: Conn, test_database_url: str) -> World:  # noqa: F811
    return build_world(migrated_twice, test_database_url)


def real_goal(records: tuple[EventRecord, ...], side: str) -> EventRecord:
    """The first real goal of the home or away team in `records` (the same objects, because
    `without` removes a record by identity)."""
    names = parse_real_events(Source.FLASHSCORE)
    name = names.home_name if side == "home" else names.away_name
    return goals_of(records, name)[0]


def real_list() -> tuple[EventRecord, ...]:
    return parse_real_events(Source.FLASHSCORE).records


def changed_rows(before: Table, after: Table) -> set[tuple[str, str]]:
    assert set(before) <= set(after), "a row was deleted"
    return {key for key in after if before.get(key) != after[key]}


# ---- the real events -------------------------------------------------------------------------


def test_real_events_are_stored_and_a_second_identical_run_writes_nothing(
    world: World, migrated_twice: Conn, run_with_db: RunWithDb
) -> None:
    """The REAL events of the finished match, through the REAL adapter on `ReplayFetcher`."""
    adapter, replay = real_events_adapter()
    lines: list[str] = []

    async def scenario(database: Database) -> None:
        probing = ProbeDatabase(database)
        handler = make_handler(probing, adapter)
        before_matches = match_row(migrated_twice, world.real.match_id)

        first = await run_at(handler, 1)
        first_probe = probing.take()
        assert first.outcome is JobOutcome.OK
        assert number_of(first, "due") == 1 and number_of(first, "requests") == 1
        assert number_of(first, "polled") == 1 and number_of(first, "inserted") == 22
        assert number_of(first, "write_transactions") == 1
        assert first_probe.numbers() == (1, 1, 1)
        assert first_probe.write_statements <= 4
        lines.append(
            f"run 1: matches reads {first_probe.matches_reads}, events reads "
            f"{first_probe.events_reads}, write transactions {first_probe.write_transactions}, "
            f"write statements {first_probe.write_statements}"
        )

        stored = table(migrated_twice)
        assert len(stored) == 22
        assert kinds_of(migrated_twice, world.real.match_id) == REAL_KINDS  # as the A13 study
        assert {row["status"] for row in stored.values()} == {"valid"}
        assert {row["source"] for row in stored.values()} == {"flashscore"}
        assert {row["match_id"] for row in stored.values()} == {world.real.match_id}
        teams = {world.real.home_team_id, world.real.away_team_id}
        assert {row["team_id"] for row in stored.values() if row["type"] != "card"} <= teams
        assert all(row["team_id"] in teams for row in stored.values())
        home_goals, away_goals, other = valid_goals(migrated_twice, Source.FLASHSCORE, world.real)
        assert (home_goals, away_goals, other) == (*REAL_GOALS, 0)  # 5 and 6 (EXTERNAL HINT)
        # no mismatch: nothing counted, nothing reported
        assert number_of(first, "mismatch_counted") == 0
        assert number_of(first, "mismatch_in_problem") == 0
        assert "flag_goals_vs_score_problem" not in first.summary
        assert handler.mismatch_counters == {}
        # the handler never writes the matches table
        assert match_row(migrated_twice, world.real.match_id) == before_matches

        second = await run_at(handler, 2)
        second_probe = probing.take()
        assert second.outcome is JobOutcome.OK
        assert number_of(second, "polled") == 1 and number_of(second, "requests") == 1
        assert number_of(second, "no_change") == 22
        assert number_of(second, "inserted") == 0
        assert number_of(second, "updated") == 0
        assert number_of(second, "voided") == 0
        assert number_of(second, "reinstated") == 0
        assert number_of(second, "write_transactions") == 0
        assert second_probe.numbers() == (1, 1, 0)
        assert second_probe.write_statements == 0
        assert table(migrated_twice) == stored  # every column, `xmin` and `updated_at`
        lines.append(
            f"run 2: matches reads {second_probe.matches_reads}, events reads "
            f"{second_probe.events_reads}, write transactions {second_probe.write_transactions}"
        )
        assert first_probe.connections == 2 and second_probe.connections == 1

    run_with_db(scenario)
    # only the real event id was requested, once per run
    expected_url = replay.requests[0].url
    assert FLASHSCORE_MATCH_ID in expected_url
    assert [request.url for request in replay.requests] == [expected_url, expected_url]
    assert replay.served_files == (REAL_SAMPLE, REAL_SAMPLE)
    print("REAL EVENTS: " + " | ".join(lines))


# ---- not polled ------------------------------------------------------------------------------


def test_matches_that_are_not_due_are_never_requested_and_the_grace_time_ends_the_poll(
    world: World, migrated_twice: Conn, run_with_db: RunWithDb
) -> None:
    """MADE UP matches around the real one: not started, live without a Flashscore mapping, and
    finished two hours ago. Only the real finished match, inside the grace time, is requested."""
    adapter, replay = real_events_adapter()

    async def scenario(database: Database) -> None:
        probing = ProbeDatabase(database)
        handler = make_handler(probing, adapter)
        result = await run_at(handler, 1)
        probing.take()
        assert number_of(result, "due") == 1 and number_of(result, "requests") == 1
        assert len(replay.requests) == 1
        assert FLASHSCORE_MATCH_ID in replay.requests[0].url
        for made_up in (world.not_started, world.unmapped_live, world.old_finished):
            assert made_up.source_id is None or made_up.source_id not in replay.requests[0].url
        assert {row["match_id"] for row in table(migrated_twice).values()} == {world.real.match_id}

        # The real match leaves the grace time: now it is not requested either.
        later = FINISHED_AT + GRACE + timedelta(seconds=1)
        request_count = len(replay.requests)
        stored = table(migrated_twice)
        outside = await run_at_moment(handler, later)
        probe = probing.take()
        assert number_of(outside, "due") == 0 and number_of(outside, "requests") == 0
        assert len(replay.requests) == request_count  # no new request
        assert probe.numbers() == (1, 0, 0)  # one read of matches, no read of events, no write
        assert table(migrated_twice) == stored

        # exactly at the end of the grace time the match is still polled (both bounds inclusive)
        edge = await run_at_moment(handler, FINISHED_AT + GRACE)
        assert number_of(edge, "due") == 1 and number_of(edge, "requests") == 1
        assert table(migrated_twice) == stored

    run_with_db(scenario)


def test_without_a_due_match_nothing_is_requested_and_only_one_query_is_made(
    world: World, migrated_twice: Conn, run_with_db: RunWithDb
) -> None:
    """The real match is put outside the grace time (test setup): nothing is due at all."""
    set_state(
        migrated_twice,
        world.real.match_id,
        status=MatchStatus.FINISHED,
        score=REAL_GOALS,
        updated_at=RUN_AT - timedelta(hours=1),
    )
    adapter, replay = real_events_adapter()

    async def scenario(database: Database) -> None:
        probing = ProbeDatabase(database)
        handler = make_handler(probing, adapter)
        result = await run_at(handler, 1)
        assert result.outcome is JobOutcome.OK
        assert number_of(result, "due") == 0 and number_of(result, "requests") == 0
        assert probing.take().numbers() == (1, 0, 0)

    run_with_db(scenario)
    assert replay.requests == ()
    assert row_count(migrated_twice) == 0


# ---- the VAR flow through the handler ----------------------------------------------------------


@pytest.mark.parametrize("side", ["home", "away"])
def test_var_flow_through_the_handler_insert_hold_void_quiet_hold_reinstate_quiet(
    side: str, world: World, migrated_twice: Conn, run_with_db: RunWithDb
) -> None:
    """MADE UP: the real list without one real goal (a goal "disallowed by VAR"), then back."""
    everything = real_list()
    gone = real_goal(everything, side)
    short = without(everything, gone)
    home, away = REAL_GOALS
    reduced = (home - 1, away) if side == "home" else (home, away - 1)
    adapter = ScriptedEvents()
    adapter.answers(
        FLASHSCORE_MATCH_ID,
        everything,  # run 1
        short,  # run 2
        short,  # run 3
        short,  # run 4
        everything,  # run 5
        everything,  # run 6
        everything,  # run 7
    )
    lines: list[str] = []
    match_id = world.real.match_id

    def goal_row(rows: Table) -> tuple[str, str]:
        found = [key for key, row in rows.items() if row["source_event_id"] == gone.source_event_id]
        assert len(found) == 1
        return found[0]

    async def scenario(database: Database) -> None:
        probing = ProbeDatabase(database)
        handler = make_handler(probing, adapter)
        most = 0

        def never_fewer() -> int:
            nonlocal most
            count = row_count(migrated_twice)
            assert count >= most  # events are never deleted
            most = count
            return count

        # run 1: all 22 real events are inserted
        one = await run_at(handler, 1)
        assert number_of(one, "inserted") == 22 and never_fewer() == 22
        assert probing.take().numbers() == (1, 1, 1)
        stored = table(migrated_twice)
        key = goal_row(stored)
        assert valid_goals(migrated_twice, Source.FLASHSCORE, world.real) == (*REAL_GOALS, 0)

        # run 2: the goal is missing: HELD, nothing is written
        two = await run_at(handler, 2)
        assert number_of(two, "held") == 1 and number_of(two, "write_transactions") == 0
        assert number_of(two, "voided") == 0 and never_fewer() == 22
        assert number_of(two, "flag_event_vanished") == 1
        assert probing.take().numbers() == (1, 1, 0)
        assert table(migrated_twice) == stored  # every column, `xmin` and `updated_at`
        lines.append("2 hold: wrote nothing")

        # run 3: the confirming run. The live poll would have lowered the score (MADE UP setup).
        set_score(migrated_twice, match_id, reduced)
        three = await run_at(handler, 3)
        assert number_of(three, "voided") == 1 and number_of(three, "write_transactions") == 1
        assert probing.take().numbers() == (1, 1, 1)
        after_void = table(migrated_twice)
        assert never_fewer() == 22  # the row still exists
        assert changed_rows(stored, after_void) == {key}  # the other rows are untouched
        row = after_void[key]
        assert row["status"] == "voided" and row["voided_at"] is not None
        assert datetime.fromisoformat(row["updated_at"]) == at(3)
        assert valid_goals(migrated_twice, Source.FLASHSCORE, world.real) == (*reduced, 0)
        # the matching score was set: no consistency problem is counted
        assert number_of(three, "mismatch_counted") == 0
        assert "flag_goals_vs_score_problem" not in three.summary
        lines.append("3 void: 1 row voided, others untouched")

        # run 4: identical: writes NOTHING
        four = await run_at(handler, 4)
        assert number_of(four, "write_transactions") == 0 and number_of(four, "voided") == 0
        assert number_of(four, "no_change") == 21  # the 21 listed events; the voided one stays
        assert probing.take().numbers() == (1, 1, 0)
        assert table(migrated_twice) == after_void
        lines.append("4 identical: wrote nothing")

        # run 5: the goal is back: HELD
        five = await run_at(handler, 5)
        assert number_of(five, "held") == 1 and number_of(five, "write_transactions") == 0
        assert number_of(five, "flag_event_reinstated_pending") == 1
        assert probing.take().numbers() == (1, 1, 0)
        assert table(migrated_twice) == after_void
        assert valid_goals(migrated_twice, Source.FLASHSCORE, world.real) == (*reduced, 0)
        lines.append("5 hold reinstate: wrote nothing")

        # run 6: the confirming run: REINSTATED (status valid, `voided_at` cleared)
        set_score(migrated_twice, match_id, REAL_GOALS)
        six = await run_at(handler, 6)
        assert number_of(six, "reinstated") == 1 and number_of(six, "write_transactions") == 1
        assert probing.take().numbers() == (1, 1, 1)
        after_reinstate = table(migrated_twice)
        assert changed_rows(after_void, after_reinstate) == {key}
        assert after_reinstate[key]["status"] == "valid"
        assert after_reinstate[key]["voided_at"] is None
        assert never_fewer() == 22
        assert valid_goals(migrated_twice, Source.FLASHSCORE, world.real) == (*REAL_GOALS, 0)
        assert number_of(six, "mismatch_counted") == 0
        lines.append("6 reinstate: status valid, voided_at cleared")

        # run 7: identical: writes NOTHING
        seven = await run_at(handler, 7)
        assert number_of(seven, "write_transactions") == 0 and number_of(seven, "held") == 0
        assert table(migrated_twice) == after_reinstate
        assert probing.take().numbers() == (1, 1, 0)
        assert handler.hold_state.holds == ()
        lines.append("7 identical: wrote nothing")

    run_with_db(scenario)
    print(f"VAR FLOW ({side}) through the handler: 1 insert 22 | " + " | ".join(lines))


# ---- glitch, empty list ------------------------------------------------------------------------


def test_a_goal_gone_for_one_run_only_writes_nothing_at_all(
    world: World, migrated_twice: Conn, run_with_db: RunWithDb
) -> None:
    """MADE UP: a real goal is missing for exactly one run."""
    everything = real_list()
    short = without(everything, real_goal(everything, "home"))
    adapter = ScriptedEvents()
    adapter.answers(FLASHSCORE_MATCH_ID, everything, short, everything, short, everything)

    async def scenario(database: Database) -> None:
        probing = ProbeDatabase(database)
        handler = make_handler(probing, adapter)
        await run_at(handler, 1)
        stored = table(migrated_twice)
        held = await run_at(handler, 2)
        assert number_of(held, "held") == 1 and number_of(held, "write_transactions") == 0
        assert table(migrated_twice) == stored and handler.hold_state.holds
        cleared = await run_at(handler, 3)
        assert number_of(cleared, "held") == 0 and number_of(cleared, "write_transactions") == 0
        assert number_of(cleared, "flag_hold_cleared") == 1
        assert handler.hold_state.holds == ()
        assert table(migrated_twice) == stored  # nothing was ever written, no row changed
        again = await run_at(handler, 4)  # a NEW hold, not a void
        assert number_of(again, "held") == 1 and number_of(again, "voided") == 0
        await run_at(handler, 5)
        assert table(migrated_twice) == stored

    run_with_db(scenario)


def test_an_empty_list_is_held_and_never_voids_however_many_runs_and_a_normal_list_clears_it(
    world: World, migrated_twice: Conn, run_with_db: RunWithDb
) -> None:
    """MADE UP: the source answers with an empty list again and again."""
    everything = real_list()
    adapter = ScriptedEvents()
    adapter.answers(FLASHSCORE_MATCH_ID, everything, ())  # the last answer repeats

    async def scenario(database: Database) -> None:
        probing = ProbeDatabase(database)
        handler = make_handler(probing, adapter)
        await run_at(handler, 1)
        stored = table(migrated_twice)
        first = await run_at(handler, 2)
        assert number_of(first, "held") == 22 and number_of(first, "write_transactions") == 0
        assert number_of(first, "flag_empty_event_list") == 23  # 22 events plus the match flag
        assert number_of(first, "flag_event_vanished") == 22
        assert table(migrated_twice) == stored
        for step in range(3, 12):  # however many runs: never a void, never a write
            repeat = await run_at(handler, step)
            assert number_of(repeat, "voided") == 0
            assert number_of(repeat, "write_transactions") == 0
            assert table(migrated_twice) == stored
        # MADE UP: a run 20 minutes later (the holds are older than the expiry): still no void
        late = await run_at_moment(handler, RUN_AT + timedelta(minutes=20))
        assert number_of(late, "voided") == 0 and table(migrated_twice) == stored
        assert {row["status"] for row in table(migrated_twice).values()} == {"valid"}
        adapter.answers(FLASHSCORE_MATCH_ID, everything)
        normal = await run_at(handler, 40)  # a normal list clears the hold
        assert number_of(normal, "held") == 0 and number_of(normal, "write_transactions") == 0
        assert handler.hold_state.holds == () and handler.hold_state.empty_lists == ()
        assert table(migrated_twice) == stored

    run_with_db(scenario)


# ---- restart -----------------------------------------------------------------------------------


def test_a_restart_in_the_middle_of_a_hold_voids_nothing_early_and_a_new_hold_starts(
    world: World, migrated_twice: Conn, run_with_db: RunWithDb
) -> None:
    """MADE UP: a real goal vanishes. After one held run a NEW handler (hold state discarded, as a
    restart does) takes over. Without the restart run 3 would void; with it run 3 holds again."""
    everything = real_list()
    gone = real_goal(everything, "away")
    short = without(everything, gone)
    adapter = ScriptedEvents()
    adapter.answers(FLASHSCORE_MATCH_ID, everything, short, short, short, short)
    match_id = world.real.match_id

    async def scenario(database: Database) -> None:
        probing = ProbeDatabase(database)
        first_handler = make_handler(probing, adapter)
        await run_at(first_handler, 1)
        stored = table(migrated_twice)
        await run_at(first_handler, 2)  # hold 1
        assert first_handler.hold_state.holds and table(migrated_twice) == stored

        restarted = make_handler(probing, adapter)  # a NEW instance: the hold is gone
        assert restarted.hold_state.holds == ()
        third = await run_at(restarted, 3)  # the vanishing is held AGAIN, not confirmed
        assert number_of(third, "held") == 1 and number_of(third, "voided") == 0
        assert table(migrated_twice) == stored  # no wrong value, nothing voided early
        assert valid_goals(migrated_twice, Source.FLASHSCORE, world.real) == (*REAL_GOALS, 0)

        # the configured polls after the restart (2): the next run voids
        set_score(migrated_twice, match_id, (REAL_GOALS[0], REAL_GOALS[1] - 1))
        fourth = await run_at(restarted, 4)
        assert number_of(fourth, "voided") == 1
        voided = [r for r in table(migrated_twice).values() if r["status"] == "voided"]
        assert len(voided) == 1 and row_count(migrated_twice) == 22
        # nothing but that one row changed
        assert changed_rows(stored, table(migrated_twice)) == {
            key for key, row in table(migrated_twice).items() if row["status"] == "voided"
        }

    run_with_db(scenario)


# ---- error isolation ---------------------------------------------------------------------------


def two_live(world: World, conn: Conn) -> tuple[MadeUp, MadeUp]:
    """MADE UP: two live matches (a before b in the byte order of their ids). The real match is
    put outside the grace time, so only these two are due."""
    set_state(
        conn,
        world.real.match_id,
        status=MatchStatus.FINISHED,
        score=REAL_GOALS,
        updated_at=RUN_AT - timedelta(hours=1),
    )
    first = add_live(conn, world.real, "live-a", 40)
    second = add_live(conn, world.real, "live-b", 50)
    assert first.match_id < second.match_id
    return first, second


def test_a_typed_error_for_the_first_match_leaves_the_second_served_and_the_first_untouched(
    world: World, migrated_twice: Conn, run_with_db: RunWithDb
) -> None:
    first, second = two_live(world, migrated_twice)
    assert first.source_id and second.source_id
    everything = real_list()
    # MADE UP: the second match gets a corrected assist in run 2, while the first one fails.
    changed = list(everything)
    changed[5] = corrected(everything[5], assist_player_name="Baena A.")
    adapter = ScriptedEvents()
    adapter.answers(first.source_id, everything, SourceTimeoutError(Source.FLASHSCORE, "made up"))
    adapter.answers(second.source_id, everything, changed)

    async def scenario(database: Database) -> None:
        probing = ProbeDatabase(database)
        handler = make_handler(probing, adapter)
        one = await run_at(handler, 1)
        assert number_of(one, "polled") == 2 and number_of(one, "inserted") == 44
        probing.take()
        stored = table(migrated_twice)

        two = await run_at(handler, 2)
        assert two.outcome is JobOutcome.OK
        assert number_of(two, "errors_timeout") == 1 and number_of(two, "polled") == 1
        assert number_of(two, "requests") == 2 and number_of(two, "updated") == 1
        assert number_of(two, "write_transactions") == 1
        assert probing.take().numbers() == (1, 1, 1)
        after = table(migrated_twice)
        changed_keys = changed_rows(stored, after)
        assert len(changed_keys) == 1
        assert {key[0] for key in changed_keys} == {second.match_id}  # the second was saved
        first_rows = {key: row for key, row in stored.items() if key[0] == first.match_id}
        assert first_rows and all(after[key] == row for key, row in first_rows.items())
        assert adapter.requested[-2:] == [first.source_id, second.source_id]

    run_with_db(scenario)


def test_a_blocked_error_stops_the_rest_of_the_run_and_the_unserved_match_comes_first_next_run(
    world: World, migrated_twice: Conn, run_with_db: RunWithDb
) -> None:
    first, second = two_live(world, migrated_twice)
    assert first.source_id and second.source_id
    everything = real_list()
    adapter = ScriptedEvents(everything)
    # run 1: the SECOND match is blocked after the first was served; run 2: no error.
    adapter.answers(second.source_id, SourceBlockedError(Source.FLASHSCORE, "made up"), everything)

    async def scenario(database: Database) -> None:
        probing = ProbeDatabase(database)
        handler = make_handler(probing, adapter)
        one = await run_at(handler, 1)
        assert number_of(one, "errors_blocked") == 1 and number_of(one, "polled") == 1
        assert number_of(one, "inserted") == 22 and number_of(one, "write_transactions") == 1
        assert {key[0] for key in table(migrated_twice)} == {first.match_id}
        assert adapter.requested == [first.source_id, second.source_id]
        probing.take()
        stored = table(migrated_twice)

        # run 2: the blocked match keeps its turn: it is served FIRST, then the first match
        adapter.calls.clear()
        two = await run_at(handler, 2)
        assert adapter.requested == [second.source_id, first.source_id]
        assert number_of(two, "inserted") == 22 and number_of(two, "errors_blocked") == 0
        assert {key[0] for key in table(migrated_twice)} == {first.match_id, second.match_id}
        assert all(table(migrated_twice)[key] == row for key, row in stored.items())

    run_with_db(scenario)


def test_a_blocked_first_match_stops_the_run_and_nothing_is_written(
    world: World, migrated_twice: Conn, run_with_db: RunWithDb
) -> None:
    first, second = two_live(world, migrated_twice)
    assert first.source_id and second.source_id
    adapter = ScriptedEvents(real_list())
    adapter.answers(first.source_id, SourceBlockedError(Source.FLASHSCORE, "made up"), real_list())

    async def scenario(database: Database) -> None:
        probing = ProbeDatabase(database)
        handler = make_handler(probing, adapter)
        one = await run_at(handler, 1)
        assert one.outcome is JobOutcome.FAILED  # every request failed: `/health` shows it
        assert number_of(one, "errors_blocked") == 1 and number_of(one, "skipped_error") == 1
        assert adapter.requested == [first.source_id]  # the second was not asked
        assert probing.take().numbers() == (1, 1, 0)
        assert row_count(migrated_twice) == 0
        two = await run_at(handler, 2)  # the same order again
        assert adapter.requested == [first.source_id, first.source_id, second.source_id]
        assert number_of(two, "inserted") == 44

    run_with_db(scenario)


def test_a_changed_format_error_of_one_match_writes_nothing_for_it_and_the_other_is_saved(
    world: World, migrated_twice: Conn, run_with_db: RunWithDb
) -> None:
    first, second = two_live(world, migrated_twice)
    assert first.source_id and second.source_id
    adapter = ScriptedEvents(real_list())
    adapter.answers(first.source_id, SourceFormatError(Source.FLASHSCORE, "made up"))

    async def scenario(database: Database) -> None:
        handler = make_handler(ProbeDatabase(database), adapter)
        one = await run_at(handler, 1)
        assert number_of(one, "errors_changed_format") == 1 and number_of(one, "inserted") == 22
        assert {key[0] for key in table(migrated_twice)} == {second.match_id}

    run_with_db(scenario)


# ---- mismatch ----------------------------------------------------------------------------------


def test_a_goals_versus_score_mismatch_is_reported_after_the_configured_runs_and_only_once(
    world: World, migrated_twice: Conn, run_with_db: RunWithDb
) -> None:
    """MADE UP: the stored score of the match is wrong (4-6) while the real list has 5-6 goals."""
    set_score(migrated_twice, world.real.match_id, (4, 6))
    adapter = ScriptedEvents(real_list())
    reported: list[int] = []
    counted: list[int] = []

    async def scenario(database: Database) -> None:
        handler = make_handler(ProbeDatabase(database), adapter, mismatch_polls=3)
        stored: Table = {}
        for step in range(1, 8):
            result = await run_at(handler, step)
            reported.append(number_of_or_zero(result.summary, "flag_goals_vs_score_problem"))
            counted.append(number_of(result, "mismatch_counted"))
            if step == 1:
                stored = table(migrated_twice)
                assert len(stored) == 22
            assert table(migrated_twice) == stored  # it changes nothing in the table
            assert result.outcome is JobOutcome.OK
        assert number_of(result, "mismatch_in_problem") == 1
        assert match_row(migrated_twice, world.real.match_id)[2:4] == (4, 6)  # score untouched

    run_with_db(scenario)
    assert reported == [0, 0, 1, 0, 0, 0, 0]  # only after the 3rd run, only once
    assert counted == [1] * 7
    print(f"MISMATCH: reported per run {reported}")


def number_of_or_zero(summary: Mapping[str, int | str], name: str) -> int:
    value = summary.get(name, 0)
    assert isinstance(value, int)
    return value


def test_the_summary_and_the_log_hold_no_name_url_or_secret(
    world: World, migrated_twice: Conn, test_database_url: str, run_with_db: RunWithDb
) -> None:
    adapter, _replay = real_events_adapter()
    texts: list[str] = []

    async def scenario(database: Database) -> None:
        handler = make_handler(ProbeDatabase(database), adapter)
        for step in (1, 2):
            texts.append(repr((await run_at(handler, step)).summary))

    run_with_db(scenario)
    joined = " ".join(texts)
    assert test_database_url not in joined
    assert not re.search(r"https?://", joined)
    assert "Atl. Madrid" not in joined and "Betis" not in joined


@pytest.mark.parametrize("count", [2, 12])
def test_queries_per_run_with_two_and_with_twelve_live_matches(
    count: int, world: World, migrated_twice: Conn, run_with_db: RunWithDb
) -> None:
    """MADE UP: `count` live matches (the real match is put outside the grace time). The queries of
    a run do not grow with the number of matches: one read of matches, one read of events, one
    write transaction (none when nothing changed)."""
    set_state(
        migrated_twice,
        world.real.match_id,
        status=MatchStatus.FINISHED,
        score=REAL_GOALS,
        updated_at=RUN_AT - timedelta(hours=1),
    )
    for index in range(count):
        add_live(migrated_twice, world.real, f"live-{index:02d}", 40 + index)
    adapter = ScriptedEvents(real_list())
    lines: list[str] = []

    async def scenario(database: Database) -> None:
        probing = ProbeDatabase(database)
        handler = make_handler(probing, adapter)
        first = await run_at(handler, 1)
        first_probe = probing.take()
        assert number_of(first, "inserted") == 22 * count
        assert first_probe.numbers() == (1, 1, 1)
        second = await run_at(handler, 2)
        second_probe = probing.take()
        assert number_of(second, "no_change") == 22 * count
        assert second_probe.numbers() == (1, 1, 0) and second_probe.write_statements == 0
        lines.append(
            f"{count} matches: run 1 reads {first_probe.matches_reads}+{first_probe.events_reads}, "
            f"write transactions {first_probe.write_transactions}, write statements "
            f"{first_probe.write_statements}, connections {first_probe.connections}; run 2 reads "
            f"{second_probe.matches_reads}+{second_probe.events_reads}, write transactions "
            f"{second_probe.write_transactions}"
        )

    run_with_db(scenario)
    assert len(adapter.calls) == 2 * count
    print("QUERIES " + lines[0])
