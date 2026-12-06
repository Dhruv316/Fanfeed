"""`load_fixtures` (A08b part 2) on fakes: no database, no network.

All data is MADE UP (`tests/fakes/made_up_fixtures.py`, `tests/fakes/load_fakes.py`): two made-up
leagues, made-up teams, an in-memory store that is also the lookup, a fake pool and a fake
adapter. The one test that uses the REAL Flashscore samples (replay path) only READS them and
skips with a reason when they are absent. Nothing here proves that PostgreSQL accepts the SQL:
that is `tests/integration/test_load_fixtures_integration.py`.
"""

import itertools
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fanfeed.db.repositories import LeagueSummary
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    DatabaseUnavailableError,
    SourceBlockedError,
    SourceFormatError,
)
from fanfeed.matching.alias_matcher import AliasMatcher
from fanfeed.pipeline.load_fixtures import (
    FailureStage,
    LeagueLoadReport,
    LeagueStatus,
    LoadMode,
    LoadRequestError,
    LoadResult,
    StaticFixturesAccess,
    load_fixtures,
)
from fanfeed.pipeline.save_fixtures import HoldReason
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.config import (
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    UnknownLeagueError,
    build_fixtures_url,
)
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.registry import AdapterRegistry
from fanfeed.sources.replay import ReplayError, ReplayFetcher, ReplaySelection
from tests.fakes.fixture_store import InMemoryFixtureStore
from tests.fakes.load_fakes import (
    MADE_UP_CONFIG,
    FakeDatabase,
    FakeLeagueAdapter,
    NoNetworkFetcher,
    StoreSequence,
    made_up_hooks,
)
from tests.fakes.made_up_fixtures import (
    ALPHA,
    BETA,
    GAMMA,
    KICKOFF,
    LEAGUE_ID,
    LEAGUE_IDS,
    LEAGUE_KEY,
    OTHER_LEAGUE_KEY,
    UNKNOWN,
    made_up_record,
    made_up_result,
)

BOTH = (LEAGUE_KEY, OTHER_LEAGUE_KEY)
OTHER_LEAGUE_ID = LEAGUE_IDS[OTHER_LEAGUE_KEY]
RUN_AT = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"
SAMPLES = FIXTURES_DIR / "flashscore"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}


def made_up_ids() -> Callable[[], str]:
    counter = itertools.count(1)
    return lambda: f"made-up-match-{next(counter)}"


def made_up_timer() -> Callable[[], float]:
    ticks = itertools.count(0)
    return lambda: float(next(ticks))


def one_fixture(league_key: str, source_id: str, away: str = BETA) -> FixtureRecord:
    return made_up_record(source_id, ALPHA, away, league=league_key)


Outcomes = dict[str, ParseResult[FixtureRecord] | Exception]


def both_pages() -> Outcomes:
    return {
        LEAGUE_KEY: made_up_result(one_fixture(LEAGUE_KEY, "src-1")),
        OTHER_LEAGUE_KEY: made_up_result(one_fixture(OTHER_LEAGUE_KEY, "src-2", GAMMA)),
    }


class Run:
    """One made-up run: the fakes, the closers' counter and the call of `load_fixtures`."""

    def __init__(
        self,
        outcomes: Outcomes | None = None,
        *,
        store: InMemoryFixtureStore | None = None,
        sequence: StoreSequence | None = None,
        matcher: AliasMatcher | None = None,
        matcher_error: Exception | None = None,
        summaries_error: Exception | None = None,
    ) -> None:
        self.store = store if store is not None else InMemoryFixtureStore()
        self.database = FakeDatabase()
        pages = outcomes if outcomes is not None else both_pages()
        self.adapter = FakeLeagueAdapter(pages)
        self.closed = 0
        self.access = StaticFixturesAccess(self.adapter, self._close)
        self.hooks = made_up_hooks(
            self.store,
            make_store=sequence,
            matcher=matcher,
            matcher_error=matcher_error,
            summaries_error=summaries_error,
        )

    async def _close(self) -> None:
        self.closed += 1

    async def go(self, keys: tuple[str, ...] = BOTH, mode: LoadMode = LoadMode.WRITE) -> LoadResult:
        return await load_fixtures(
            keys,
            self.database,
            self.access,
            mode=mode,
            timer=made_up_timer(),
            now=lambda: RUN_AT,
            new_id=made_up_ids(),
            league_ids=LEAGUE_IDS,
            config=MADE_UP_CONFIG,
            hooks=self.hooks,
        )

    def cleaned_up(self) -> bool:
        """Both the fetcher side and the pool were closed exactly once."""
        return self.closed == 1 and self.database.close_calls == 1


