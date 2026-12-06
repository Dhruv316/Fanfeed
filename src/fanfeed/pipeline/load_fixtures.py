"""`load_fixtures` (A08b part 2): one run over the requested leagues, one league after another.

It only joins pieces that already exist. For each league key, in the order given:
1. build the alias matcher from the database (A08 loader);
2. fetch and parse the Flashscore fixtures page with the adapter that the registry holds (the
   adapter fetches through the source's `ResilientFetcher`, A06a);
3. normalize (A08a);
4. WRITE mode: save with the A08b-1 save step (APPLY), one transaction for the league;
   DRY_RUN mode: read the stored state and run only the DECIDE layer. Nothing is written, no
   transaction is opened, and the plan is returned as the league's report.
After the last league ONE query reads a small summary per league (number of matches, earliest and
latest kickoff in UTC). It is returned in the result, in dry-run too (the current state).

THE RULES (each one is tested in tests/unit/test_load_fixtures.py):
1. A typed source error (`SourceError`: blocked, timeout, changed format, empty result, ...) is
   recorded in that league's report. Nothing is written for that league and the next league
   still runs. A typed database error (`DatabaseError`) is recorded the same way. Held items
   (fixtures the save step does not write) are reported but are NOT a failure.
2. Any other exception is a bug or a wrong setup: it is NOT caught. It propagates, after the
   fetchers and the pool have been closed.
3. The fetchers and the pool are closed at the end, on success and on error. If an error is
   already on its way, an error of the cleanup itself is dropped so the first error is the one
   the caller sees; after a good run an error of the cleanup is raised.
4. This function calls the adapter ONCE per league. It has no loop that repeats, no schedule and
   no retry of its own: one run, then return. (The retry layer INSIDE the `ResilientFetcher` and
   the A06a rate limit are not changed here and still apply.)
5. `LoadResult.succeeded` is True only when every requested league succeeded. It is the boolean
   that the command of part 3 turns into the exit code.
6. The request is checked before ANYTHING is fetched or read: an empty list, a league key twice,
   or a key that is not configured (`UnknownLeagueError`) raise at once.
7. The source side is injected (`FixturesAccess`: the `AdapterRegistry`, or `StaticFixturesAccess`
   around one adapter, for example one that reads a `ReplayFetcher`). The function never reads an
   environment variable, never prints and never logs. Reports hold only counts, ids, flag codes,
   team names and short redacted error texts: no database URL and no secret.

CONNECTIONS. Each league uses three short pooled connections, one after the other and never two
at once: one for the alias matcher, one for the normalizer's lookups, one for the save (a fresh
connection, so its transaction is a real one, as `DatabaseFixtureStore` asks). No connection is
held while the page is being fetched.

THE DATABASE PIECES ARE INJECTABLE (`LoadHooks`), with the real functions as defaults, so the unit
tests use in-memory fakes and part 3 or a later build can swap one piece (for example the
per-record `MatchLookup`, see docs/BUILD_LOG.md) without changing this function.
"""

import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol, runtime_checkable

from fanfeed.db.fixture_store import DatabaseFixtureStore
from fanfeed.db.match_lookup import DatabaseMatchLookup
from fanfeed.db.repositories import Connection, LeagueSummary, get_league_summaries
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import DatabaseError, FanFeedError, SourceError
from fanfeed.matching.alias_loader import load_alias_matcher
from fanfeed.matching.alias_matcher import AliasMatcher
from fanfeed.normalize.fixtures import NormalizedFixtures, normalize_fixtures
from fanfeed.normalize.lookup import MatchLookup
from fanfeed.pipeline.save_fixtures import (
    FixtureStore,
    SavePlan,
    SaveReport,
    batch_keys,
    decide_save,
    new_internal_match_id,
    save_fixtures,
)
from fanfeed.shared.redact import redact
from fanfeed.sources.capabilities import FixturesProvider
from fanfeed.sources.flashscore.config import FLASHSCORE_FIXTURES_CONFIG, FlashscoreFixturesConfig
from fanfeed.sources.parsing import Capability, ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.registry import AdapterNotRegisteredError

# Longest error text kept in a report (error texts are already free of secrets; this only keeps
# a report small).
MAX_FAILURE_TEXT = 300


class LoadRequestError(FanFeedError):
    """The request of `load_fixtures` is wrong: no league, a league key twice, or no league id.

    An unknown league key is the configuration's own `UnknownLeagueError`. All are raised before
    anything is fetched or read.
    """


