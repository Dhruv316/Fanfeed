"""The fixtures refresh handler (A09a). A made-up loader stands in for `load_fixtures`.

All data is MADE UP. The real pipeline is tested in test_load_fixtures.py and, on a real
PostgreSQL, in tests/integration.
"""

from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime
from typing import cast

from fanfeed.db.repositories import Connection
from fanfeed.domain.enums import Source
from fanfeed.pipeline.load_fixtures import (
    FailureStage,
    FixturesAccess,
    LeagueFailure,
    LeagueLoadReport,
    LeagueStatus,
    LoadDatabase,
    LoadHooks,
    LoadMode,
    LoadResult,
)
from fanfeed.pipeline.save_fixtures import HeldEntry, HoldReason, SaveReport
from fanfeed.scheduler.due_jobs import JobKey, JobKind
from fanfeed.scheduler.fixtures_job import FixturesRefresh, result_to_job_result
from fanfeed.scheduler.jobs import JobContext, JobOutcome
from fanfeed.sources.capabilities import FixturesProvider
from tests.fakes.runner_fakes import START

ONE = "made-up-league-one"
TWO = "made-up-league-two"


def saved(key: str, inserted: int, updated: int, unchanged: int) -> LeagueLoadReport:
    report = SaveReport(Source.FLASHSCORE, key, inserted, updated, unchanged, inserted, (), 0, 0.1)
    return LeagueLoadReport(key, key, LoadMode.WRITE, LeagueStatus.SAVED, report, None, None, 0.1)


def failed(key: str) -> LeagueLoadReport:
    failure = LeagueFailure(FailureStage.SOURCE, "SourceBlockedError", "made-up: blocked")
    return LeagueLoadReport(key, key, LoadMode.WRITE, LeagueStatus.FAILED, None, None, failure, 0.1)


def result_of(*leagues: LeagueLoadReport) -> LoadResult:
    return LoadResult(LoadMode.WRITE, tuple(leagues), (), None, 0.2)


def context() -> JobContext:
    key = JobKey.of(JobKind.FIXTURES_REFRESH, None, Source.FLASHSCORE)
    return JobContext.from_key(key, START)


class FakePool:
    def __init__(self) -> None:
        self.close_calls = 0

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[Connection]:
        yield cast(Connection, object())

    async def close(self) -> None:
        self.close_calls += 1


class FakeAccess:
    def __init__(self) -> None:
        self.close_calls = 0

    def fixtures(self, source: Source) -> FixturesProvider:
        raise AssertionError("the fake loader never asks for an adapter")

    async def aclose(self) -> None:
        self.close_calls += 1


class FakeLoader:
    """Stands in for `load_fixtures`: records the call, then closes like the real one does."""

    def __init__(self, result: LoadResult) -> None:
        self.result = result
        self.calls: list[dict[str, object]] = []

    async def __call__(
        self,
        league_keys: Sequence[str],
        database: LoadDatabase,
        fixtures_source: FixturesAccess,
        *,
        mode: LoadMode,
        timer: Callable[[], float],
        now: Callable[[], datetime],
        hooks: LoadHooks,
    ) -> LoadResult:
        self.calls.append({"keys": tuple(league_keys), "mode": mode, "now": now()})
        await database.close()  # the real function closes both when it ends
        await fixtures_source.aclose()
        return self.result


def make(result: LoadResult) -> tuple[FixturesRefresh, FakeLoader, FakePool, FakeAccess]:
    pool, access, loader = FakePool(), FakeAccess(), FakeLoader(result)
    handler = FixturesRefresh(database=pool, access=access, league_keys=(ONE, TWO), loader=loader)
    return handler, loader, pool, access


async def test_the_pipeline_counts_become_the_job_result() -> None:
    handler, loader, _pool, _access = make(result_of(saved(ONE, 10, 2, 100), saved(TWO, 5, 0, 7)))
    result = await handler(context())
    assert result.outcome is JobOutcome.OK
    assert dict(result.summary) == {
        f"league_{ONE}": "ok",
        f"league_{TWO}": "ok",
        "inserted": 15,
        "updated": 2,
        "unchanged": 107,
        "held": 0,
        "leagues_failed": 0,
    }
    assert result.errors == ()
    assert loader.calls == [{"keys": (ONE, TWO), "mode": LoadMode.WRITE, "now": START}]


async def test_a_failed_league_fails_the_result_and_the_other_leagues_counts_remain() -> None:
    handler, _loader, _pool, _access = make(result_of(failed(ONE), saved(TWO, 5, 1, 3)))
    result = await handler(context())
    assert result.outcome is JobOutcome.FAILED
    assert result.summary[f"league_{ONE}"] == "failed"
    assert result.summary[f"league_{TWO}"] == "ok"
    assert (result.summary["inserted"], result.summary["updated"]) == (5, 1)
    assert result.summary["leagues_failed"] == 1
    assert len(result.errors) == 1
    assert ONE in result.errors[0] and "SourceBlockedError" in result.errors[0]


async def test_held_items_are_counted_and_are_not_a_failure() -> None:
    entry = HeldEntry("made-up-1", "MADE UP A", "MADE UP B", HoldReason.FLAGS, ("made_up_flag",))
    report = SaveReport(Source.FLASHSCORE, ONE, 1, 0, 0, 1, (entry, entry), 0, 0.1)
    league = LeagueLoadReport(ONE, ONE, LoadMode.WRITE, LeagueStatus.SAVED, report, None, None, 0.1)
    result = result_to_job_result(result_of(league))
    assert result.outcome is JobOutcome.OK
    assert result.summary["held"] == 2


async def test_the_runners_pool_and_fetchers_stay_open() -> None:
    handler, _loader, pool, access = make(result_of(saved(ONE, 0, 0, 1), saved(TWO, 0, 0, 1)))
    await handler(context())
    await handler(context())
    assert pool.close_calls == 0  # the loader closed them, the wrappers did nothing
    assert access.close_calls == 0


def test_the_database_and_access_types_fit_the_pipeline_protocols() -> None:
    database: LoadDatabase = FakePool()
    manager: AbstractAsyncContextManager[Connection] = database.connection()
    assert manager is not None
