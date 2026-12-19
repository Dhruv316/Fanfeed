"""The events save step on a real PostgreSQL with the REAL events of both sources (A14c step 3).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Each test starts from an empty
database to which ALL real migrations are applied. Data, each marked:
- REAL: the finished match Atletico Madrid v Real Betis. The match and its two teams are built
  by the A08 and A08b logic: the real `load_fixtures` replays the real La Liga fixtures page
  (`ReplayFetcher`, no network) into the database that holds the real seed. The events are the
  real ones of `tests/fixtures/flashscore` and `tests/fixtures/scores365`, parsed by the real
  parsers, decided by the real `decide_event_updates`, saved by the real save step.
- EXTERNAL HINT (marked as a hint): the match ended Atletico Madrid 5, Real Betis 6. The stored
  match row holds no score (the fixtures page is older than the match), so the hint is a plain
  constant here. The counts below come from the stored events, not from the hint.
- MADE UP, labeled: the `hold` test (a real goal missing from the list on a first poll).
The 365Scores match has no mapping in the database (only Flashscore fixtures were loaded); both
sources are filed under the one internal match, as in the step 2 tests.

The sample files are only read; the whole `tests/fixtures` folder is hashed before and after.
"""

import asyncio
import hashlib
import json
from collections import Counter
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest

from fanfeed.config.event_update import EventUpdateSettings
from fanfeed.config.settings import Settings
from fanfeed.db.event_store import DatabaseEventStore
from fanfeed.db.match_events import get_stored_events
from fanfeed.db.pool import Database
from fanfeed.domain.enums import CardColour, EventStatus, EventType, Source
from fanfeed.pipeline.load_fixtures import LoadMode, StaticFixturesAccess, load_fixtures
from fanfeed.pipeline.save_events import (
    EventSaveReport,
    read_stored_events,
    save_event_decisions,
)
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, build_fixtures_url
from fanfeed.sources.flashscore.events_parser import parse_match_events
from fanfeed.sources.records import CardRecord, EventRecord, GoalRecord, SubstitutionRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.scores365.events_parser import parse_scores365_match_events
from fanfeed.validate.event_identity import event_dedupe_keys
from fanfeed.validate.event_update import decide_event_updates
from fanfeed.validate.event_update_fields import record_view
from fanfeed.validate.event_update_flags import EventFlagCode
from fanfeed.validate.event_update_types import EventAction, EventHoldState, MatchContext

Conn = psycopg.Connection[Any]
Scenario = Callable[[Database], Awaitable[None]]

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
FLASHSCORE_SAMPLE = FIXTURES / "flashscore" / "lineups_finished_20261207-105333.json"
SCORES365_SAMPLE = FIXTURES / "scores365" / "match_detail_finished_20261211-103835.json"
LA_LIGA_PAGE = "fixtures_na_20261130-202219.html"
FLASHSCORE_MATCH_ID = "tUkaf7Sj"
FETCHED_AT = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
LOAD_AT = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
FIRST = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
SECOND = FIRST + timedelta(minutes=2)
THIRD = FIRST + timedelta(minutes=4)
SETTINGS = EventUpdateSettings()
# EXTERNAL HINT: the finished match ended Atletico Madrid 5, Real Betis 6.
HINT_HOME_GOALS, HINT_AWAY_GOALS = 5, 6
# The A13 study found these on the finished match, in both sources.
REAL_KINDS = {EventType.GOAL: 11, EventType.CARD: 2, EventType.SUBSTITUTION: 9}


def hash_samples() -> dict[str, str]:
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


def _need(*paths: Path) -> None:
    for path in paths:
        if not path.is_file():
            pytest.skip(f"real sample {path.name} is absent from {path.parent}")


# ---- the real match, built with the A08 and A08b logic ----------------------------------------


@dataclass(frozen=True)
class RealMatch:
    match_id: str
    home_team_id: str
    away_team_id: str
    home_team_name: str
    away_team_name: str


