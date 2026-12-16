"""The live poll handler on a real PostgreSQL with the REAL LIVE-tab feed (A12 step 2).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Every test starts from an empty
database to which the REAL migrations are applied. Kinds of data, each marked:
- REAL: the two league-page fixtures samples (replayed through the A07 parser, the A08a
  normalizer and the A08b save step, as the load command does), and the LIVE-tab and FINISHED-tab
  day feeds (served by `ReplayFetcher` through the real `FlashscoreLiveStateAdapter`).
- MADE UP and labeled: every goal, correction and missing match below. The real feeds are two
  snapshots, not a time series, so each sequence is DERIVED from a real record with one value
  changed (a score plus one, a score back, a match left out).
The sample files are hashed before and after the module and must not change. No network.
"""

from collections.abc import Sequence
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any

from fanfeed.config.live_update import LiveUpdateSettings
from fanfeed.db.pool import Database
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceBlockedError
from fanfeed.scheduler.due_jobs import JobKey, JobKind
from fanfeed.scheduler.jobs import JobContext, JobOutcome
from fanfeed.scheduler.live_job import (
    QUERIES_PER_RUN,
    QUERIES_PER_RUN_WITH_EXTRA_DAY,
    LivePoll,
    build_live_poll_handler,
)
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.live_state_adapter import FlashscoreLiveStateAdapter
from fanfeed.sources.flashscore.live_state_parser import parse_live_states
from fanfeed.sources.flashscore.live_status_config import (
    build_finished_tab_day_feed_url,
    build_live_tab_day_feed_url,
)
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import LiveStateRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from tests.integration.test_live_save_integration import (  # noqa: F401
    CAPTURED,
    LATER_AT,
    LIVE_AT,
    LIVE_TAB_MATCHES,
    LOAD_AT,
    SAMPLES,
    Conn,
    CountingConnection,
    Runner,
    clean_up_after_module,
    files_unchanged,
    internal_ids,
    refresh_fixtures,
    rows,
    skip_without_real_files,
)
from tests.unit.day_feed_raw_helpers import FINISHED_TAB, LIVE_TAB

S = MatchStatus
KEY = JobKey.of(JobKind.LIVE_POLL, None, Source.FLASHSCORE)


def context(at: Any) -> JobContext:
    return JobContext.from_key(KEY, at)


def real_records(file_name: str) -> tuple[LiveStateRecord, ...]:
    raw = RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/day-feed",
        status=200,
        headers={"content-type": "text/plain"},
        body=(SAMPLES / file_name).read_bytes(),
        fetched_at=CAPTURED,
        elapsed_ms=0,
    )
    return parse_live_states(raw).records


class CountingDatabase:
    """The pool, counting the statements of every connection the handler opens."""

    def __init__(self, inner: Database) -> None:
        self._inner = inner
        self.per_connection: list[int] = []

    @asynccontextmanager
    async def connection(self) -> Any:
        async with self._inner.connection() as conn:
            counting = CountingConnection(conn)
            try:
                yield counting
            finally:
                self.per_connection.append(counting.statements)

    def take(self) -> int:
        """The statements made since the last call (all connections of one run)."""
        total = sum(self.per_connection)
        self.per_connection.clear()
        return total


class SwitchAdapter:
    """Serves the records a test sets for each day offset (derived from the REAL records)."""

    source = Source.FLASHSCORE

    def __init__(self) -> None:
        self.feeds: dict[int, Sequence[LiveStateRecord] | Exception] = {0: (), -1: ()}
        self.offsets: list[int] = []

    async def fetch_live_state(self, day_offset: int | str = 0) -> ParseResult[LiveStateRecord]:
        self.offsets.append(int(day_offset))
        answer = self.feeds[int(day_offset)]
        if isinstance(answer, Exception):
            raise answer
        return ParseResult(
            source=Source.FLASHSCORE,
            fetched_at=CAPTURED,
            body_sha256="0" * 64,
            records=tuple(answer),
        )


