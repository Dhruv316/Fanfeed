"""The fixtures refresh handler (A09a): the one real job.

It calls the A08b `load_fixtures` function for both configured leagues, one after the other,
through the shared pool and the Flashscore `ResilientFetcher` that the runner built ONCE. The
pipeline report becomes the job result: inserted, updated, unchanged and held counts (all
leagues together), the state of each league and one short redacted line per failed league.

`load_fixtures` closes the pool and the fetchers when it ends. The runner owns both for its
whole life, so this handler hands it two thin wrappers whose close does nothing. Nothing of
A08b is changed.

A failed league makes the result `failed`. The other league's work stays saved, because
`load_fixtures` saves each league in its own transaction.
"""

import time
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Protocol

from fanfeed.db.repositories import Connection
from fanfeed.domain.enums import Source
from fanfeed.pipeline.load_fixtures import (
    REAL_HOOKS,
    FixturesAccess,
    LoadDatabase,
    LoadHooks,
    LoadMode,
    LoadResult,
    load_fixtures,
)
from fanfeed.scheduler.jobs import JobContext, JobOutcome, JobResult
from fanfeed.sources.capabilities import FixturesProvider
from fanfeed.sources.flashscore.config import FLASHSCORE_FIXTURES_CONFIG

LEAGUE_KEYS = tuple(league.league_key for league in FLASHSCORE_FIXTURES_CONFIG.leagues)
MAX_ERROR_LINE = 240


class LoadFunction(Protocol):
    """The part of `load_fixtures` that is used here (the real function fits)."""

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
    ) -> LoadResult: ...


class _KeepOpenDatabase:
    """The pool of the runner, with a close that does nothing."""

    def __init__(self, inner: LoadDatabase) -> None:
        self._inner = inner

    def connection(self) -> AbstractAsyncContextManager[Connection]:
        return self._inner.connection()

    async def close(self) -> None:
        return None


class _KeepOpenAccess:
    """The source side of the runner, with a close that does nothing."""

    def __init__(self, inner: FixturesAccess) -> None:
        self._inner = inner

    def fixtures(self, source: Source) -> FixturesProvider:
        return self._inner.fixtures(source)

    async def aclose(self) -> None:
        return None


def result_to_job_result(result: LoadResult) -> JobResult:
    """Map the pipeline result to a job result. Counts and short texts only."""
    inserted = updated = unchanged = held = 0
    summary: dict[str, int | str] = {}
    errors: list[str] = []
    for league in result.leagues:
        report = league.report
        if report is not None:
            inserted += report.inserted
            updated += report.updated
            unchanged += report.unchanged
            held += len(report.held)
        failure = league.failure
        if failure is None:
            summary[f"league_{league.league_key}"] = "ok"
            continue
        summary[f"league_{league.league_key}"] = "failed"
        line = f"{league.league_key}: [{failure.stage.value}] {failure.error_type}: "
        errors.append((line + failure.message)[:MAX_ERROR_LINE])
    summary["inserted"] = inserted
    summary["updated"] = updated
    summary["unchanged"] = unchanged
    summary["held"] = held
    summary["leagues_failed"] = len(result.failed_leagues)
    outcome = JobOutcome.OK if result.succeeded else JobOutcome.FAILED
    return JobResult(outcome, summary, tuple(errors))


class FixturesRefresh:
    """The handler of the `fixtures_refresh` kind."""

    def __init__(
        self,
        *,
        database: LoadDatabase,
        access: FixturesAccess,
        league_keys: Sequence[str] = LEAGUE_KEYS,
        loader: LoadFunction = load_fixtures,
        hooks: LoadHooks = REAL_HOOKS,
        timer: Callable[[], float] = time.monotonic,
    ) -> None:
        self._database = database
        self._access = access
        self._league_keys = tuple(league_keys)
        self._loader = loader
        self._hooks = hooks
        self._timer = timer

    async def __call__(self, context: JobContext) -> JobResult:
        moment = context.now
        result = await self._loader(
            self._league_keys,
            _KeepOpenDatabase(self._database),
            _KeepOpenAccess(self._access),
            mode=LoadMode.WRITE,
            timer=self._timer,
            now=lambda: moment,
            hooks=self._hooks,
        )
        return result_to_job_result(result)