# ---- both leagues succeed ----------------------------------------------------------------------


async def test_made_up_both_leagues_succeed_and_are_reported_in_the_order_asked() -> None:
    run = Run()
    result = await run.go()
    assert result.succeeded is True
    assert [item.league_key for item in result.leagues] == [LEAGUE_KEY, OTHER_LEAGUE_KEY]
    assert [item.status for item in result.leagues] == [LeagueStatus.SAVED] * 2
    assert [item.league_id for item in result.leagues] == [LEAGUE_ID, OTHER_LEAGUE_ID]
    for item in result.leagues:
        assert item.report is not None
        assert (item.report.inserted, item.report.updated, item.report.mappings_added) == (1, 0, 1)
        assert item.plan is None
        assert item.failure is None
        assert item.written is True
    assert sorted(run.store.mappings) == ["src-1", "src-2"]
    assert len(run.store.matches) == 2
    assert result.failed_leagues == ()
    assert run.cleaned_up()


async def test_made_up_the_order_asked_is_the_order_run() -> None:
    run = Run()
    result = await run.go((OTHER_LEAGUE_KEY, LEAGUE_KEY))
    assert [item.league_key for item in result.leagues] == [OTHER_LEAGUE_KEY, LEAGUE_KEY]
    assert run.adapter.calls == [OTHER_LEAGUE_KEY, LEAGUE_KEY]


async def test_made_up_a_single_league_can_be_requested() -> None:
    run = Run()
    result = await run.go((LEAGUE_KEY,))
    assert [item.league_key for item in result.leagues] == [LEAGUE_KEY]
    assert run.adapter.calls == [LEAGUE_KEY]
    assert [summary.league_id for summary in result.summaries] == [LEAGUE_ID]


async def test_made_up_a_second_identical_run_writes_nothing() -> None:
    store = InMemoryFixtureStore()
    first = await Run(store=store).go()
    assert first.succeeded
    before = store.snapshot()
    second = await Run(store=store).go()
    assert second.succeeded
    for item in second.leagues:
        assert item.report is not None
        assert (item.report.inserted, item.report.updated, item.report.mappings_added) == (0, 0, 0)
        assert item.report.unchanged == 1
        assert item.written is False
    assert store.snapshot() == before


# ---- typed errors are isolated per league ------------------------------------------------------


async def test_made_up_a_typed_source_error_in_the_first_league_does_not_stop_the_second() -> None:
    blocked = SourceBlockedError(Source.FLASHSCORE, "made-up block", status=403)
    pages = both_pages()
    pages[LEAGUE_KEY] = blocked
    run = Run(pages)
    result = await run.go()
    first, second = result.leagues
    assert first.status is LeagueStatus.FAILED
    assert first.failure is not None
    assert first.failure.stage is FailureStage.SOURCE
    assert first.failure.error_type == "SourceBlockedError"
    assert first.report is None
    assert first.plan is None
    assert first.written is False
    assert second.status is LeagueStatus.SAVED
    assert second.written is True
    assert result.succeeded is False
    assert result.failed_leagues == (LEAGUE_KEY,)
    # Nothing of the failed league was written; the other league was saved.
    assert sorted(run.store.mappings) == ["src-2"]
    assert [state.league_id for state in run.store.matches.values()] == [OTHER_LEAGUE_ID]
    assert run.cleaned_up()


