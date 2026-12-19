"""The VAR and update flows end to end on a real PostgreSQL (A14c step 4).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Every test runs the full loop, read
(`read_stored_events`), decide (`decide_event_updates`, with the `EventHoldState` carried from poll
to poll), save (`save_event_decisions`), on a database after ALL migrations.

What is REAL: the finished match Atletico Madrid v Real Betis (built by the real `load_fixtures`
from the real La Liga fixtures page) and its 22 events of each source, parsed by the real parsers.
What is MADE UP, and labeled in each test: every change over time (a goal missing, an assist
added, a name or colour corrected). No real disallowed goal and no real changing list exists. The
final score 5-6 is an EXTERNAL HINT; after a made-up void the test passes the matching made-up
score. The stored match row holds no score, so the score is passed to the decision function.

Proof of "nothing written": the whole table (every column, `xmin` and `updated_at` of every row) is
equal before and after. Every real sample is hashed before and after the module.
"""

from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Any

import pytest

from fanfeed.config.event_update import EventUpdateSettings
from fanfeed.db.pool import Database
from fanfeed.domain.enums import CardColour, EventType, Source
from fanfeed.sources.records import EventRecord
from fanfeed.validate.event_identity import event_dedupe_keys
from fanfeed.validate.event_update_flags import EventFlagCode
from fanfeed.validate.event_update_types import EventAction
from tests.flows.db_kit import (
    LA_LIGA_PAGE,
    Conn,
    DbLoop,
    DbPoll,
    RealMatch,
    Row,
    find_real_match,
    load_real_fixtures,
    rows_of_source,
    table,
    valid_goals,
)
from tests.flows.kit import (
    FIXTURES,
    HINT_SCORE,
    SOURCES,
    corrected,
    goals_of,
    hash_tree,
    parse_real_events,
    poll_time,
    samples_missing,
    without,
)

Table = dict[tuple[str, str], Row]
Scenario = Callable[[Database], Any]


@pytest.fixture(scope="module", autouse=True)
def samples_stay_unchanged() -> Iterator[None]:
    """No test in this module may change a real sample (hashes before and after)."""
    if not FIXTURES.is_dir():
        pytest.skip("tests/fixtures is absent, so there are no samples to protect")
    before = hash_tree()
    yield
    assert hash_tree() == before


@pytest.fixture
def real_match(migrated: Conn, test_database_url: str) -> RealMatch:
    reason = samples_missing()
    if reason is None and not (FIXTURES / "flashscore" / LA_LIGA_PAGE).is_file():
        reason = f"real sample {LA_LIGA_PAGE} is absent"
    if reason is not None:
        pytest.skip(reason)
    migrated.execute("SET TIME ZONE 'UTC'")
    load_real_fixtures(test_database_url)
    return find_real_match(migrated)


def _make_loop(
    database: Database,
    check: Conn,
    match: RealMatch,
    source: Source,
    settings: EventUpdateSettings | None = None,
) -> DbLoop:
    loop = DbLoop(database, check, match, parse_real_events(source), source)
    if settings is not None:
        loop.settings = settings
    return loop


def changed_rows(before: Table, after: Table) -> set[tuple[str, str]]:
    """The rows that are new or differ (any column, `xmin` included). A row never disappears."""
    assert set(before) <= set(after), "a row was deleted"
    return {key for key in after if before.get(key) != after[key]}


def changed_columns(before: Row, after: Row) -> set[str]:
    return {name for name in after if before.get(name) != after[name]}


def agree(
    check: Conn, match: RealMatch, source: Source, poll: DbPoll, score: tuple[int, int]
) -> None:
    """The stored VALID goals per team equal the score given to the decision function, and the
    consistency report of that decision agrees."""
    assert valid_goals(check, source, match) == (*score, 0)
    report = poll.done.result.consistency
    assert report is not None
    assert (report.home_score, report.away_score) == score
    assert report.consistent is True and report.flag is None


def after_void(side: str) -> tuple[int, int]:
    """MADE UP: the score the test passes once one real goal of `side` is voided."""
    home, away = HINT_SCORE
    return (home - 1, away) if side == "home" else (home, away - 1)