def _load_real_match(url: str) -> None:
    """`load_fixtures` (A08b) on the real La Liga page, replayed: no network is possible."""
    routes = {build_fixtures_url(LA_LIGA_KEY): ReplaySelection(file_name=LA_LIGA_PAGE)}
    replay = ReplayFetcher(FIXTURES, Source.FLASHSCORE, routes=routes)
    adapter = FlashscoreFixturesAdapter(replay)
    access = StaticFixturesAccess(adapter, replay.aclose)

    async def main() -> None:
        database = Database(Settings(database_url=url))
        await database.open()
        async with asyncio.timeout(120):
            result = await load_fixtures(
                (LA_LIGA_KEY,), database, access, mode=LoadMode.WRITE, now=lambda: LOAD_AT
            )
        assert result.succeeded

    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)


@pytest.fixture
def real_match(migrated: Conn, test_database_url: str) -> RealMatch:
    _need(FLASHSCORE_SAMPLE, SCORES365_SAMPLE, FIXTURES / "flashscore" / LA_LIGA_PAGE)
    migrated.execute("SET TIME ZONE 'UTC'")
    _load_real_match(test_database_url)
    row = migrated.execute(
        "SELECT m.id, m.home_team_id, m.away_team_id, h.name, a.name "
        "FROM public.source_mappings s JOIN public.matches m ON m.id = s.match_id "
        "JOIN public.teams h ON h.id = m.home_team_id JOIN public.teams a ON a.id = m.away_team_id "
        "WHERE s.source = 'flashscore' AND s.kind = 'match' AND s.source_id = %s",
        (FLASHSCORE_MATCH_ID,),
    ).fetchone()
    assert row is not None, "the finished match is not in the real La Liga page"
    assert migrated.execute("SELECT count(*) FROM public.match_events").fetchone() == (0,)
    return RealMatch(*row)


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


def real_events(match: RealMatch, source: Source) -> tuple[MatchContext, list[EventRecord]]:
    """The real events of the finished match for one source, and the context that names the
    teams as THAT source writes them (the ids are the real database ids)."""
    if source is Source.FLASHSCORE:
        names = ("Atl. Madrid", "Betis")  # the names the A13 tests use
        result = parse_match_events(
            _response(source, FLASHSCORE_SAMPLE.read_bytes()),
            match_id=FLASHSCORE_MATCH_ID,
            home_team_name=names[0],
            away_team_name=names[1],
        )
    else:
        body = SCORES365_SAMPLE.read_bytes()
        game = json.loads(body)["game"]
        names = (game["homeCompetitor"]["name"], game["awayCompetitor"]["name"])
        result = parse_scores365_match_events(_response(source, body))
    context = MatchContext(match.match_id, match.home_team_id, match.away_team_id, *names)
    return context, list(result.records)


# ---- helpers on the table ---------------------------------------------------------------------


def table(conn: Conn) -> dict[tuple[str, str], dict[str, Any]]:
    """Every row with its row version (`xmin`), keyed by (match, key)."""
    found = conn.execute(
        "SELECT match_id, dedupe_key, xmin::text, to_jsonb(e) FROM public.match_events e"
    ).fetchall()
    return {(m, k): {**row, "xmin": xmin} for m, k, xmin, row in found}


def rows_of_source(conn: Conn, source: Source) -> dict[tuple[str, str], dict[str, Any]]:
    return {k: v for k, v in table(conn).items() if v["source"] == source.value}


class _Counter:
    """Counts every statement a connection's cursors execute (the driver's own BEGIN, COMMIT and
    SAVEPOINT commands do not go through a cursor)."""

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
        self._conn.cursor_factory = self._previous

    @property
    def reads(self) -> int:
        return sum("SELECT id, match_id" in s for s in self.statements)

    @property
    def writes(self) -> int:
        return len(self.statements) - self.reads