async def test_made_up_a_typed_source_error_in_the_second_league_keeps_the_first_saved() -> None:
    pages = both_pages()
    pages[OTHER_LEAGUE_KEY] = SourceFormatError(Source.FLASHSCORE, "made-up changed format")
    run = Run(pages)
    result = await run.go()
    assert [item.status for item in result.leagues] == [LeagueStatus.SAVED, LeagueStatus.FAILED]
    assert result.succeeded is False
    assert sorted(run.store.mappings) == ["src-1"]


async def test_made_up_a_typed_database_error_in_one_league_is_isolated_the_same_way() -> None:
    store = InMemoryFixtureStore()
    # Calls of `make_store` are numbered: league one saves with call 1, league two with call 2.
    run = Run(store=store, sequence=StoreSequence(store, bad_calls={1}))
    result = await run.go()
    first, second = result.leagues
    assert first.status is LeagueStatus.FAILED
    assert first.failure is not None
    assert first.failure.stage is FailureStage.DATABASE
    assert first.failure.error_type == "DatabaseQueryError"
    assert second.status is LeagueStatus.SAVED
    assert result.succeeded is False
    # The failed save was rolled back (the fake store restores its data like a rollback).
    assert sorted(store.mappings) == ["src-2"]
    assert run.cleaned_up()


async def test_made_up_a_database_error_while_building_the_matcher_means_no_request() -> None:
    error = DatabaseUnavailableError("made-up: the database is not reachable")
    run = Run(matcher_error=error)
    result = await run.go()
    assert [item.status for item in result.leagues] == [LeagueStatus.FAILED] * 2
    assert all(item.failure is not None for item in result.leagues)
    assert run.adapter.calls == []
    assert result.succeeded is False
    assert run.store.matches == {}


async def test_made_up_held_items_are_reported_but_are_not_a_failure() -> None:
    pages = both_pages()
    pages[LEAGUE_KEY] = made_up_result(
        one_fixture(LEAGUE_KEY, "src-1"),
        made_up_record("src-3", UNKNOWN, BETA, league=LEAGUE_KEY),
    )
    run = Run(pages)
    result = await run.go()
    assert result.succeeded is True
    first = result.leagues[0]
    assert first.report is not None
    assert first.report.inserted == 1
    assert [item.reason for item in first.report.held] == [HoldReason.FLAGS]
    assert result.held_total == 1
    assert "src-3" not in run.store.mappings


# ---- unexpected errors are not swallowed -------------------------------------------------------


async def test_made_up_an_unexpected_exception_propagates_after_the_cleanup() -> None:
    pages = both_pages()
    pages[LEAGUE_KEY] = RuntimeError("made-up bug")
    run = Run(pages)
    with pytest.raises(RuntimeError, match="made-up bug"):
        await run.go()
    assert run.cleaned_up()
    assert run.adapter.calls == [LEAGUE_KEY]  # the second league was not started
    assert run.store.matches == {}


async def test_made_up_an_unexpected_exception_in_the_second_league_keeps_the_first_saved() -> None:
    pages = both_pages()
    pages[OTHER_LEAGUE_KEY] = KeyError("made-up bug")
    run = Run(pages)
    with pytest.raises(KeyError):
        await run.go()
    assert run.cleaned_up()
    assert sorted(run.store.mappings) == ["src-1"]  # the first league's transaction was complete


async def test_made_up_an_error_of_the_cleanup_does_not_hide_the_first_error() -> None:
    pages = both_pages()
    pages[LEAGUE_KEY] = RuntimeError("made-up bug")
    run = Run(pages)
    run.database.close_error = OSError("made-up close failure")
    with pytest.raises(RuntimeError, match="made-up bug"):
        await run.go()
    assert run.database.close_calls == 1
    assert run.closed == 1