def key_of(loop: DbLoop, records: tuple[EventRecord, ...], record: EventRecord) -> tuple[str, str]:
    """The (match, dedupe key) of one record, from the real key function."""
    return loop.match.match_id, event_dedupe_keys(loop.context(), records)[records.index(record)]


def stamp(row: Row, column: str) -> datetime | None:
    value = row[column]
    return None if value is None else datetime.fromisoformat(value)


# ---- VAR flow ---------------------------------------------------------------------------------


@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("side", ["home", "away"])
def test_var_flow_insert_hold_void_quiet_hold_reinstate_quiet_on_a_real_database(
    source: Source,
    side: str,
    real_match: RealMatch,
    migrated: Conn,
    run_with_db: Callable[[Scenario], None],
) -> None:
    events = parse_real_events(source)
    everything = events.records
    name = events.home_name if side == "home" else events.away_name
    gone = goals_of(everything, name)[0]  # MADE UP: this real goal is "disallowed by VAR"
    short = without(everything, gone)
    reduced = after_void(side)
    lines: list[str] = []

    async def scenario(database: Database) -> None:
        loop = _make_loop(database, migrated, real_match, source)
        key = key_of(loop, everything, gone)

        # poll 1: the real events are inserted, all of them
        first = await loop.poll(everything)
        assert first.report.inserted == 22 and first.report.written == 22
        stored = table(migrated)
        assert len(stored) == 22
        agree(migrated, real_match, source, first, HINT_SCORE)
        lines.append(f"1 insert all: reads {first.reads}, writes {first.writes}")
        assert (first.reads, first.writes) == (1, 1)

        # poll 2: the goal is missing (MADE UP): HELD, nothing is written
        held = await loop.poll(short)
        assert (held.report.held, held.report.written) == (1, 0)
        assert held.report.held_flags == ((EventFlagCode.EVENT_VANISHED, 1),)
        assert table(migrated) == stored  # every column, `xmin` and `updated_at`
        agree(migrated, real_match, source, held, HINT_SCORE)
        lines.append(f"2 hold: reads {held.reads}, writes {held.writes}")
        assert (held.reads, held.writes) == (1, 0)

        # poll 3: the confirming poll: the goal is VOIDED, the row stays
        voided = await loop.poll(short, reduced)
        assert (voided.report.voided, voided.report.written) == (1, 1)
        after_void_table = table(migrated)
        assert changed_rows(stored, after_void_table) == {key}  # the other rows are untouched
        row = after_void_table[key]
        assert row["status"] == "voided" and stamp(row, "voided_at") == poll_time(3)
        assert stamp(row, "updated_at") == poll_time(3)
        assert changed_columns(stored[key], row) == {"status", "voided_at", "updated_at", "xmin"}
        assert len(after_void_table) == 22
        agree(migrated, real_match, source, voided, reduced)  # the valid count dropped by one
        lines.append(f"3 void: reads {voided.reads}, writes {voided.writes}")
        assert (voided.reads, voided.writes) == (1, 1)

        # poll 4: identical poll: writes NOTHING
        quiet = await loop.poll(short, reduced)
        assert quiet.report.written == 0
        assert {d.action for d in quiet.done.decisions} == {EventAction.NO_CHANGE}
        assert table(migrated) == after_void_table
        agree(migrated, real_match, source, quiet, reduced)
        lines.append(f"4 identical: reads {quiet.reads}, writes {quiet.writes}")
        assert (quiet.reads, quiet.writes) == (1, 0)

        # poll 5: the goal is back (MADE UP): HELD
        back = await loop.poll(everything, reduced)
        assert (back.report.held, back.report.written) == (1, 0)
        assert back.report.held_flags == ((EventFlagCode.EVENT_REINSTATED_PENDING, 1),)
        assert table(migrated) == after_void_table
        agree(migrated, real_match, source, back, reduced)
        lines.append(f"5 hold reinstate: reads {back.reads}, writes {back.writes}")
        assert (back.reads, back.writes) == (1, 0)

        # poll 6: the confirming poll: REINSTATED (status valid, voided_at cleared)
        reinstated = await loop.poll(everything)
        assert (reinstated.report.reinstated, reinstated.report.written) == (1, 1)
        after_reinstate = table(migrated)
        assert changed_rows(after_void_table, after_reinstate) == {key}
        row = after_reinstate[key]
        assert row["status"] == "valid" and row["voided_at"] is None
        assert stamp(row, "updated_at") == poll_time(6)
        assert len(after_reinstate) == 22
        agree(migrated, real_match, source, reinstated, HINT_SCORE)
        lines.append(f"6 reinstate: reads {reinstated.reads}, writes {reinstated.writes}")
        assert (reinstated.reads, reinstated.writes) == (1, 1)

        # poll 7: identical poll: writes NOTHING
        again = await loop.poll(everything)
        assert again.report.written == 0 and table(migrated) == after_reinstate
        agree(migrated, real_match, source, again, HINT_SCORE)
        lines.append(f"7 identical: reads {again.reads}, writes {again.writes}")
        assert (again.reads, again.writes) == (1, 0)
        assert not loop.hold_state.holds

    run_with_db(scenario)
    print(f"VAR FLOW {source.value} {side}: " + " | ".join(lines))