@dataclass
class Poll:
    report: EventSaveReport
    reads: int
    writes: int
    decisions: tuple[Any, ...]
    hold_state: EventHoldState


async def poll(
    database: Database,
    context: MatchContext,
    source: Source,
    records: list[EventRecord],
    at: datetime,
    hold_state: EventHoldState | None = None,
) -> Poll:
    """read, decide, save: the three lines of the future poll job, with the queries counted."""
    async with database.connection() as conn:
        store = DatabaseEventStore(conn)
        with _Counter(conn) as counter:
            stored = await read_stored_events(store, source, context)
            result = decide_event_updates(
                context,
                stored,
                records,
                source=source,
                complete=True,
                hold_state=hold_state or EventHoldState(),
                now=at,
                settings=SETTINGS,
            )
            report = await save_event_decisions(
                store, result.decisions, context=context, source=source, now=at, records=records
            )
    return Poll(report, counter.reads, counter.writes, result.decisions, result.hold_state)


def goals_per_team(conn: Conn, source: Source, match: RealMatch) -> tuple[int, int, int]:
    """Stored VALID goals of one source: (home, away, any other team)."""
    rows = conn.execute(
        "SELECT team_id, count(*) FROM public.match_events "
        "WHERE source = %s AND type = 'goal' AND status = 'valid' GROUP BY team_id",
        (source.value,),
    ).fetchall()
    by_team = dict(rows)
    other = sum(
        n for team, n in by_team.items() if team not in (match.home_team_id, match.away_team_id)
    )
    return by_team.get(match.home_team_id, 0), by_team.get(match.away_team_id, 0), other


SOURCES = [Source.FLASHSCORE, Source.SCORES365]


# ---- (a) the first run of each source ---------------------------------------------------------


@pytest.mark.parametrize("source", SOURCES)
def test_the_real_events_of_a_source_are_saved_one_row_each_with_the_right_teams(
    source: Source, real_match: RealMatch, migrated: Conn, run_with_db: Callable[[Scenario], None]
) -> None:
    context, records = real_events(real_match, source)
    assert len(records) == 22

    async def scenario(database: Database) -> None:
        first = await poll(database, context, source, records, FIRST)
        assert first.report.received == first.report.inserted == 22
        assert first.report.written == 22 and first.report.held == 0
        assert (first.report.updated, first.report.voided, first.report.unchanged) == (0, 0, 0)
        stored = rows_of_source(migrated, source)
        assert len(stored) == len(records) == 22  # the number of rows equals the number of events
        assert {r["status"] for r in stored.values()} == {"valid"}
        assert {r["source"] for r in stored.values()} == {source.value}
        assert {r["match_id"] for r in stored.values()} == {real_match.match_id}
        assert {r["voided_at"] for r in stored.values()} == {None}
        assert {r["updated_at"] for r in stored.values()} == {"2026-12-19T12:00:00+00:00"}
        kinds = Counter(r["type"] for r in stored.values())
        assert kinds == {k.value: n for k, n in REAL_KINDS.items()}
        # Every event sits on the right side: the team id is the real id of the team whose name
        # the source wrote on the record.
        keys = event_dedupe_keys(context, records)
        for record, key in zip(records, keys, strict=True):
            row = stored[(real_match.match_id, key)]
            expected = (
                real_match.home_team_id
                if record.team_name == context.home_team_name
                else real_match.away_team_id
            )
            assert row["team_id"] == expected
        # One query to read and one statement to write (inserts only): the constants of step 2.
        assert (first.reads, first.writes) == (1, 1)

    run_with_db(scenario)

    home, away, other = goals_per_team(migrated, source, real_match)
    # The goal counts per team against the final score (EXTERNAL HINT 5-6). No own goal exists in
    # the samples (A13b), so no mismatch had to be explained by an own-goal decision.
    assert (home, away, other) == (HINT_HOME_GOALS, HINT_AWAY_GOALS, 0)
    print(f"GOALS {source.value}: home {home}, away {away} (external hint 5-6), other {other}")