async def test_made_up_after_a_good_run_an_error_of_the_cleanup_is_raised() -> None:
    run = Run()
    run.database.close_error = OSError("made-up close failure")
    with pytest.raises(OSError, match="made-up close failure"):
        await run.go()
    assert run.closed == 1  # the fetcher side was closed even though the pool failed


# ---- the request is checked first --------------------------------------------------------------


async def test_made_up_an_unknown_league_key_fails_before_anything_is_fetched() -> None:
    run = Run()
    with pytest.raises(UnknownLeagueError, match="made-up-nowhere"):
        await run.go((LEAGUE_KEY, "made-up-nowhere"))
    assert run.adapter.calls == []
    assert run.database.connections_opened == 0
    assert run.store.matches == {}
    assert run.cleaned_up()


async def test_made_up_an_unknown_league_key_never_reaches_the_fetcher() -> None:
    fetcher = NoNetworkFetcher()
    adapter = FlashscoreFixturesAdapter(fetcher)
    database = FakeDatabase()
    store = InMemoryFixtureStore()
    access = StaticFixturesAccess(adapter, fetcher.aclose)
    with pytest.raises(UnknownLeagueError):
        await load_fixtures(
            ("made-up-nowhere",),
            database,
            access,
            mode=LoadMode.WRITE,
            hooks=made_up_hooks(store),
        )
    assert fetcher.requests == 0
    assert fetcher.closed == 1
    assert database.close_calls == 1
    assert database.connections_opened == 0


async def test_made_up_an_empty_request_and_a_repeated_key_are_typed_errors() -> None:
    run = Run()
    with pytest.raises(LoadRequestError, match="no league"):
        await run.go(())
    with pytest.raises(LoadRequestError, match="twice"):
        await run.go((LEAGUE_KEY, LEAGUE_KEY))
    assert run.adapter.calls == []
    assert run.database.connections_opened == 0


async def test_made_up_a_missing_league_id_is_a_typed_error_before_any_fetch() -> None:
    run = Run()
    with pytest.raises(LoadRequestError, match="internal league id"):
        await load_fixtures(
            BOTH,
            run.database,
            run.access,
            mode=LoadMode.WRITE,
            league_ids={LEAGUE_KEY: LEAGUE_ID},
            config=MADE_UP_CONFIG,
            hooks=run.hooks,
        )
    assert run.adapter.calls == []
    assert run.cleaned_up()


# ---- one request per league --------------------------------------------------------------------


async def test_made_up_the_fetcher_is_called_at_most_once_per_league() -> None:
    run = Run()
    await run.go()
    assert run.adapter.calls == [LEAGUE_KEY, OTHER_LEAGUE_KEY]
    dry = Run()
    await dry.go(mode=LoadMode.DRY_RUN)
    assert dry.adapter.calls == [LEAGUE_KEY, OTHER_LEAGUE_KEY]


async def test_made_up_a_failed_league_is_not_fetched_again() -> None:
    pages = both_pages()
    pages[LEAGUE_KEY] = SourceBlockedError(Source.FLASHSCORE, "made-up block", status=429)
    run = Run(pages)
    await run.go()
    assert run.adapter.calls == [LEAGUE_KEY, OTHER_LEAGUE_KEY]


# ---- dry-run -----------------------------------------------------------------------------------


async def test_made_up_dry_run_writes_nothing_and_returns_the_plan() -> None:
    store = InMemoryFixtureStore()
    store.reject_all_writes = True  # a write of rows would raise: dry-run must never try one
    run = Run(store=store)
    result = await run.go(mode=LoadMode.DRY_RUN)
    assert result.mode is LoadMode.DRY_RUN
    assert result.succeeded is True
    for item in result.leagues:
        assert item.status is LeagueStatus.PLANNED
        assert item.plan is not None
        assert len(item.plan.inserts) == 1
        assert item.report is not None
        assert (item.report.inserted, item.report.updated, item.report.mappings_added) == (1, 0, 1)
        assert item.written is False  # the counts are what WOULD be done
    assert store.write_rows == 0
    assert store.transactions == 0
    assert store.matches == {}
    assert store.mappings == {}
    assert set(store.calls) == {"read_state"}  # only reads happened
    assert run.cleaned_up()