# ---- glitch flow ------------------------------------------------------------------------------


@pytest.mark.parametrize("source", SOURCES)
def test_glitch_flow_a_goal_gone_for_one_poll_is_held_then_cleared_and_no_row_changes(
    source: Source,
    real_match: RealMatch,
    migrated: Conn,
    run_with_db: Callable[[Scenario], None],
) -> None:
    events = parse_real_events(source)
    everything = events.records
    gone = goals_of(everything, events.home_name)[2]  # MADE UP: gone for exactly one poll

    async def scenario(database: Database) -> None:
        loop = _make_loop(database, migrated, real_match, source)
        await loop.poll(everything)
        stored = table(migrated)

        held = await loop.poll(without(everything, gone))
        assert (held.report.held, held.report.written) == (1, 0)
        assert table(migrated) == stored and loop.hold_state.holds

        cleared = await loop.poll(everything)  # the goal is back
        assert (cleared.report.held, cleared.report.written) == (0, 0)
        key = key_of(loop, everything, gone)[1]
        assert any(
            EventFlagCode.HOLD_CLEARED in d.flag_codes
            for d in cleared.done.decisions
            if d.dedupe_key == key
        )
        assert not loop.hold_state.holds
        assert table(migrated) == stored  # nothing was ever written, no row changed
        agree(migrated, real_match, source, cleared, HINT_SCORE)

        # The cleared hold leaves nothing behind: the next vanishing is a NEW hold, not a void.
        again = await loop.poll(without(everything, gone))
        assert (again.report.held, again.report.voided, again.report.written) == (1, 0, 0)
        assert table(migrated) == stored

    run_with_db(scenario)


# ---- empty list -------------------------------------------------------------------------------


@pytest.mark.parametrize("source", SOURCES)
def test_an_empty_list_is_held_repeated_empty_lists_void_nothing_and_a_normal_list_clears_it(
    source: Source,
    real_match: RealMatch,
    migrated: Conn,
    run_with_db: Callable[[Scenario], None],
) -> None:
    everything = parse_real_events(source).records

    async def scenario(database: Database) -> None:
        loop = _make_loop(database, migrated, real_match, source)
        await loop.poll(everything)
        stored = table(migrated)

        first = await loop.poll([])  # MADE UP: the source answers with no events at all
        assert (first.report.held, first.report.written) == (22, 0)
        assert first.report.held_flags == (
            (EventFlagCode.EMPTY_EVENT_LIST, 22),
            (EventFlagCode.EVENT_VANISHED, 22),
        )
        assert table(migrated) == stored and first.reads == 1 and first.writes == 0
        for _ in range(6):  # repeated empty lists never void anything
            repeat = await loop.poll([])
            assert (repeat.report.voided, repeat.report.written) == (0, 0)
            assert table(migrated) == stored
        loop.polls += 40  # MADE UP: an empty poll 20 minutes later, holds older than the expiry
        late = await loop.poll([])
        assert late.report.voided == 0 and late.report.written == 0
        assert table(migrated) == stored
        assert {r["status"] for r in table(migrated).values()} == {"valid"}

        normal = await loop.poll(everything)  # a normal list clears the hold
        assert (normal.report.held, normal.report.written) == (0, 0)
        assert not loop.hold_state.holds and table(migrated) == stored
        agree(migrated, real_match, source, normal, HINT_SCORE)

    run_with_db(scenario)


