"""The live poll handler (A12 step 2) with a fake adapter and an in-memory store.

ALL DATA IS MADE UP and labeled so. The record SHAPES are the real ones (`LiveStateRecord` as
`parse_live_states` builds it: status and score, no minute). There is no real time series of day
feed snapshots, so every sequence below (a goal, a VAR style correction, a glitch, a restart) is
an invented sequence of polls. The real feed on a real database is in
`tests/integration/test_live_handler_integration.py`. Nothing here touches the network.
"""

import json
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from fanfeed.config.live_update import LiveUpdateSettings
from fanfeed.db.repositories import StoredMatchState
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import (
    DatabaseUnavailableError,
    SourceBlockedError,
    SourceCoolDownError,
    SourceEmptyResultError,
    SourceError,
    SourceFormatError,
    SourceHttpStatusError,
    SourceTimeoutError,
    SourceUnavailableError,
)
from fanfeed.pipeline.save_live import LiveStore
from fanfeed.scheduler.due_jobs import JobKey, JobKind
from fanfeed.scheduler.jobs import HandlerRegistry, JobContext, JobOutcome, JobRegistryError
from fanfeed.scheduler.live_job import (
    MAX_REQUESTS_PER_RUN,
    QUERIES_PER_RUN,
    QUERIES_PER_RUN_WITH_EXTRA_DAY,
    LivePoll,
    build_live_poll_handler,
    error_kind,
    register_live_poll_handler,
)
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import LiveStateRecord
from fanfeed.validate.live_update_flags import LiveFlagCode
from tests.fakes.live_store import Extras, InMemoryLiveStore
from tests.unit.live_update_helpers import NOW, record

S = MatchStatus
KEY = JobKey.of(JobKind.LIVE_POLL, None, Source.FLASHSCORE)
OLD = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
LEAGUE = "made-up-league-id"
SECRET = "SECRETTOKEN-8f3a"  # appears in made-up error texts and ids; must never come out
STEP = timedelta(seconds=15)


def context(step: int = 0) -> JobContext:
    return JobContext.from_key(KEY, NOW + STEP * step)


def stored_match(
    index: int,
    status: MatchStatus = S.LIVE,
    home: int | None = 0,
    away: int | None = 0,
    kickoff: datetime | None = None,
) -> StoredMatchState:
    match_id = f"made-up-m{index}"
    return StoredMatchState(
        id=match_id,
        league_id=LEAGUE,
        home_team_id=f"{SECRET}-home-{index}",
        away_team_id=f"{SECRET}-away-{index}",
        kickoff=kickoff if kickoff is not None else NOW - timedelta(hours=1),
        status=status,
        home_score=home,
        away_score=away,
    )


def make_store(*states: StoredMatchState) -> InMemoryLiveStore:
    """Made-up matches `made-up-m<i>` mapped from the source ids `src-<i>`."""
    store = InMemoryLiveStore()
    for state in states:
        index = state.id.removeprefix("made-up-m")
        store.put_match(state, OLD, f"src-{index}")
        store.put_live(state, Extras())
    return store


def rec(
    index: int, status: MatchStatus = S.LIVE, home: int | None = 0, away: int | None = 0
) -> LiveStateRecord:
    return record(match_id=f"src-{index}", status=status, home_score=home, away_score=away)


class FakeAdapter:
    """Scripted day feed answers. Each call takes the next answer of its day offset; the last
    answer repeats. An exception in the script is raised. Records every offset asked for."""

    source = Source.FLASHSCORE

    def __init__(
        self,
        today: Sequence[Sequence[LiveStateRecord] | Exception] = ((),),
        previous: Sequence[Sequence[LiveStateRecord] | Exception] = ((),),
    ) -> None:
        self.script: dict[int, list[Sequence[LiveStateRecord] | Exception]] = {
            0: list(today),
            -1: list(previous),
        }
        self.offsets: list[int | str] = []

    async def fetch_live_state(self, day_offset: int | str = 0) -> ParseResult[LiveStateRecord]:
        self.offsets.append(day_offset)
        queue = self.script[int(day_offset)]
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, Exception):
            raise answer
        return ParseResult(
            source=Source.FLASHSCORE,
            fetched_at=NOW,
            body_sha256="0" * 64,
            records=tuple(answer),
        )


class FakeStores:
    """Hands the in-memory store out for one pass (one connection, one transaction)."""

    def __init__(self, store: InMemoryLiveStore) -> None:
        self.store = store
        self.opens = 0

    def open_store(self) -> AbstractAsyncContextManager[LiveStore]:
        return self._open()

    @asynccontextmanager
    async def _open(self) -> Any:
        self.opens += 1
        yield self.store