async def test_made_up_dry_run_on_data_that_is_already_saved_plans_nothing() -> None:
    store = InMemoryFixtureStore()
    await Run(store=store).go()
    before = store.snapshot()
    result = await Run(store=store).go(mode=LoadMode.DRY_RUN)
    for item in result.leagues:
        assert item.report is not None
        assert (item.report.inserted, item.report.updated, item.report.mappings_added) == (0, 0, 0)
        assert item.report.unchanged == 1
    assert store.snapshot() == before


async def test_made_up_dry_run_still_isolates_a_typed_source_error() -> None:
    pages = both_pages()
    pages[OTHER_LEAGUE_KEY] = SourceFormatError(Source.FLASHSCORE, "made-up changed format")
    run = Run(pages)
    result = await run.go(mode=LoadMode.DRY_RUN)
    assert [item.status for item in result.leagues] == [LeagueStatus.PLANNED, LeagueStatus.FAILED]
    assert result.succeeded is False
    assert run.store.matches == {}


# ---- the summary -------------------------------------------------------------------------------


async def test_made_up_the_summary_is_returned_per_league_in_the_order_asked() -> None:
    pages = both_pages()
    later = KICKOFF.replace(day=20)
    pages[LEAGUE_KEY] = made_up_result(
        one_fixture(LEAGUE_KEY, "src-1"),
        made_up_record("src-4", ALPHA, GAMMA, later, league=LEAGUE_KEY),
    )
    run = Run(pages)
    result = await run.go((OTHER_LEAGUE_KEY, LEAGUE_KEY))
    assert result.summary_failure is None
    assert result.summaries == (
        LeagueSummary(OTHER_LEAGUE_ID, 1, KICKOFF, KICKOFF),
        LeagueSummary(LEAGUE_ID, 2, KICKOFF, later),
    )


async def test_made_up_the_summary_in_dry_run_is_the_current_state_with_zero_for_empty() -> None:
    run = Run()
    result = await run.go(mode=LoadMode.DRY_RUN)
    assert result.summaries == (
        LeagueSummary(LEAGUE_ID, 0, None, None),
        LeagueSummary(OTHER_LEAGUE_ID, 0, None, None),
    )


async def test_made_up_the_summary_is_read_once_after_all_leagues() -> None:
    run = Run()
    await run.go()
    # Per league: matcher, lookups, save = 3 connections; plus ONE for the summary.
    assert run.database.connections_opened == 2 * 3 + 1


async def test_made_up_a_failed_summary_read_is_recorded_and_does_not_change_the_result() -> None:
    error = DatabaseUnavailableError("made-up: the summary cannot be read")
    run = Run(summaries_error=error)
    result = await run.go()
    assert result.succeeded is True
    assert result.summaries == ()
    assert result.summary_failure is not None
    assert result.summary_failure.stage is FailureStage.DATABASE


# ---- cleanup, secrets, wiring ------------------------------------------------------------------


async def test_made_up_the_cleanup_runs_on_success() -> None:
    run = Run()
    await run.go()
    assert run.cleaned_up()


async def test_made_up_no_secret_is_in_any_report(monkeypatch: pytest.MonkeyPatch) -> None:
    secret_url = "postgresql://made-up-user:made-up-password-4711@made-up-host.invalid/made_up_db"
    monkeypatch.setenv("DATABASE_URL", secret_url)  # the function must never read it
    pieces = (secret_url, "made-up-password-4711", "made-up-user", "made-up-host")
    pages = both_pages()
    pages[LEAGUE_KEY] = SourceBlockedError(
        Source.FLASHSCORE, f"made-up block while calling {secret_url}", status=403
    )
    result = await Run(pages).go()
    for piece in pieces:
        assert piece not in repr(result)
    first = result.leagues[0]
    assert first.failure is not None
    assert "***" in first.failure.message  # the URL was redacted, not just dropped
    # The same for a database error whose text holds a URL.
    error = DatabaseUnavailableError(f"made-up failure at {secret_url}")
    failed = await Run(matcher_error=error).go()
    assert all(item.failure is not None for item in failed.leagues)
    for piece in pieces:
        assert piece not in repr(failed)