# ---- (b) the second identical run of one source writes nothing --------------------------------


@pytest.mark.parametrize("source", SOURCES)
def test_a_second_identical_run_writes_nothing_xmin_and_updated_at_prove_it(
    source: Source, real_match: RealMatch, migrated: Conn, run_with_db: Callable[[Scenario], None]
) -> None:
    context, records = real_events(real_match, source)

    async def scenario(database: Database) -> None:
        await poll(database, context, source, records, FIRST)
        before = table(migrated)
        second = await poll(database, context, source, records, SECOND)
        assert second.report.written == 0
        assert (second.report.no_change, second.report.received) == (22, 22)
        assert (second.report.unchanged, second.report.not_found, second.report.held) == (0, 0, 0)
        assert {d.action for d in second.decisions} == {EventAction.NO_CHANGE}
        after = table(migrated)
        assert after == before  # every column, `xmin` and `updated_at` included
        assert {r["xmin"] for r in after.values()} == {r["xmin"] for r in before.values()}
        assert {r["updated_at"] for r in after.values()} == {"2026-12-19T12:00:00+00:00"}
        # Nothing to write: the batch is not even sent (one read, no write statement).
        assert (second.reads, second.writes) == (1, 0)

    run_with_db(scenario)


# ---- (c) both sources in one match ------------------------------------------------------------


def test_the_second_source_is_added_beside_the_first_and_touches_none_of_its_rows(
    real_match: RealMatch, migrated: Conn, run_with_db: Callable[[Scenario], None]
) -> None:
    flash_context, flash = real_events(real_match, Source.FLASHSCORE)
    s365_context, s365 = real_events(real_match, Source.SCORES365)

    async def scenario(database: Database) -> None:
        await poll(database, flash_context, Source.FLASHSCORE, flash, FIRST)
        flash_before = rows_of_source(migrated, Source.FLASHSCORE)
        assert len(flash_before) == 22
        added = await poll(database, s365_context, Source.SCORES365, s365, SECOND)
        assert added.report.inserted == 22 and added.report.written == 22
        # The Flashscore rows are untouched: same `xmin`, same everything.
        assert rows_of_source(migrated, Source.FLASHSCORE) == flash_before
        both = table(migrated)
        assert len(both) == 44
        assert Counter(r["source"] for r in both.values()) == {"flashscore": 22, "scores365": 22}
        assert len({key for _match, key in both}) == 44  # the keys differ
        assert {r["match_id"] for r in both.values()} == {real_match.match_id}
        s365_before = rows_of_source(migrated, Source.SCORES365)
        # A second identical run of EACH source writes nothing.
        again = await poll(database, s365_context, Source.SCORES365, s365, THIRD)
        again_flash = await poll(database, flash_context, Source.FLASHSCORE, flash, THIRD)
        assert again.report.written == again_flash.report.written == 0
        assert (again.report.no_change, again_flash.report.no_change) == (22, 22)
        assert table(migrated) == both
        assert rows_of_source(migrated, Source.SCORES365) == s365_before
        assert (again.reads, again.writes) == (1, 0)

    run_with_db(scenario)


# ---- (d) the round trip -----------------------------------------------------------------------