class LoadMode(StrEnum):
    """What a run does with the plan."""

    WRITE = "write"
    DRY_RUN = "dry_run"


class LeagueStatus(StrEnum):
    """How one league ended."""

    SAVED = "saved"
    PLANNED = "planned"
    FAILED = "failed"


class FailureStage(StrEnum):
    """Where a typed failure came from."""

    SOURCE = "source"
    DATABASE = "database"


@dataclass(frozen=True, slots=True)
class LeagueFailure:
    """A typed failure of one league. The text is short and redacted (no URL, no secret)."""

    stage: FailureStage
    error_type: str
    message: str


@dataclass(frozen=True, slots=True)
class LeagueLoadReport:
    """The outcome of one league.

    SAVED (write mode): `report` is the save step's report and `plan` is None.
    PLANNED (dry-run): `report` holds the counts of what WOULD be done and `plan` is the full
    plan; nothing was written, so `written` is False.
    FAILED: `failure` says why; `report` and `plan` are None and nothing was written.
    """

    league_key: str
    league_id: str
    mode: LoadMode
    status: LeagueStatus
    report: SaveReport | None
    plan: SavePlan | None
    failure: LeagueFailure | None
    elapsed_seconds: float

    def __post_init__(self) -> None:
        failed = self.status is LeagueStatus.FAILED
        if failed != (self.failure is not None):
            raise ValueError("a failed league has a failure, and only a failed league has one")
        if failed != (self.report is None):
            raise ValueError("a failed league has no report, every other league has one")

    @property
    def succeeded(self) -> bool:
        return self.status is not LeagueStatus.FAILED

    @property
    def written(self) -> bool:
        """True only when the save step really wrote a row (never in dry-run)."""
        saved = self.status is LeagueStatus.SAVED
        return saved and self.report is not None and self.report.written


@dataclass(frozen=True, slots=True)
class LoadResult:
    """One report per requested league (in the order asked) and the overall result.

    `summaries` is the state of the database after the run, one per league in the order asked
    (empty when `summary_failure` is set). A failed summary read does not change `succeeded`.
    """

    mode: LoadMode
    leagues: tuple[LeagueLoadReport, ...]
    summaries: tuple[LeagueSummary, ...]
    summary_failure: LeagueFailure | None
    elapsed_seconds: float

    @property
    def succeeded(self) -> bool:
        """True only when every requested league succeeded. Held items are not a failure."""
        return bool(self.leagues) and all(item.succeeded for item in self.leagues)

    @property
    def failed_leagues(self) -> tuple[str, ...]:
        return tuple(item.league_key for item in self.leagues if not item.succeeded)

    @property
    def held_total(self) -> int:
        return sum(len(item.report.held) for item in self.leagues if item.report is not None)


# ---- what the function needs from outside -----------------------------------------------------


class LoadDatabase(Protocol):
    """The part of `fanfeed.db.pool.Database` that is used here (the real one fits)."""

    def connection(self) -> AbstractAsyncContextManager[Connection]: ...

    async def close(self) -> None: ...


class FixturesAccess(Protocol):
    """The source side: the fixtures adapter of a source, and a way to close what it uses.

    `AdapterRegistry` fits as it is (`aclose` closes every fetcher). `StaticFixturesAccess` wraps
    one adapter.
    """

    def fixtures(self, source: Source) -> FixturesProvider: ...

    async def aclose(self) -> None: ...


@runtime_checkable
class LeagueFixturesProvider(Protocol):
    """A fixtures adapter that takes the league key (the Flashscore adapter does, A07c)."""

    async def fetch_fixtures(self, league_key: str | None = None) -> ParseResult[FixtureRecord]: ...


class StaticFixturesAccess:
    """`FixturesAccess` around ONE adapter, plus the callbacks that close what it uses.

    For a run without a registry, for example the adapter of part 3's `--from-samples`, built on a
    `ReplayFetcher`: pass `replay.aclose` as a closer.
    """

    def __init__(self, adapter: FixturesProvider, *closers: Callable[[], Awaitable[None]]) -> None:
        self._adapter = adapter
        self._closers = closers

    def fixtures(self, source: Source) -> FixturesProvider:
        if source is not self._adapter.source:
            raise AdapterNotRegisteredError(source, Capability.FIXTURES)
        return self._adapter

    async def aclose(self) -> None:
        errors: list[Exception] = []
        for closer in self._closers:
            try:
                await closer()
            except Exception as exc:  # every closer must get its turn
                errors.append(exc)
        if errors:
            raise errors[0]