async def test_made_up_the_registry_fits_as_the_source_side_and_is_closed() -> None:
    registry = AdapterRegistry()
    adapter = FakeLeagueAdapter(both_pages())
    registry.register(adapter)
    database = FakeDatabase()
    store = InMemoryFixtureStore()
    result = await load_fixtures(
        BOTH,
        database,
        registry,
        mode=LoadMode.WRITE,
        timer=made_up_timer(),
        now=lambda: RUN_AT,
        new_id=made_up_ids(),
        league_ids=LEAGUE_IDS,
        config=MADE_UP_CONFIG,
        hooks=made_up_hooks(store),
    )
    assert result.succeeded is True
    assert adapter.calls == [LEAGUE_KEY, OTHER_LEAGUE_KEY]
    assert database.close_calls == 1


def test_made_up_a_league_report_checks_that_failure_and_report_agree() -> None:
    with pytest.raises(ValueError, match="failure"):
        LeagueLoadReport(
            LEAGUE_KEY, LEAGUE_ID, LoadMode.WRITE, LeagueStatus.FAILED, None, None, None, 0.0
        )
    with pytest.raises(ValueError, match="report"):
        LeagueLoadReport(
            LEAGUE_KEY, LEAGUE_ID, LoadMode.WRITE, LeagueStatus.SAVED, None, None, None, 0.0
        )


def test_made_up_an_empty_result_is_not_a_success() -> None:
    empty = LoadResult(LoadMode.WRITE, (), (), None, 0.0)
    assert empty.succeeded is False


# ---- the replay path on the REAL samples (read only) -------------------------------------------


async def test_real_samples_replay_path_makes_one_request_per_league_and_no_network() -> None:
    for file_name in PAGES.values():
        if not (SAMPLES / file_name).is_file():
            pytest.skip(f"real sample {file_name} is not in tests/fixtures/flashscore")
    routes = {
        build_fixtures_url(key): ReplaySelection(file_name=name) for key, name in PAGES.items()
    }
    replay = ReplayFetcher(FIXTURES_DIR, Source.FLASHSCORE, routes=routes)
    adapter = FlashscoreFixturesAdapter(replay)
    database = FakeDatabase()
    store = InMemoryFixtureStore()
    # An empty alias table: no team is known, so every fixture is HELD (made-up setup). That
    # still runs the whole path: replay, parse, normalize, save step, summary.
    hooks = made_up_hooks(store, matcher=AliasMatcher([]))
    result = await load_fixtures(
        (PREMIER_LEAGUE_KEY, LA_LIGA_KEY),
        database,
        StaticFixturesAccess(adapter, replay.aclose),
        mode=LoadMode.WRITE,
        hooks=hooks,
    )
    assert result.succeeded is True  # held items are not a failure
    assert result.held_total > 0
    assert [item.league_key for item in result.leagues] == [PREMIER_LEAGUE_KEY, LA_LIGA_KEY]
    assert len(replay.requests) == 2
    assert [request.url for request in replay.requests] == [
        build_fixtures_url(PREMIER_LEAGUE_KEY),
        build_fixtures_url(LA_LIGA_KEY),
    ]
    assert sorted(replay.served_files) == sorted(PAGES.values())
    assert store.matches == {}
    assert database.close_calls == 1
    # The replay fetcher was closed by `load_fixtures` (a closed one refuses to serve).
    url = build_fixtures_url(LA_LIGA_KEY)
    with pytest.raises(ReplayError, match="closed"):
        await replay.fetch(FetchRequest(source=Source.FLASHSCORE, url=url, expect="html"))
