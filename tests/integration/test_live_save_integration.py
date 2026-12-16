"""The live save step and the fixtures refresh guard on a real PostgreSQL (A12 step 1).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Every test starts from an empty
database to which the REAL migrations are applied. Kinds of data, each marked:
- REAL: the two league-page fixtures samples (replayed through the A07 parser, the A08a
  normalizer and the A08b save step, exactly as the load command does) and the LIVE-tab day feed
  of 2026-12-13 15:38 UTC (parsed by `parse_live_states`). Tests that need them skip with a reason
  when a file is absent.
- DERIVED: the A11 decisions are what the real `decide_live_update` returns for the real records
  and the stored state of the loaded fixtures.
- MADE UP: the minute and added time (no real feed carries one), the edited updates that go
  straight to the repository, and the numbers of the query-count test.
The sample files are hashed before and after the module and must not change.
"""

import hashlib
from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import psycopg
import pytest

from fanfeed.db.fixture_store import DatabaseFixtureStore
from fanfeed.db.live_store import DatabaseLiveStore
from fanfeed.db.match_lookup import DatabaseMatchLookup
from fanfeed.db.pool import Database
from fanfeed.db.repositories import (
    Connection,
    MatchContentUpdate,
    update_match_contents,
)
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import DatabaseConstraintError, DatabaseQueryError
from fanfeed.matching.alias_loader import load_alias_matcher
from fanfeed.normalize.fixtures import NormalizedFixtures, normalize_fixtures
from fanfeed.pipeline.save_fixtures import SaveReport, apply_plan, decide_save, save_fixtures
from fanfeed.pipeline.save_live import (
    QUERIES_PER_LIVE_POLL,
    LiveSaveReport,
    read_live_inputs,
    save_live_decisions,
)
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.flashscore.live_state_parser import parse_live_states
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord, LiveStateRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.validate.live_update import decide_live_update
from fanfeed.validate.live_update_types import (
    FieldChange,
    HoldState,
    LiveAction,
    LiveDecision,
    LiveField,
    LiveUpdateResult,
)
from tests.unit.day_feed_raw_helpers import LIVE_TAB
from tests.unit.live_update_helpers import SETTINGS

Conn = psycopg.Connection[Any]
Runner = Callable[[Callable[[Database], Awaitable[None]]], None]

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = ROOT / "supabase" / "migrations"
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
LEAGUE_IDS = {PREMIER_LEAGUE_KEY: "premier-league", LA_LIGA_KEY: "la-liga"}
NOW = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
LOAD_AT = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
CAPTURED = datetime(2026, 12, 13, 15, 38, 24, tzinfo=UTC)  # the capture time of the live tab
LIVE_AT = CAPTURED + timedelta(seconds=5)
LATER_AT = CAPTURED + timedelta(hours=1)
# The live tab holds 9 matches of our leagues (A10a): 4 live, 2 finished, 3 not started.
LIVE_TAB_MATCHES = 9
S = MatchStatus


def hash_folder(folder: Path) -> dict[str, str]:
    if not folder.is_dir():
        return {}
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.iterdir())
        if path.is_file()
    }


@pytest.fixture(scope="module", autouse=True)
def files_unchanged() -> Iterator[None]:
    """Hash the real samples and the migrations before and after this module."""
    before = {"samples": hash_folder(SAMPLES), "migrations": hash_folder(MIGRATIONS_DIR)}
    yield
    after = {"samples": hash_folder(SAMPLES), "migrations": hash_folder(MIGRATIONS_DIR)}
    assert after == before


@pytest.fixture(scope="module", autouse=True)
def clean_up_after_module(test_database_url: str) -> Iterator[None]:
    yield
    with psycopg.connect(test_database_url, autocommit=True) as connection:
        for table, delete in (
            ("source_mappings", "DELETE FROM public.source_mappings"),
            ("matches", "DELETE FROM public.matches"),
        ):
            exists = connection.execute("SELECT to_regclass(%s) IS NOT NULL", (f"public.{table}",))
            row = exists.fetchone()
            if row is not None and row[0]:
                connection.execute(delete)