# ---- update flow ------------------------------------------------------------------------------


def test_update_flow_flashscore_assist_name_correction_and_withdrawn_assist(
    real_match: RealMatch, migrated: Conn, run_with_db: Callable[[Scenario], None]
) -> None:
    """Flashscore keys every event by the source's own INCIDENT id (real ids from the sample), so
    a content change under the same id is an update and the key never moves."""
    events = parse_real_events(Source.FLASHSCORE)
    everything = list(events.records)
    penalty = everything[5]  # the real 81' goal with no assist
    scorer = everything[3]
    assert penalty.type is EventType.GOAL and penalty.assist_player_name is None
    assert penalty.source_event_id and scorer.source_event_id

    async def scenario(database: Database) -> None:
        loop = _make_loop(database, migrated, real_match, Source.FLASHSCORE)
        records = tuple(everything)
        penalty_key = key_of(loop, records, penalty)
        scorer_key = key_of(loop, records, scorer)
        await loop.poll(everything)
        stored = table(migrated)

        # MADE UP: an assist appears (a real team-mate name of the same sample)
        with_assist = list(everything)
        with_assist[5] = corrected(penalty, assist_player_name="Baena A.")
        done = await loop.poll(with_assist)
        assert (done.report.updated, done.report.written) == (1, 1)
        after = table(migrated)
        assert changed_rows(stored, after) == {penalty_key}
        assert changed_columns(stored[penalty_key], after[penalty_key]) == {
            "assist_player_name",
            "updated_at",
            "xmin",
        }
        assert after[penalty_key]["assist_player_name"] == "Baena A."
        assert stamp(after[penalty_key], "updated_at") == poll_time(2)
        assert after[penalty_key]["source_event_id"] == penalty.source_event_id
        assert (done.reads, done.writes) == (1, 1)

        same = await loop.poll(with_assist)  # the second identical poll writes nothing
        assert same.report.written == 0 and table(migrated) == after
        assert (same.reads, same.writes) == (1, 0)

        # MADE UP: a player name is corrected under the same incident id; the key is kept
        renamed = list(with_assist)
        renamed[3] = corrected(scorer, player_name="David Jonathan")
        done = await loop.poll(renamed)
        assert (done.report.updated, done.report.written) == (1, 1)
        corrected_table = table(migrated)
        assert changed_rows(after, corrected_table) == {scorer_key}
        assert changed_columns(after[scorer_key], corrected_table[scorer_key]) == {
            "player_name",
            "updated_at",
            "xmin",
        }
        assert corrected_table[scorer_key]["dedupe_key"] == scorer_key[1]
        assert corrected_table[scorer_key]["source_event_id"] == scorer.source_event_id
        again = await loop.poll(renamed)
        assert again.report.written == 0 and table(migrated) == corrected_table

        # MADE UP: the assist is withdrawn again (empty is a real value)
        withdrawn = list(renamed)
        withdrawn[5] = penalty
        done = await loop.poll(withdrawn)
        assert (done.report.updated, done.report.written) == (1, 1)
        last = table(migrated)
        assert last[penalty_key]["assist_player_name"] is None
        assert changed_rows(corrected_table, last) == {penalty_key}
        assert len(last) == 22
        final = await loop.poll(withdrawn)
        assert final.report.written == 0 and table(migrated) == last

    run_with_db(scenario)