@dataclass(frozen=True, slots=True)
class LoadHooks:
    """The database pieces, each taking an open connection. The defaults are the real ones."""

    load_matcher: Callable[[Connection], Awaitable[AliasMatcher]] = load_alias_matcher
    make_lookup: Callable[[Connection], MatchLookup] = DatabaseMatchLookup
    make_store: Callable[[Connection], FixtureStore] = DatabaseFixtureStore
    read_summaries: Callable[
        [Connection, Sequence[str]], Awaitable[Mapping[str, LeagueSummary]]
    ] = get_league_summaries


REAL_HOOKS = LoadHooks()


def _utc_now() -> datetime:
    return datetime.now(UTC)


# ---- the run ----------------------------------------------------------------------------------


def _check_request(
    league_keys: Sequence[str],
    config: FlashscoreFixturesConfig,
    league_ids: Mapping[str, str] | None,
) -> tuple[tuple[str, ...], dict[str, str]]:
    """The checked keys and the map of league key to internal league id. Reads nothing."""
    keys = tuple(league_keys)
    if not keys:
        raise LoadRequestError("no league was requested")
    seen: set[str] = set()
    for key in keys:
        if key in seen:
            raise LoadRequestError(f"the league key {key!r} was requested twice")
        seen.add(key)
        config.league(key)  # raises UnknownLeagueError, naming the configured keys
    # The seeded internal league ids are our league keys (see flashscore/config.py).
    ids = dict(league_ids) if league_ids is not None else {key: key for key in keys}
    for key in keys:
        if key not in ids:
            raise LoadRequestError(f"no internal league id was given for the league key {key!r}")
    return keys, ids


def _failure(stage: FailureStage, exc: Exception) -> LeagueFailure:
    return LeagueFailure(stage, type(exc).__name__, redact(str(exc))[:MAX_FAILURE_TEXT])


def _report_from_plan(plan: SavePlan, elapsed_seconds: float) -> SaveReport:
    """The counts of a plan in the shape of a save report (what WOULD be done)."""
    return SaveReport(
        source=plan.source,
        league_id=plan.league_id,
        inserted=len(plan.inserts),
        updated=len(plan.updates),
        unchanged=plan.unchanged,
        mappings_added=len(plan.mappings),
        held=plan.held,
        warning_flags=plan.warning_flags,
        elapsed_seconds=elapsed_seconds,
    )


async def _plan_only(
    store: FixtureStore, normalized: NormalizedFixtures, now: datetime, new_id: Callable[[], str]
) -> SavePlan:
    """READ the stored state, then DECIDE. This is the whole dry-run: no write, no transaction."""
    source_ids, keys = batch_keys(normalized)
    state = await store.read_state(normalized.source, source_ids, keys)
    return decide_save(normalized, state, now=now, new_id=new_id)


async def _load_league(
    league_key: str,
    league_id: str,
    ids: Mapping[str, str],
    *,
    database: LoadDatabase,
    provider: LeagueFixturesProvider,
    mode: LoadMode,
    timer: Callable[[], float],
    now: Callable[[], datetime],
    new_id: Callable[[], str],
    hooks: LoadHooks,
) -> LeagueLoadReport:
    """One league. A typed source or database error becomes a failed report; the rest passes."""
    started = timer()
    moment = now()
    try:
        async with database.connection() as conn:
            matcher = await hooks.load_matcher(conn)
        parsed = await provider.fetch_fixtures(league_key)  # the ONE request of this league
        async with database.connection() as conn:
            normalized = await normalize_fixtures(
                parsed,
                league_key=league_key,
                league_ids=ids,
                matcher=matcher,
                lookup=hooks.make_lookup(conn),
                now=moment,
            )
        if mode is LoadMode.WRITE:
            async with database.connection() as conn:
                saved = await save_fixtures(
                    hooks.make_store(conn), normalized, now=moment, new_id=new_id, timer=timer
                )
            return LeagueLoadReport(
                league_key,
                league_id,
                mode,
                LeagueStatus.SAVED,
                saved,
                None,
                None,
                timer() - started,
            )
        async with database.connection() as conn:
            plan = await _plan_only(hooks.make_store(conn), normalized, moment, new_id)
        elapsed = timer() - started
        return LeagueLoadReport(
            league_key,
            league_id,
            mode,
            LeagueStatus.PLANNED,
            _report_from_plan(plan, elapsed),
            plan,
            None,
            elapsed,
        )
    except SourceError as exc:
        failure = _failure(FailureStage.SOURCE, exc)
    except DatabaseError as exc:
        failure = _failure(FailureStage.DATABASE, exc)
    return LeagueLoadReport(
        league_key, league_id, mode, LeagueStatus.FAILED, None, None, failure, timer() - started
    )