def skip_without_real_files() -> None:
    for name in (*PAGES.values(), LIVE_TAB):
        if not (SAMPLES / name).is_file():
            pytest.skip(f"real sample {name} is not in tests/fixtures/flashscore")


class CountingConnection:
    """Wraps an open connection and counts the cursors the repository opens (one per query)."""

    def __init__(self, inner: Connection) -> None:
        self._inner = inner
        self.statements = 0

    def cursor(self, *args: Any, **kwargs: Any) -> Any:
        self.statements += 1
        return self._inner.cursor(*args, **kwargs)

    def transaction(self) -> Any:
        return self._inner.transaction()


async def fetch_and_parse() -> dict[str, ParseResult[FixtureRecord]]:
    results: dict[str, ParseResult[FixtureRecord]] = {}
    for league_key, file_name in PAGES.items():
        url = build_fixtures_url(league_key)
        selection = ReplaySelection(file_name=file_name)
        fetcher = ReplayFetcher(SAMPLES.parent, Source.FLASHSCORE, routes={url: selection})
        raw = await fetcher.fetch(FetchRequest(source=Source.FLASHSCORE, url=url, expect="html"))
        results[league_key] = parse_fixtures(raw, league_key)
    return results


async def normalized(
    db: Database, league_key: str, parsed: ParseResult[FixtureRecord]
) -> NormalizedFixtures:
    async with db.connection() as conn:
        matcher = await load_alias_matcher(conn)
        return await normalize_fixtures(
            parsed,
            league_key=league_key,
            league_ids=LEAGUE_IDS,
            matcher=matcher,
            lookup=DatabaseMatchLookup(conn),
            now=NOW,
        )


async def refresh_fixtures(db: Database, *, at: datetime) -> dict[str, SaveReport]:
    """The fixtures refresh as A08b does it: replay the real league pages and save each league."""
    reports: dict[str, SaveReport] = {}
    parsed = await fetch_and_parse()
    for league_key, result in parsed.items():
        league = await normalized(db, league_key, result)
        async with db.connection() as conn:
            reports[league_key] = await save_fixtures(DatabaseFixtureStore(conn), league, now=at)
    return reports


def live_tab_records() -> tuple[LiveStateRecord, ...]:
    raw = RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/day-feed",
        status=200,
        headers={"content-type": "text/plain"},
        body=(SAMPLES / LIVE_TAB).read_bytes(),
        fetched_at=CAPTURED,
        elapsed_ms=0,
    )
    parsed = parse_live_states(raw)
    assert parsed.warnings == ()
    return parsed.records


async def poll(
    db: Database, records: Sequence[LiveStateRecord], *, at: datetime, statements: list[int]
) -> tuple[LiveUpdateResult, LiveSaveReport]:
    """One live poll as the step 2 handler will make it: read, decide (A11), save."""
    async with db.connection() as conn:
        counting = CountingConnection(conn)
        store = DatabaseLiveStore(cast(Connection, counting))
        async with store.transaction():
            inputs = await read_live_inputs(store, Source.FLASHSCORE, [r.match_id for r in records])
            result = decide_live_update(
                dict(inputs.stored),
                records,
                dict(inputs.id_map),
                HoldState(),
                [],
                at,
                SETTINGS,
            )
            report = await save_live_decisions(
                store, result.decisions, source=Source.FLASHSCORE, now=at
            )
        statements.append(counting.statements)
    return result, report


def rows(conn: Conn, ids: Sequence[str]) -> dict[str, tuple[Any, ...]]:
    """Whole rows with their version (xmin) and updated_at, keyed by id."""
    found = conn.execute(
        "SELECT id, league_id, home_team_id, away_team_id, kickoff, status, minute, added_time, "
        "home_score, away_score, source, updated_at, xmin::text FROM public.matches "
        "WHERE id = ANY(%s) ORDER BY id",
        (list(ids),),
    ).fetchall()
    return {row[0]: row for row in found}


def internal_ids(conn: Conn, source_ids: Sequence[str]) -> dict[str, str]:
    found = conn.execute(
        "SELECT source_id, match_id FROM public.source_mappings "
        "WHERE source = 'flashscore' AND kind = 'match' AND source_id = ANY(%s)",
        (list(source_ids),),
    ).fetchall()
    return {source_id: match_id for source_id, match_id in found}