@pytest.mark.parametrize("source", SOURCES)
def test_update_flow_a_card_colour_correction_updates_only_the_colour_in_both_sources(
    source: Source,
    real_match: RealMatch,
    migrated: Conn,
    run_with_db: Callable[[Scenario], None],
) -> None:
    events = parse_real_events(source)
    everything = list(events.records)
    index = next(i for i, r in enumerate(everything) if r.type is EventType.CARD)
    card = everything[index]

    async def scenario(database: Database) -> None:
        loop = _make_loop(database, migrated, real_match, source)
        key = key_of(loop, events.records, card)
        await loop.poll(everything)
        stored = table(migrated)
        changed = list(everything)
        changed[index] = corrected(card, colour=CardColour.RED)  # MADE UP
        done = await loop.poll(changed)
        assert (done.report.updated, done.report.written) == (1, 1)
        after = table(migrated)
        assert changed_rows(stored, after) == {key}
        assert changed_columns(stored[key], after[key]) == {"colour", "updated_at", "xmin"}
        assert after[key]["colour"] == "red"
        same = await loop.poll(changed)
        assert same.report.written == 0 and table(migrated) == after

    run_with_db(scenario)


# ---- restart ----------------------------------------------------------------------------------


@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("confirm", [2, 3])
def test_restart_in_the_middle_of_a_hold_voids_only_after_the_configured_polls_after_it(
    source: Source,
    confirm: int,
    real_match: RealMatch,
    migrated: Conn,
    run_with_db: Callable[[Scenario], None],
) -> None:
    events = parse_real_events(source)
    everything = events.records
    gone = goals_of(everything, events.away_name)[1]  # MADE UP
    short = without(everything, gone)
    settings = EventUpdateSettings(event_vanish_confirm_polls=confirm)

    async def scenario(database: Database) -> None:
        loop = _make_loop(database, migrated, real_match, source, settings)
        key = key_of(loop, everything, gone)
        await loop.poll(everything)
        stored = table(migrated)

        for _ in range(confirm - 1):  # one poll short of the void
            assert (await loop.poll(short)).report.written == 0
        assert loop.hold_state.holds and table(migrated) == stored
        loop.restart()  # the hold state is lost, as after a service restart

        for _ in range(confirm - 1):  # the count starts again: nothing is voided early
            done = await loop.poll(short)
            assert done.report.written == 0 and done.report.voided == 0
            assert table(migrated) == stored  # no wrong value is ever written
        final = await loop.poll(short)
        assert (final.report.voided, final.report.written) == (1, 1)
        after = table(migrated)
        assert changed_rows(stored, after) == {key} and after[key]["status"] == "voided"
        assert len(after) == 22

    run_with_db(scenario)


@pytest.mark.parametrize("source", SOURCES)
def test_restart_in_the_middle_of_a_reinstate_hold_reinstates_only_after_the_full_count(
    source: Source,
    real_match: RealMatch,
    migrated: Conn,
    run_with_db: Callable[[Scenario], None],
) -> None:
    events = parse_real_events(source)
    everything = events.records
    gone = goals_of(everything, events.home_name)[0]  # MADE UP
    short = without(everything, gone)

    async def scenario(database: Database) -> None:
        loop = _make_loop(database, migrated, real_match, source)
        key = key_of(loop, everything, gone)
        await loop.poll(everything)
        await loop.poll(short)
        await loop.poll(short)
        voided = table(migrated)
        assert voided[key]["status"] == "voided"

        assert (await loop.poll(everything, after_void("home"))).report.held == 1
        loop.restart()
        again = await loop.poll(everything, after_void("home"))  # held again from the start
        assert (again.report.held, again.report.written) == (1, 0)
        assert table(migrated) == voided
        done = await loop.poll(everything)
        assert (done.report.reinstated, done.report.written) == (1, 1)
        assert table(migrated)[key]["status"] == "valid"

    run_with_db(scenario)


# ---- both sources -----------------------------------------------------------------------------