@pytest.mark.parametrize("source", SOURCES)
def test_the_stored_events_read_back_equal_the_parsed_events_field_by_field(
    source: Source, real_match: RealMatch, migrated: Conn, run_with_db: Callable[[Scenario], None]
) -> None:
    context, records = real_events(real_match, source)
    other = Source.SCORES365 if source is Source.FLASHSCORE else Source.FLASHSCORE
    other_context, other_records = real_events(real_match, other)

    async def scenario(database: Database) -> None:
        await poll(database, other_context, other, other_records, FIRST)
        await poll(database, context, source, records, SECOND)
        async with database.connection() as conn:
            read = await read_stored_events(DatabaseEventStore(conn), source, context)
            rows = (await get_stored_events(conn, source, [real_match.match_id]))[
                real_match.match_id
            ]
        assert len(read) == len(rows) == len(records) == 22
        assert {e.source for e in read} == {source}  # nothing of the other source comes back
        by_key = {e.dedupe_key: e for e in read}
        raw_by_key = {r.dedupe_key: r for r in rows}
        keys = event_dedupe_keys(context, records)
        assert set(by_key) == set(keys)
        for record, key in zip(records, keys, strict=True):
            view = {f.value: v for f, v in record_view(context, record).items()}
            stored = by_key[key]
            assert stored.status is EventStatus.VALID
            for name, value in view.items():
                assert getattr(stored, name) == value, name
            assert raw_by_key[key].source_event_id == record.source_event_id
            assert raw_by_key[key].raw_kind is None
            assert isinstance(record, GoalRecord | CardRecord | SubstitutionRecord)
            if isinstance(record, CardRecord):
                assert stored.colour is CardColour.YELLOW
        if source is Source.FLASHSCORE:
            assert all(r.source_event_id for r in rows)  # always set by Flashscore
        else:
            assert all(r.source_event_id is None for r in rows)  # never set by 365Scores

    run_with_db(scenario)


# ---- (e) a hold writes nothing ----------------------------------------------------------------


@pytest.mark.parametrize("source", SOURCES)
def test_made_up_hold_of_a_real_goal_writes_nothing_and_the_table_stays_identical(
    source: Source, real_match: RealMatch, migrated: Conn, run_with_db: Callable[[Scenario], None]
) -> None:
    context, records = real_events(real_match, source)
    # MADE UP: the first real goal is missing from the list on the first poll after the save.
    first_goal = next(r for r in records if r.type is EventType.GOAL)
    missing_key = event_dedupe_keys(context, records)[records.index(first_goal)]
    without = [r for r in records if r is not first_goal]

    async def scenario(database: Database) -> None:
        await poll(database, context, source, records, FIRST)
        before = table(migrated)
        held = await poll(database, context, source, without, SECOND)
        assert held.report.held == 1 and held.report.written == 0
        assert held.report.held_flags == ((EventFlagCode.EVENT_VANISHED, 1),)
        assert held.report.no_change == 21
        (decision,) = [d for d in held.decisions if d.action is EventAction.HOLD]
        assert decision.dedupe_key == missing_key and decision.held_action is EventAction.VOID
        assert table(migrated) == before  # every column, `xmin` and `updated_at` included
        assert {r["status"] for r in before.values()} == {"valid"}
        assert (held.reads, held.writes) == (1, 0)
        # (The confirmation of a hold by a second poll, and the void it leads to, is the VAR flow
        # of step 4.)

    run_with_db(scenario)


# ---- (f) the number of queries ----------------------------------------------------------------


def test_the_queries_per_run_are_the_documented_constants_and_are_shown(
    real_match: RealMatch, migrated: Conn, run_with_db: Callable[[Scenario], None]
) -> None:
    context, records = real_events(real_match, Source.FLASHSCORE)

    async def scenario(database: Database) -> None:
        first = await poll(database, context, Source.FLASHSCORE, records, FIRST)
        second = await poll(database, context, Source.FLASHSCORE, records, SECOND)
        numbers = {
            "first run": (first.reads, first.writes),
            "second run": (second.reads, second.writes),
        }
        print("QUERIES PER RUN (read, write statements)", numbers)
        # Step 2: 1 read query; at most 4 write statements, one per KIND of write. The first run
        # has one kind (inserts), the second has no write at all.
        assert numbers == {"first run": (1, 1), "second run": (1, 0)}
        assert first.reads + first.writes <= 1 + 4

    run_with_db(scenario)