class FailingReadStore(InMemoryLiveStore):
    async def read_id_map(self, source: Source, source_match_ids: Sequence[str]) -> dict[str, str]:
        raise DatabaseUnavailableError("made-up: the database cannot be reached")


def handler_for(
    store: InMemoryLiveStore,
    adapter: FakeAdapter,
    settings: LiveUpdateSettings | None = None,
) -> LivePoll:
    return LivePoll(
        stores=FakeStores(store), adapter=adapter, settings=settings or LiveUpdateSettings()
    )


def view(store: InMemoryLiveStore, index: int) -> tuple[Any, ...]:
    state = store.live_view(f"made-up-m{index}")
    return (state.status, state.home_score, state.away_score)


# ---- a goal, a repeat ---------------------------------------------------------------------------


async def test_made_up_a_goal_is_applied() -> None:
    store = make_store(stored_match(0))
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 1, 0)]])
    result = await handler_for(store, adapter)(context())
    assert result.outcome is JobOutcome.OK
    assert view(store, 0) == (S.LIVE, 1, 0)
    assert store.updated_at["made-up-m0"] == NOW
    summary = result.summary
    assert (summary["records"], summary["mapped"], summary["unmapped"]) == (1, 1, 0)
    assert (summary["applied"], summary["updated"], summary["no_change"]) == (1, 1, 0)
    assert adapter.offsets == [0]


async def test_made_up_a_repeated_identical_poll_writes_nothing() -> None:
    store = make_store(stored_match(0))
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 1, 0)]])
    handler = handler_for(store, adapter)
    await handler(context(0))
    after_first = store.full_snapshot()
    writes = store.write_rows
    again = await handler(context(1))
    assert store.full_snapshot() == after_first  # rows, updated_at, extras: all identical
    assert store.write_rows == writes
    assert again.summary["updated"] == 0
    assert again.summary["no_change"] == 1


async def test_made_up_the_first_state_of_a_match_not_yet_live_is_applied() -> None:
    store = make_store(stored_match(0, S.NOT_STARTED, None, None))
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 0, 0)]])
    result = await handler_for(store, adapter)(context())
    assert view(store, 0) == (S.LIVE, 0, 0)
    assert result.summary["updated"] == 1


# ---- holds --------------------------------------------------------------------------------------


async def test_made_up_a_score_decrease_is_held_then_written_after_the_second_agreeing_poll() -> (
    None
):
    store = make_store(stored_match(0, S.LIVE, 2, 1))
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 1, 1)]])  # a VAR style correction
    handler = handler_for(store, adapter)
    first = await handler(context(0))
    assert view(store, 0) == (S.LIVE, 2, 1)  # held: NOT written
    assert (first.summary["held"], first.summary["updated"]) == (1, 0)
    assert first.summary["flag_score_decrease"] == 1
    second = await handler(context(1))
    assert view(store, 0) == (S.LIVE, 1, 1)  # confirmed by the second agreeing poll
    assert (second.summary["updated"], second.summary["confirmed"]) == (1, 1)


async def test_made_up_a_glitch_that_reverts_is_never_written() -> None:
    store = make_store(stored_match(0, S.LIVE, 2, 1))
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 0, 0)], [rec(0, S.LIVE, 2, 1)]])
    handler = handler_for(store, adapter)
    writes = store.write_rows
    await handler(context(0))  # the glitch: held
    cleared = await handler(context(1))  # back at the stored values: the hold is dropped
    assert cleared.summary["cleared"] == 1
    assert view(store, 0) == (S.LIVE, 2, 1)
    assert store.write_rows == writes  # nothing was ever written
    # The old glitch value is NOT confirmed by an old hold: a new glitch starts over.
    adapter.script[0] = [[rec(0, S.LIVE, 0, 0)]]
    third = await handler(context(2))
    assert third.summary["held"] == 1
    assert view(store, 0) == (S.LIVE, 2, 1)
    assert store.write_rows == writes


async def test_made_up_a_new_handler_in_the_middle_of_a_hold_applies_nothing_early() -> None:
    store = make_store(stored_match(0, S.LIVE, 2, 1))
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 1, 1)]])
    before_restart = handler_for(store, adapter)
    await before_restart(context(0))
    assert view(store, 0) == (S.LIVE, 2, 1)
    after_restart = handler_for(store, adapter)  # a restart: the in-memory hold is gone
    again = await after_restart(context(1))
    assert view(store, 0) == (S.LIVE, 2, 1)  # nothing applied early: it holds again
    assert (again.summary["held"], again.summary["updated"]) == (1, 0)
    last = await after_restart(context(2))  # and confirms after ITS second agreeing poll
    assert view(store, 0) == (S.LIVE, 1, 1)
    assert last.summary["updated"] == 1