async def _read_summaries(
    database: LoadDatabase, league_ids: Sequence[str], hooks: LoadHooks
) -> tuple[tuple[LeagueSummary, ...], LeagueFailure | None]:
    """ONE query for all leagues. A typed database error is returned, not raised."""
    try:
        async with database.connection() as conn:
            found = await hooks.read_summaries(conn, league_ids)
    except DatabaseError as exc:
        return (), _failure(FailureStage.DATABASE, exc)
    return tuple(found.get(i, LeagueSummary(i, 0, None, None)) for i in league_ids), None


async def _run(
    league_keys: Sequence[str],
    database: LoadDatabase,
    fixtures_source: FixturesAccess,
    *,
    mode: LoadMode,
    timer: Callable[[], float],
    now: Callable[[], datetime],
    new_id: Callable[[], str],
    league_ids: Mapping[str, str] | None,
    config: FlashscoreFixturesConfig,
    hooks: LoadHooks,
) -> LoadResult:
    started = timer()
    keys, ids = _check_request(league_keys, config, league_ids)
    adapter: object = fixtures_source.fixtures(Source.FLASHSCORE)
    if not isinstance(adapter, LeagueFixturesProvider):
        raise LoadRequestError("the Flashscore fixtures adapter does not take a league key")
    provider = adapter
    reports: list[LeagueLoadReport] = []
    for key in keys:
        reports.append(
            await _load_league(
                key,
                ids[key],
                ids,
                database=database,
                provider=provider,
                mode=mode,
                timer=timer,
                now=now,
                new_id=new_id,
                hooks=hooks,
            )
        )
    summaries, summary_failure = await _read_summaries(database, [ids[k] for k in keys], hooks)
    return LoadResult(mode, tuple(reports), summaries, summary_failure, timer() - started)


async def _close_all(database: LoadDatabase, fixtures_source: FixturesAccess) -> None:
    """Close the fetchers, then the pool. Both are tried; the first error is raised."""
    errors: list[Exception] = []
    for closer in (fixtures_source.aclose, database.close):
        try:
            await closer()
        except Exception as exc:  # the pool must still be closed if the fetchers fail
            errors.append(exc)
    if errors:
        raise errors[0]


async def load_fixtures(
    league_keys: Sequence[str],
    database: LoadDatabase,
    fixtures_source: FixturesAccess,
    *,
    mode: LoadMode,
    timer: Callable[[], float] = time.monotonic,
    now: Callable[[], datetime] = _utc_now,
    new_id: Callable[[], str] = new_internal_match_id,
    league_ids: Mapping[str, str] | None = None,
    config: FlashscoreFixturesConfig = FLASHSCORE_FIXTURES_CONFIG,
    hooks: LoadHooks = REAL_HOOKS,
) -> LoadResult:
    """Run the requested leagues, one after the other. See the module text for the rules.

    `mode` has no default on purpose: whoever calls this says whether rows may be written.
    `timer` measures seconds (injected, so a test needs no real clock); `now` gives the
    timezone-aware current time (used as `updated_at` of changed rows); `new_id` makes internal
    match ids. `league_ids` maps a league key to its internal league id; the default is the key
    itself, which is what the seed migration uses. The function closes `fixtures_source` and
    `database` before it returns or raises.
    """
    try:
        result = await _run(
            league_keys,
            database,
            fixtures_source,
            mode=mode,
            timer=timer,
            now=now,
            new_id=new_id,
            league_ids=league_ids,
            config=config,
            hooks=hooks,
        )
    except BaseException:
        # The first error is the one to show: an error of the cleanup is dropped.
        with suppress(Exception):
            await _close_all(database, fixtures_source)
        raise
    await _close_all(database, fixtures_source)
    return result


if __name__ == "__main__":
    # `python -m fanfeed.pipeline.load_fixtures` (A08b part 3). The command itself lives in
    # `load_fixtures_command`; nothing runs when this module is imported.
    import sys

    from fanfeed.pipeline.load_fixtures_command import main

    sys.exit(main())