# ---- the real live tab on the real loaded fixtures -----------------------------------------------


def test_live_save_real_live_tab_applies_once_and_a_second_identical_apply_writes_nothing(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_files()
    records = live_tab_records()
    assert len(records) == LIVE_TAB_MATCHES
    outcome: dict[str, Any] = {}

    async def scenario(db: Database) -> None:
        await refresh_fixtures(db, at=LOAD_AT)
        mapped = internal_ids(migrated, [r.match_id for r in records])
        outcome["mapped"] = mapped
        outcome["before"] = rows(migrated, list(mapped.values()))
        first_statements: list[int] = []
        outcome["first"] = await poll(db, records, at=LIVE_AT, statements=first_statements)
        outcome["first_statements"] = first_statements
        outcome["after_first"] = rows(migrated, list(mapped.values()))
        # The SAME decisions again, handed straight to the save step (a repeated update).
        async with db.connection() as conn:
            store = DatabaseLiveStore(conn)
            outcome["second_direct"] = await save_live_decisions(
                store, outcome["first"][0].decisions, source=Source.FLASHSCORE, now=LATER_AT
            )
        outcome["after_second_direct"] = rows(migrated, list(mapped.values()))
        # And a whole second poll of the same feed: the rules now say no_change for every match.
        second_statements: list[int] = []
        outcome["second"] = await poll(db, records, at=LATER_AT, statements=second_statements)
        outcome["second_statements"] = second_statements
        outcome["after_second"] = rows(migrated, list(mapped.values()))

    run_with_db(scenario)
    mapped = outcome["mapped"]
    # How many real records matched a stored match (REAL ids, REAL stored fixtures).
    print(f"\nlive tab records: {len(records)}, matched to stored matches: {len(mapped)}")
    assert len(mapped) == LIVE_TAB_MATCHES
    first_result, first_report = outcome["first"]
    actions = [d.action for d in first_result.decisions]
    live_ids = {
        r.match_id for r in records if r.status is S.LIVE
    }  # the four live games of the real feed
    assert len(live_ids) == 4
    assert LiveAction.HOLD not in actions and LiveAction.SKIP not in actions
    assert first_report.updated == actions.count(LiveAction.APPLY)
    assert first_report.updated == 6  # 4 live and 2 finished (A11 real sample test: 6 apply)
    print(f"first poll: {first_report}")

    before, after = outcome["before"], outcome["after_first"]
    for record in records:
        match_id = mapped[record.match_id]
        old, new = before[match_id], after[match_id]
        # kickoff, league, teams never change (columns 1 to 4).
        assert old[1:5] == new[1:5]
        if record.status is S.NOT_STARTED:
            assert old == new  # no write at all: same xmin, same updated_at
        else:
            assert new[5] == record.status.value
            assert (new[8], new[9]) == (record.home_score, record.away_score)
            assert (new[6], new[7]) == (None, None)  # no minute, no added time were invented
            assert new[10] == "flashscore"
            assert new[11] == LIVE_AT and old[11] != new[11]
            assert old[12] != new[12]  # a new row version
    # The second identical apply writes nothing: counts, xmin and updated_at.
    direct = outcome["second_direct"]
    print(f"second identical apply: {direct}")
    assert (direct.updated, direct.unchanged) == (0, 6)
    assert outcome["after_second_direct"] == after
    second_result, second_report = outcome["second"]
    assert {d.action for d in second_result.decisions} == {LiveAction.NO_CHANGE}
    assert (second_report.updated, second_report.ignored) == (0, LIVE_TAB_MATCHES)
    assert outcome["after_second"] == after
    # Queries: mapping + live read + update = 3; the second poll makes no update query.
    print(f"statements: {outcome['first_statements']} then {outcome['second_statements']}")
    assert outcome["first_statements"] == [QUERIES_PER_LIVE_POLL]
    assert outcome["second_statements"] == [QUERIES_PER_LIVE_POLL - 1]


def test_live_save_the_live_read_is_one_query_and_matches_the_rows(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_files()
    records = live_tab_records()
    seen: dict[str, Any] = {}

    async def scenario(db: Database) -> None:
        await refresh_fixtures(db, at=LOAD_AT)
        async with db.connection() as conn:
            counting = CountingConnection(conn)
            store = DatabaseLiveStore(cast(Connection, counting))
            inputs = await read_live_inputs(store, Source.FLASHSCORE, [r.match_id for r in records])
            seen["statements"] = counting.statements
            seen["inputs"] = inputs

    run_with_db(scenario)
    inputs = seen["inputs"]
    assert seen["statements"] == 2  # one mapping lookup, one live read
    stored_rows = rows(migrated, list(inputs.id_map.values()))
    assert set(inputs.stored) == set(stored_rows)
    for match_id, state in inputs.stored.items():
        row = stored_rows[match_id]
        assert (state.status.value, state.minute, state.added_time) == (row[5], row[6], row[7])
        assert (state.home_score, state.away_score, state.source.value) == (row[8], row[9], row[10])
        assert state.kickoff_utc == row[4]


# ---- the fixtures refresh guard on real rows -----------------------------------------------------


def test_live_save_a_stale_fixtures_refresh_cannot_undo_live_data(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_files()
    records = live_tab_records()
    seen: dict[str, Any] = {}

    async def scenario(db: Database) -> None:
        await refresh_fixtures(db, at=LOAD_AT)
        seen["mapped"] = internal_ids(migrated, [r.match_id for r in records])
        await poll(db, records, at=LIVE_AT, statements=[])
        seen["live_rows"] = rows(migrated, list(seen["mapped"].values()))
        # The STALE league pages (not_started, no score) are loaded again, as the refresh does.
        seen["reports"] = await refresh_fixtures(db, at=LATER_AT)

    run_with_db(scenario)
    moved = [r for r in records if r.status is not S.NOT_STARTED]
    assert len(moved) == 6
    after = rows(migrated, list(seen["mapped"].values()))
    # Status, minute, scores, updated_at and the row version of every moved match are unchanged.
    assert after == seen["live_rows"]
    for report in seen["reports"].values():
        assert (report.inserted, report.updated, report.mappings_added) == (0, 0, 0)


def test_live_save_the_sql_guard_holds_on_a_real_row_even_for_a_stale_update(
    migrated: Conn, run_with_db: Runner
) -> None:
    """Bypass the pure layer: hand the repository a stale update for a live row and for a
    not-started row. The statement itself must keep live data and still serve not-started rows."""
    skip_without_real_files()
    records = live_tab_records()
    seen: dict[str, Any] = {}

    async def scenario(db: Database) -> None:
        await refresh_fixtures(db, at=LOAD_AT)
        mapped = internal_ids(migrated, [r.match_id for r in records])
        await poll(db, records, at=LIVE_AT, statements=[])
        live_source = next(r.match_id for r in records if r.status is S.LIVE)
        idle_source = next(r.match_id for r in records if r.status is S.NOT_STARTED)
        live_id, idle_id = mapped[live_source], mapped[idle_source]
        live_before = rows(migrated, [live_id, idle_id])
        live_row, idle_row = live_before[live_id], live_before[idle_id]
        stale = MatchContentUpdate(
            live_id, live_row[4], S.NOT_STARTED, None, None, Source.FLASHSCORE, LATER_AT
        )
        async with db.connection() as conn:
            seen["stale_same_kickoff"] = await update_match_contents(conn, [stale])
        seen["after_stale"] = rows(migrated, [live_id])[live_id]
        moved = MatchContentUpdate(
            live_id,
            live_row[4] + timedelta(minutes=30),
            S.NOT_STARTED,
            None,
            None,
            Source.FLASHSCORE,
            LATER_AT,
        )
        async with db.connection() as conn:
            seen["stale_new_kickoff"] = await update_match_contents(conn, [moved])
        seen["after_kickoff"] = rows(migrated, [live_id])[live_id]
        postpone = MatchContentUpdate(
            idle_id,
            idle_row[4] + timedelta(hours=1),
            S.POSTPONED,
            None,
            None,
            Source.FLASHSCORE,
            LATER_AT,
        )
        async with db.connection() as conn:
            seen["idle_update"] = await update_match_contents(conn, [postpone])
        seen["after_idle"] = rows(migrated, [idle_id])[idle_id]
        seen["live_row"], seen["idle_row"] = live_row, idle_row

    run_with_db(scenario)
    live_row, idle_row = seen["live_row"], seen["idle_row"]
    assert seen["stale_same_kickoff"] == 0  # nothing differs for a live row: no write
    assert seen["after_stale"] == live_row
    assert seen["stale_new_kickoff"] == 1  # the kickoff is still updated ...
    after = seen["after_kickoff"]
    assert after[4] == live_row[4] + timedelta(minutes=30)
    assert after[5:11] == live_row[5:11]  # ... but status, minute, added time, scores, source stay
    assert seen["idle_update"] == 1  # a not-started row still follows: kickoff and postponed
    assert seen["after_idle"][4] == idle_row[4] + timedelta(hours=1)
    assert seen["after_idle"][5] == "postponed"


def test_live_save_a_race_between_the_refresh_read_and_its_write_is_safe(
    migrated: Conn, run_with_db: Runner
) -> None:
    """The refresh plans an update for a not-started row; the live step moves the row to live
    before the refresh writes. The refresh must not undo it and must report the race."""
    skip_without_real_files()
    records = live_tab_records()
    seen: dict[str, Any] = {}

    async def scenario(db: Database) -> None:
        await refresh_fixtures(db, at=LOAD_AT)
        live = next(r for r in records if r.status is S.LIVE)
        mapped = internal_ids(migrated, [live.match_id])
        match_id = mapped[live.match_id]
        # The page version that says postponed (a real change for a not-started match).
        parsed = await fetch_and_parse()
        league_key = (
            PREMIER_LEAGUE_KEY if match_id in _ids_of(migrated, "premier-league") else LA_LIGA_KEY
        )
        edited = _with_status(parsed[league_key], live.match_id, S.POSTPONED)
        league = await normalized(db, league_key, edited)
        async with db.connection() as conn:
            store = DatabaseFixtureStore(conn)
            state = await store.read_state(
                Source.FLASHSCORE,
                [f.source_match_id for f in league.to_save],
                [(f.league_id, f.home_team_id, f.away_team_id, f.kickoff) for f in league.to_save],
            )
            plan = decide_save(league, state, now=LATER_AT)
            assert [u.match_id for u in plan.updates] == [match_id]
            # ... the live pipeline writes in between (another connection) ...
            await poll(db, records, at=LIVE_AT, statements=[])
            seen["live_row"] = rows(migrated, [match_id])[match_id]
            try:
                async with store.transaction():
                    await apply_plan(store, plan)
            except DatabaseQueryError as error:
                seen["error"] = error
        seen["after"] = rows(migrated, [match_id])[match_id]

    run_with_db(scenario)
    assert isinstance(seen["error"], DatabaseQueryError)
    assert seen["after"] == seen["live_row"]
    assert seen["after"][5] == "live"


def _ids_of(conn: Conn, league_id: str) -> set[str]:
    found = conn.execute("SELECT id FROM public.matches WHERE league_id = %s", (league_id,))
    return {row[0] for row in found.fetchall()}


def _with_status(
    parsed: ParseResult[FixtureRecord], source_match_id: str, status: MatchStatus
) -> ParseResult[FixtureRecord]:
    changed = tuple(
        record.model_copy(update={"status": status})
        if record.match_id == source_match_id
        else record
        for record in parsed.records
    )
    return replace(parsed, records=changed)


# ---- minute, added time and the columns that are never touched ---------------------------------


def test_live_save_a_made_up_minute_and_added_time_are_written_and_nothing_else_changes(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_files()
    records = live_tab_records()
    seen: dict[str, Any] = {}

    async def scenario(db: Database) -> None:
        await refresh_fixtures(db, at=LOAD_AT)
        await poll(db, records, at=LIVE_AT, statements=[])
        live_source = next(r.match_id for r in records if r.status is S.LIVE)
        match_id = internal_ids(migrated, [live_source])[live_source]
        seen["id"] = match_id
        seen["before"] = rows(migrated, [match_id])[match_id]
        # MADE UP decisions: no real feed carries a minute (A12 minute decision).
        decision = LiveDecision(
            live_source,
            match_id,
            LiveAction.APPLY,
            (FieldChange(LiveField.MINUTE, 45), FieldChange(LiveField.ADDED_TIME, 3)),
        )
        async with db.connection() as conn:
            store = DatabaseLiveStore(conn)
            seen["first"] = await save_live_decisions(
                store, [decision], source=Source.SCORES365, now=LATER_AT
            )
        seen["after"] = rows(migrated, [match_id])[match_id]
        async with db.connection() as conn:
            seen["second"] = await save_live_decisions(
                DatabaseLiveStore(conn),
                [decision],
                source=Source.FLASHSCORE,
                now=LATER_AT + timedelta(minutes=1),
            )
        seen["after_second"] = rows(migrated, [match_id])[match_id]
        # A decision WITHOUT a minute leaves the stored minute alone.
        score_only = LiveDecision(
            live_source, match_id, LiveAction.APPLY, (FieldChange(LiveField.HOME_SCORE, 9),)
        )
        async with db.connection() as conn:
            await save_live_decisions(
                DatabaseLiveStore(conn), [score_only], source=Source.FLASHSCORE, now=LATER_AT
            )
        seen["after_score"] = rows(migrated, [match_id])[match_id]
        # A value the table refuses (an added time without a minute) rolls back, typed.
        bad = LiveDecision(
            live_source,
            match_id,
            LiveAction.APPLY,
            (FieldChange(LiveField.MINUTE, None), FieldChange(LiveField.ADDED_TIME, 2)),
        )
        try:
            async with db.connection() as conn:
                await save_live_decisions(
                    DatabaseLiveStore(conn), [bad], source=Source.FLASHSCORE, now=LATER_AT
                )
        except DatabaseConstraintError as error:
            seen["constraint"] = error
        seen["after_bad"] = rows(migrated, [match_id])[match_id]

    run_with_db(scenario)
    before, after = seen["before"], seen["after"]
    assert seen["first"].updated == 1
    assert (after[6], after[7]) == (45, 3)
    assert after[10] == "scores365" and after[11] == LATER_AT
    assert after[1:6] == before[1:6] and after[8:10] == before[8:10]  # nothing else changed
    assert (seen["second"].updated, seen["second"].unchanged) == (0, 1)
    assert seen["after_second"] == after  # a repeated apply: same row version, same source
    assert (seen["after_score"][6], seen["after_score"][7]) == (45, 3)  # minute untouched
    assert seen["after_score"][8] == 9
    assert isinstance(seen["constraint"], DatabaseConstraintError)
    assert seen["after_bad"] == seen["after_score"]


def test_live_save_the_number_of_queries_does_not_grow_with_the_number_of_matches(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_files()
    seen: dict[str, Any] = {}

    async def scenario(db: Database) -> None:
        await refresh_fixtures(db, at=LOAD_AT)
        everything = migrated.execute(
            "SELECT source_id FROM public.source_mappings WHERE kind = 'match' ORDER BY source_id"
        ).fetchall()
        source_ids = [row[0] for row in everything]
        seen["total"] = len(source_ids)
        results: dict[int, int] = {}
        for size, score in ((1, 1), (10, 2), (len(source_ids), 3)):
            chosen = source_ids[:size]
            # MADE UP records of the real shape: live with a score that grows with each round.
            made_up = [
                LiveStateRecord(
                    source=Source.FLASHSCORE,
                    fetched_at=CAPTURED,
                    match_id=source_id,
                    status=S.LIVE,
                    home_score=score,
                    away_score=0,
                )
                for source_id in chosen
            ]
            statements: list[int] = []
            _result, report = await poll(db, made_up, at=LIVE_AT, statements=statements)
            assert report.updated == size
            results[size] = statements[0]
        seen["results"] = results

    run_with_db(scenario)
    print(f"\nstatements per poll by number of matches: {seen['results']}")
    assert set(seen["results"].values()) == {QUERIES_PER_LIVE_POLL}
    assert seen["total"] == 230