async def test_made_up_a_failed_save_keeps_the_old_hold_state() -> None:
    store = make_store(stored_match(0, S.LIVE, 2, 1))
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 1, 1)]])
    handler = handler_for(store, adapter)
    await handler(context(0))  # a hold exists now
    broken = FailingReadStore()
    broken.matches, broken.mappings, broken.extras = store.matches, store.mappings, store.extras
    broken.updated_at = store.updated_at
    failing = LivePoll(stores=FakeStores(broken), adapter=adapter, settings=LiveUpdateSettings())
    failing._hold_state = handler._hold_state  # the same private state, as a test may set it
    failed = await failing(context(1))
    assert failed.outcome is JobOutcome.FAILED
    assert failing._hold_state == handler._hold_state  # unchanged by the failed run


# ---- errors -------------------------------------------------------------------------------------


def typed_errors() -> list[SourceError]:
    text = f"made-up failure at https://example.invalid/feed?token={SECRET}"
    return [
        SourceBlockedError(Source.FLASHSCORE, text, status=403),
        SourceCoolDownError(Source.FLASHSCORE, text, NOW + timedelta(minutes=5), 300.0),
        SourceTimeoutError(Source.FLASHSCORE, text),
        SourceFormatError(Source.FLASHSCORE, text),
        SourceEmptyResultError(Source.FLASHSCORE, text),
        SourceUnavailableError(Source.FLASHSCORE, text),
        SourceHttpStatusError(Source.FLASHSCORE, text, 404),
    ]


@pytest.mark.parametrize("error", typed_errors(), ids=lambda e: type(e).__name__)
async def test_made_up_a_fetch_error_writes_nothing_and_gives_a_failed_result(
    error: SourceError,
) -> None:
    store = make_store(stored_match(0))
    adapter = FakeAdapter(today=[error])
    before = store.full_snapshot()
    result = await handler_for(store, adapter)(context())
    assert result.outcome is JobOutcome.FAILED
    assert store.full_snapshot() == before
    assert store.queries == 0 and store.write_rows == 0  # not even a read
    assert adapter.offsets == [0]  # no retry in the handler
    line = " ".join(result.errors)
    assert error_kind(error) in line and type(error).__name__ in line
    assert SECRET not in line and "http" not in line and "made-up failure" not in line


async def test_made_up_a_database_error_gives_a_failed_result_with_a_safe_line() -> None:
    store = FailingReadStore()
    store.put_match(stored_match(0), OLD, "src-0")
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 1, 0)]])
    result = await handler_for(store, adapter)(context())
    assert result.outcome is JobOutcome.FAILED
    assert "database error" in result.errors[0]
    assert store.write_rows == 0


# ---- unmapped, requests -------------------------------------------------------------------------


async def test_made_up_unmapped_records_are_counted_and_never_written() -> None:
    store = make_store(stored_match(0))
    unknown = record(match_id=f"unknown-{SECRET}", status=S.LIVE, home_score=3, away_score=3)
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 1, 0), unknown]])
    result = await handler_for(store, adapter)(context())
    assert (result.summary["records"], result.summary["mapped"]) == (2, 1)
    assert (result.summary["unmapped"], result.summary["skipped"]) == (1, 1)
    assert result.summary["flag_unmapped_match"] == 1
    assert set(store.matches) == {"made-up-m0"} and set(store.mappings) == {"src-0"}  # nothing new
    assert store.write_rows == 1


async def test_made_up_one_request_per_run_when_no_live_match_is_missing() -> None:
    store = make_store(stored_match(0), stored_match(1, S.NOT_STARTED, None, None))
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 1, 0), rec(1, S.NOT_STARTED, None, None)]])
    handler = handler_for(store, adapter)
    for step in range(4):
        result = await handler(context(step))
        assert result.summary["requests"] == 1
    assert adapter.offsets == [0, 0, 0, 0]


async def test_made_up_a_finished_match_missing_from_the_feed_triggers_no_extra_request() -> None:
    store = make_store(stored_match(0, S.FINISHED, 1, 0))
    adapter = FakeAdapter(today=[[]])
    result = await handler_for(store, adapter)(context())
    assert adapter.offsets == [0]
    assert result.summary["requests"] == 1