@pytest.mark.parametrize("victim", SOURCES)
def test_a_var_style_removal_in_one_source_never_touches_the_rows_of_the_other_source(
    victim: Source,
    real_match: RealMatch,
    migrated: Conn,
    run_with_db: Callable[[Scenario], None],
) -> None:
    other = Source.SCORES365 if victim is Source.FLASHSCORE else Source.FLASHSCORE
    victim_events = parse_real_events(victim)
    other_events = parse_real_events(other)
    gone = goals_of(victim_events.records, victim_events.home_name)[0]  # MADE UP
    short = without(victim_events.records, gone)
    reduced = after_void("home")

    async def scenario(database: Database) -> None:
        # One hold state per source, as the rules ask (each loop keeps its own).
        victim_loop = _make_loop(database, migrated, real_match, victim)
        other_loop = _make_loop(database, migrated, real_match, other)
        await victim_loop.poll(victim_events.records)
        await other_loop.poll(other_events.records)
        both = table(migrated)
        assert len(both) == 44
        other_rows = rows_of_source(migrated, other)
        key = key_of(victim_loop, victim_events.records, gone)

        steps = [
            (short, HINT_SCORE),  # hold
            (short, reduced),  # void
            (short, reduced),  # identical
            (victim_events.records, reduced),  # reinstate pending
            (victim_events.records, HINT_SCORE),  # reinstate
            (victim_events.records, HINT_SCORE),  # identical
        ]
        for number, (records, score) in enumerate(steps, start=2):
            done = await victim_loop.poll(records, score)
            polled = await other_loop.poll(other_events.records)  # the other source polls too
            assert polled.report.written == 0 and polled.report.no_change == 22
            assert rows_of_source(migrated, other) == other_rows  # `xmin` of every row equal
            agree(migrated, real_match, victim, done, score)
            agree(migrated, real_match, other, polled, HINT_SCORE)
            assert len(table(migrated)) == 44
            assert key in table(migrated), number
        assert table(migrated)[key]["status"] == "valid"
        assert changed_rows(both, table(migrated)) == {key}  # only the victim's goal, twice changed

    run_with_db(scenario)


# ---- the number of queries --------------------------------------------------------------------


def test_queries_per_poll_stay_within_one_read_and_one_transaction_of_at_most_four_statements(
    real_match: RealMatch, migrated: Conn, run_with_db: Callable[[Scenario], None]
) -> None:
    events = parse_real_events(Source.FLASHSCORE)
    everything = list(events.records)
    away_goal = goals_of(events.records, events.away_name)[0]
    home_goal = goals_of(events.records, events.home_name)[0]
    penalty = everything[5]
    # MADE UP: a new yellow card under a new incident id, from a real card record.
    real_card = next(r for r in everything if r.type is EventType.CARD)
    extra = corrected(
        real_card, minute=12, player_name="Made Up Player", source_event_id="made-up-incident-1"
    )
    numbers: dict[str, tuple[int, int]] = {}

    async def scenario(database: Database) -> None:
        loop = _make_loop(database, migrated, real_match, Source.FLASHSCORE)
        first = await loop.poll(everything)
        numbers["insert all 22 events"] = (first.reads, first.writes)
        quiet = await loop.poll(everything)
        numbers["no change"] = (quiet.reads, quiet.writes)
        short = without(events.records, home_goal)
        await loop.poll(short)
        voided = await loop.poll(short)
        assert voided.report.voided == 1
        numbers["void one"] = (voided.reads, voided.writes)

        # Prepare ALL FOUR kinds for one poll. Poll 5: the home goal is back (reinstate pending)
        # and an away goal is missing (vanish pending). Poll 6 then reinstates, voids, updates an
        # assist and inserts a new event, all in ONE batch.
        no_away = without(events.records, away_goal)
        pending = await loop.poll(no_away)
        assert (pending.report.held, pending.report.written) == (2, 0)
        before = table(migrated)
        mixed = list(no_away)
        mixed[mixed.index(penalty)] = corrected(penalty, assist_player_name="Baena A.")
        mixed.append(extra)
        done = await loop.poll(mixed)
        report = done.report
        assert (report.inserted, report.updated, report.voided, report.reinstated) == (1, 1, 1, 1)
        numbers["all four kinds"] = (done.reads, done.writes)
        assert len(changed_rows(before, table(migrated))) == 4

    run_with_db(scenario)
    print("QUERIES PER POLL (read queries, write statements):", numbers)
    for name, (reads, writes) in numbers.items():
        assert reads == 1, name
        assert writes <= 4, name
    assert numbers["insert all 22 events"] == (1, 1)
    assert numbers["no change"] == (1, 0)
    assert numbers["void one"] == (1, 1)
    assert numbers["all four kinds"] == (1, 4)