def counts_of(conn: Conn) -> tuple[int, ...]:
    """The numbers of rows in matches, source_mappings, teams and team_aliases."""
    found: list[int] = []
    for table in ("matches", "source_mappings", "teams", "team_aliases"):
        row = conn.execute(f"SELECT count(*) FROM public.{table}").fetchone()
        assert row is not None
        found.append(int(row[0]))
    return tuple(found)


def all_match_rows(conn: Conn) -> dict[str, tuple[Any, ...]]:
    ids = [r[0] for r in conn.execute("SELECT id FROM public.matches").fetchall()]
    return rows(conn, ids)


# ---- the real LIVE-tab feed through the real adapter and ReplayFetcher --------------------------


def test_handler_real_live_tab_first_run_applies_second_identical_run_writes_nothing(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_files()
    seen: dict[str, Any] = {}

    async def scenario(db: Database) -> None:
        await refresh_fixtures(db, at=LOAD_AT)
        fetcher = ReplayFetcher(
            SAMPLES.parent,
            Source.FLASHSCORE,
            routes={
                build_live_tab_day_feed_url(): ReplaySelection(file_name=LIVE_TAB),
                build_finished_tab_day_feed_url(): ReplaySelection(file_name=FINISHED_TAB),
            },
        )
        counting = CountingDatabase(db)
        handler = build_live_poll_handler(
            database=counting,
            adapter=FlashscoreLiveStateAdapter(fetcher),
            settings=LiveUpdateSettings(),
        )
        seen["all_before"] = all_match_rows(migrated)
        seen["first"] = await handler(context(LIVE_AT))
        seen["first_statements"] = counting.take()
        seen["after_first"] = all_match_rows(migrated)
        seen["second"] = await handler(context(LATER_AT))
        seen["second_statements"] = counting.take()
        seen["after_second"] = all_match_rows(migrated)
        seen["requests"] = [r.url for r in fetcher.requests]

    run_with_db(scenario)
    first, second = seen["first"], seen["second"]
    assert first.outcome is JobOutcome.OK and second.outcome is JobOutcome.OK
    live_ids = {r.match_id for r in real_records(LIVE_TAB)}
    mapped = internal_ids(migrated, sorted(live_ids))
    print(
        f"\nreal LIVE-tab records: {first.summary['records']}; matched to stored fixtures: "
        f"{first.summary['mapped']}; unmapped: {first.summary['unmapped']}"
    )
    print(f"first run summary: {dict(first.summary)}")
    print(f"second run summary: {dict(second.summary)}")
    assert (first.summary["records"], first.summary["mapped"]) == (9, 9)
    assert (first.summary["unmapped"], len(mapped)) == (0, 9)
    assert (first.summary["applied"], first.summary["updated"]) == (6, 6)
    assert (first.summary["no_change"], first.summary["held"]) == (3, 0)
    assert first.summary["requests"] == 1 and second.summary["requests"] == 1
    assert len(seen["requests"]) == 2  # one request per run, both for day offset 0
    assert set(seen["requests"]) == {build_live_tab_day_feed_url()}
    # Queries: mapping + live read + update = 3; the second run has no update statement.
    print(
        f"statements per run: first {seen['first_statements']}, second {seen['second_statements']}"
    )
    assert seen["first_statements"] == QUERIES_PER_RUN == 3
    assert seen["second_statements"] == QUERIES_PER_RUN - 1
    # What the first run changed: exactly the six started matches, status and score, no minute.
    before, after = seen["all_before"], seen["after_first"]
    changed = {key for key in before if before[key] != after[key]}
    assert changed == {
        mapped[r.match_id] for r in real_records(LIVE_TAB) if r.status is not S.NOT_STARTED
    }
    assert len(changed) == 6
    for record in real_records(LIVE_TAB):
        row_before, row_after = before[mapped[record.match_id]], after[mapped[record.match_id]]
        assert row_before[1:5] == row_after[1:5]  # league, teams, kickoff never change
        if record.status is not S.NOT_STARTED:
            assert row_after[5] == record.status.value
            assert (row_after[8], row_after[9]) == (record.home_score, record.away_score)
            assert (row_after[6], row_after[7]) == (None, None)  # no minute invented
            assert row_after[11] == LIVE_AT
    # The second identical run wrote nothing: not one row of the table has a new version.
    assert seen["after_second"] == after
    print("second run wrote 0 rows: xmin and updated_at of all 230 rows are identical")


def test_handler_goal_then_var_correction_follow_the_confirmation_rule(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_files()
    seen: dict[str, Any] = {}
    real = real_records(LIVE_TAB)
    live = next(r for r in real if r.status is S.LIVE)
    assert live.home_score is not None and live.away_score is not None
    start = live.home_score

    def feed(home: int) -> tuple[LiveStateRecord, ...]:  # MADE UP: one real record, one goal
        return tuple(
            r.model_copy(update={"home_score": home}) if r.match_id == live.match_id else r
            for r in real
        )

    async def scenario(db: Database) -> None:
        await refresh_fixtures(db, at=LOAD_AT)
        adapter = SwitchAdapter()
        counting = CountingDatabase(db)
        handler = build_live_poll_handler(
            database=counting, adapter=adapter, settings=LiveUpdateSettings()
        )
        internal = internal_ids(migrated, [live.match_id])[live.match_id]
        steps: list[tuple[str, Any]] = [
            ("real", real),
            ("goal", feed(start + 1)),
            ("var", feed(start)),  # the correction: first poll, held
            ("var again", feed(start)),  # second agreeing poll: written
        ]
        seen["log"] = []
        for number, (name, records) in enumerate(steps):
            adapter.feeds[0] = records
            result = await handler(context(LIVE_AT + timedelta(seconds=15 * number)))
            seen["log"].append(
                (name, result, rows(migrated, [internal])[internal], counting.take())
            )

    run_with_db(scenario)
    (_, real_run, row0, _), (_, goal_run, row1, goal_statements) = seen["log"][:2]
    (_, var_run, row2, _), (_, again_run, row3, _) = seen["log"][2:]
    assert row0[8] == start and row1[8] == start + 1  # the goal reached the database
    assert goal_run.summary["updated"] == 1 and goal_statements == 3
    assert row1[11] == LIVE_AT + timedelta(seconds=15)  # updated_at = time of the change
    assert var_run.summary["held"] == 1 and var_run.summary["updated"] == 0
    assert var_run.summary["flag_score_decrease"] == 1
    assert row2 == row1  # the decrease was NOT written after one poll: same xmin
    assert again_run.summary["confirmed"] == 1 and again_run.summary["updated"] == 1
    assert row3[8] == start and row3[12] != row2[12]  # written after the second agreeing poll
    assert real_run.summary["updated"] == 6


def test_handler_a_stale_fixtures_refresh_cannot_undo_the_live_data(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_files()
    seen: dict[str, Any] = {}

    async def scenario(db: Database) -> None:
        await refresh_fixtures(db, at=LOAD_AT)
        adapter = SwitchAdapter()
        adapter.feeds[0] = real_records(LIVE_TAB)
        handler = build_live_poll_handler(
            database=db, adapter=adapter, settings=LiveUpdateSettings()
        )
        await handler(context(LIVE_AT))
        seen["after_live"] = all_match_rows(migrated)
        # The league pages are older than the live data: not_started, no score.
        seen["refresh"] = await refresh_fixtures(db, at=LATER_AT)
        seen["after_refresh"] = all_match_rows(migrated)

    run_with_db(scenario)
    live_ids = internal_ids(migrated, [r.match_id for r in real_records(LIVE_TAB)])
    started = [
        live_ids[r.match_id] for r in real_records(LIVE_TAB) if r.status is not S.NOT_STARTED
    ]
    assert len(started) == 6
    for match_id in started:  # status, scores, xmin and updated_at: byte for byte the same
        assert seen["after_refresh"][match_id] == seen["after_live"][match_id]
    assert seen["after_refresh"] == seen["after_live"]
    print("stale fixtures refresh after the live run: all 230 rows identical (xmin included)")


# ---- the midnight rule and errors on a real database --------------------------------------------


def test_handler_a_missing_live_match_costs_one_extra_request_and_five_statements(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_files()
    seen: dict[str, Any] = {}
    live_feed = real_records(LIVE_TAB)
    previous_feed = real_records(FINISHED_TAB)
    lost = next(r for r in live_feed if r.status is S.LIVE)

    async def scenario(db: Database) -> None:
        await refresh_fixtures(db, at=LOAD_AT)
        adapter = SwitchAdapter()
        counting = CountingDatabase(db)
        handler = build_live_poll_handler(
            database=counting, adapter=adapter, settings=LiveUpdateSettings()
        )
        adapter.feeds[0] = live_feed
        await handler(context(LIVE_AT))
        counting.take()
        # MADE UP: the day-0 feed no longer lists one live match (the day changed under it);
        # the day -1 feed is the REAL finished-tab feed, which lists it.
        adapter.feeds[0] = tuple(r for r in live_feed if r.match_id != lost.match_id)
        adapter.feeds[-1] = previous_feed
        adapter.offsets.clear()
        internal = internal_ids(migrated, [lost.match_id])[lost.match_id]
        seen["before"] = rows(migrated, [internal])[internal]
        seen["result"] = await handler(context(LATER_AT))
        seen["statements"] = counting.take()
        seen["offsets"] = list(adapter.offsets)
        seen["after"] = rows(migrated, [internal])[internal]

    run_with_db(scenario)
    result = seen["result"]
    print(f"missing live match run: {dict(result.summary)}; statements {seen['statements']}")
    assert seen["offsets"] == [0, -1]
    assert result.summary["requests"] == 2
    assert seen["statements"] <= QUERIES_PER_RUN_WITH_EXTRA_DAY
    final = next(r for r in previous_feed if r.match_id == lost.match_id)
    assert final.status is S.FINISHED
    # The REAL day -1 record was decided on by the A11 rules (live to finished, one row written).
    assert seen["after"][5] == "finished"
    assert (seen["after"][8], seen["after"][9]) == (final.home_score, final.away_score)
    assert (result.summary["updated"], result.summary["held"]) == (1, 0)
    assert seen["before"][5] == "live" and seen["after"][11] == LATER_AT


def test_handler_a_blocked_source_writes_nothing_and_fails_on_a_real_database(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_files()
    seen: dict[str, Any] = {}

    async def scenario(db: Database) -> None:
        await refresh_fixtures(db, at=LOAD_AT)
        adapter = SwitchAdapter()
        adapter.feeds[0] = SourceBlockedError(Source.FLASHSCORE, "made-up 403", status=403)
        counting = CountingDatabase(db)
        handler = build_live_poll_handler(
            database=counting, adapter=adapter, settings=LiveUpdateSettings()
        )
        seen["before"] = all_match_rows(migrated)
        seen["result"] = await handler(context(LIVE_AT))
        seen["after"] = all_match_rows(migrated)
        seen["statements"] = counting.take()

    run_with_db(scenario)
    assert seen["result"].outcome is JobOutcome.FAILED
    assert seen["after"] == seen["before"]
    assert seen["statements"] == 0  # not even a read


def test_handler_class_is_the_one_the_factory_builds() -> None:
    handler = build_live_poll_handler(database=object(), adapter=SwitchAdapter())  # type: ignore[arg-type]
    assert isinstance(handler, LivePoll)


def test_handler_with_no_stored_match_at_all_creates_nothing(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_files()
    seen: dict[str, Any] = {}

    async def scenario(db: Database) -> None:
        adapter = SwitchAdapter()
        adapter.feeds[0] = real_records(LIVE_TAB)  # nothing was loaded: every record is unmapped
        handler = build_live_poll_handler(
            database=db, adapter=adapter, settings=LiveUpdateSettings()
        )
        seen["teams_before"] = counts_of(migrated)
        seen["result"] = await handler(context(LIVE_AT))
        seen["teams_after"] = counts_of(migrated)

    run_with_db(scenario)
    # The migrations seed the teams; the handler adds no team, match or mapping.
    assert seen["teams_after"] == seen["teams_before"]
    assert seen["teams_after"][0] == 0 and seen["teams_after"][1] == 0
    assert seen["result"].summary["unmapped"] == LIVE_TAB_MATCHES
    assert seen["result"].summary["updated"] == 0