async def test_made_up_a_missing_live_match_triggers_one_extra_request_for_day_minus_one() -> None:
    store = make_store(stored_match(0), stored_match(1, S.LIVE, 0, 0))
    adapter = FakeAdapter(
        today=[[rec(0, S.LIVE, 0, 0)]],  # the match 1 is not in the feed of day 0
        previous=[[rec(1, S.LIVE, 1, 0)]],
    )
    result = await handler_for(store, adapter)(context())
    assert adapter.offsets == [0, -1]
    assert result.summary["requests"] == 2
    assert view(store, 1) == (S.LIVE, 1, 0)  # the record of the previous day was decided on
    assert result.summary["records"] == 2
    assert result.summary["updated"] == 1


async def test_made_up_the_first_pass_writes_nothing_before_the_extra_request() -> None:
    store = make_store(stored_match(0), stored_match(1))
    stores = FakeStores(store)
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 2, 0)]], previous=[[rec(1, S.LIVE, 1, 0)]])
    seen: list[int] = []
    original = adapter.fetch_live_state

    async def watching(day_offset: int | str = 0) -> ParseResult[LiveStateRecord]:
        seen.append(store.write_rows)
        return await original(day_offset)

    adapter.fetch_live_state = watching  # type: ignore[method-assign]
    handler = LivePoll(stores=stores, adapter=adapter, settings=LiveUpdateSettings())
    await handler(context())
    assert seen == [0, 0]  # nothing was written before either request
    assert stores.opens == 2  # first pass (read only), second pass (read, decide, save)
    assert store.write_rows == 2  # both matches written once, in the second pass


async def test_made_up_the_day_zero_record_wins_when_both_feeds_list_a_match() -> None:
    store = make_store(stored_match(0), stored_match(1))
    adapter = FakeAdapter(
        today=[[rec(0, S.LIVE, 1, 0)]],
        previous=[[rec(0, S.LIVE, 2, 0), rec(1, S.LIVE, 0, 1)]],  # match 0 again, other score
    )
    result = await handler_for(store, adapter)(context())
    assert view(store, 0) == (S.LIVE, 1, 0)
    assert view(store, 1) == (S.LIVE, 0, 1)
    assert result.summary["records"] == 2


async def test_made_up_never_more_than_two_requests_per_run_over_many_runs() -> None:
    store = make_store(stored_match(0), stored_match(1))
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 0, 0)]], previous=[[]])  # match 1 is nowhere
    handler = handler_for(store, adapter)
    for step in range(12):
        before = len(adapter.offsets)
        result = await handler(context(step))
        asked = len(adapter.offsets) - before
        assert asked == 2 == result.summary["requests"]
        assert asked <= MAX_REQUESTS_PER_RUN
    # Absence is never evidence: the match is only reported, never changed.
    assert view(store, 1) == (S.LIVE, 0, 0)
    assert result.summary["missing_live"] == 1
    assert result.summary["flag_missing_from_feed"] == 1


async def test_made_up_a_failing_extra_request_goes_on_with_the_day_zero_records() -> None:
    store = make_store(stored_match(0), stored_match(1))
    adapter = FakeAdapter(
        today=[[rec(0, S.LIVE, 1, 0)]],
        previous=[SourceBlockedError(Source.FLASHSCORE, f"made-up block {SECRET}", status=429)],
    )
    result = await handler_for(store, adapter)(context())
    assert adapter.offsets == [0, -1]  # one extra request, no retry
    assert result.outcome is JobOutcome.OK
    assert (result.summary["extra_failed"], result.summary["requests"]) == (1, 2)
    assert view(store, 0) == (S.LIVE, 1, 0)  # the valid day-zero data was saved
    assert view(store, 1) == (S.LIVE, 0, 0)


async def test_made_up_an_empty_feed_changes_nothing_and_is_flagged_when_live_is_stored() -> None:
    store = make_store(stored_match(0))
    adapter = FakeAdapter(today=[[]], previous=[[]])
    before = store.full_snapshot()
    result = await handler_for(store, adapter)(context())
    assert store.full_snapshot() == before
    assert result.outcome is JobOutcome.OK
    assert result.summary["records"] == 0
    assert result.summary["flag_empty_feed"] == 1
    assert adapter.offsets == [0, -1]  # a stored live match is missing from the feed


async def test_made_up_an_empty_feed_with_nothing_live_is_one_request_and_no_write() -> None:
    store = make_store(stored_match(0, S.NOT_STARTED, None, None))
    adapter = FakeAdapter(today=[[]])
    result = await handler_for(store, adapter)(context())
    assert adapter.offsets == [0]
    assert result.summary["requests"] == 1 and store.write_rows == 0


# ---- queries ------------------------------------------------------------------------------------


async def test_made_up_queries_per_run_stay_within_the_documented_constants() -> None:
    assert (QUERIES_PER_RUN, QUERIES_PER_RUN_WITH_EXTRA_DAY, MAX_REQUESTS_PER_RUN) == (3, 5, 2)
    for count in (1, 10, 60):
        store = make_store(*(stored_match(i) for i in range(count)))
        adapter = FakeAdapter(today=[[rec(i, S.LIVE, 1, 0) for i in range(count)]])
        await handler_for(store, adapter)(context())
        assert store.queries == QUERIES_PER_RUN  # mapping, live read, update
    store = make_store(stored_match(0), stored_match(1))
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 1, 0)]], previous=[[rec(1, S.LIVE, 1, 0)]])
    await handler_for(store, adapter)(context())
    assert store.queries == QUERIES_PER_RUN_WITH_EXTRA_DAY


async def test_made_up_a_run_with_nothing_to_write_makes_two_queries() -> None:
    store = make_store(stored_match(0))
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 0, 0)]])
    await handler_for(store, adapter)(context())
    assert store.queries == 2  # mapping and live read, no update statement


# ---- no minute, safe summary --------------------------------------------------------------------


async def test_made_up_no_minute_is_ever_written() -> None:
    store = make_store(stored_match(0, S.NOT_STARTED, None, None), stored_match(1))
    steps = [
        [rec(0, S.LIVE, 0, 0), rec(1, S.LIVE, 0, 0)],
        [rec(0, S.LIVE, 1, 0), rec(1, S.HALF_TIME, 0, 0)],
        [rec(0, S.FINISHED, 1, 0), rec(1, S.LIVE, 0, 1)],
    ]
    adapter = FakeAdapter(today=steps)
    handler = handler_for(store, adapter)
    for step in range(len(steps)):
        result = await handler(context(step))
        assert int(result.summary["flag_minute_unavailable"]) >= 1  # recorded, never invented
        for index in (0, 1):
            state = store.live_view(f"made-up-m{index}")
            assert state.minute is None and state.added_time is None


async def test_made_up_the_summary_holds_only_counts_and_flag_codes() -> None:
    store = make_store(stored_match(0, S.LIVE, 2, 1), stored_match(1))
    unknown = record(match_id=f"unknown-{SECRET}", status=S.LIVE, home_score=0, away_score=0)
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 0, 0), rec(1, S.LIVE, 1, 0), unknown]])
    result = await handler_for(store, adapter)(context())
    allowed = {
        "requests",
        "records",
        "mapped",
        "unmapped",
        "applied",
        "updated",
        "no_change",
        "held",
        "skipped",
        "missing_live",
        "confirmed",
        "cleared",
        "expired",
        "extra_failed",
    }
    for name, value in result.summary.items():
        assert isinstance(value, int)
        assert name in allowed or name.startswith("flag_")
    flag_names = {name.removeprefix("flag_") for name in result.summary if name.startswith("flag_")}
    assert flag_names <= {code.value for code in LiveFlagCode}
    text = json.dumps(dict(result.summary))
    for forbidden in (SECRET, "made-up", "src-", "http", "match-", LEAGUE):
        assert forbidden not in text
    assert result.errors == ()


# ---- the factory --------------------------------------------------------------------------------


def test_the_factory_builds_a_handler_and_registers_it_under_live_poll_once() -> None:
    class Pool:
        def connection(self) -> Any:
            raise AssertionError("nothing is opened by the factory")

    handler = build_live_poll_handler(
        database=Pool(), adapter=FakeAdapter(), settings=LiveUpdateSettings()
    )
    registry = HandlerRegistry()
    register_live_poll_handler(registry, handler)
    assert registry.kinds() == {JobKind.LIVE_POLL}
    assert registry.get(JobKind.LIVE_POLL) is handler
    with pytest.raises(JobRegistryError):
        register_live_poll_handler(registry, handler)


async def test_the_factory_reads_the_settings_from_the_environment_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FANFEED_HOLD_CONFIRM_POLLS", "3")
    handler = build_live_poll_handler(database=object(), adapter=FakeAdapter())  # type: ignore[arg-type]
    assert handler._settings.hold_confirm_polls == 3
