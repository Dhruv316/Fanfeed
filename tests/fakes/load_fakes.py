"""Fakes for the `load_fixtures` tests (A08b part 2). They live under tests/. All data is MADE UP.

- `FakeDatabase`: the pool. `connection()` hands out an opaque object (the fake hooks never use
  it), and it counts the connections it gave out and the calls of `close()`.
- `FakeLeagueAdapter`: a fixtures adapter that answers each league key with a made-up parse result
  or raises the exception that the test queued. It records every call.
- `NoNetworkFetcher`: a `Fetcher` that fails the test if anything reaches it.
- `made_up_hooks`: the database pieces of `load_fixtures` on top of `InMemoryFixtureStore`, which
  is the lookup and the store at the same time. `StoreSequence` can give one chosen call a store
  whose writes fail, to isolate a database error in one league.
- `MADE_UP_CONFIG`: two made-up Flashscore leagues, so no real URL or league key is involved.

None of this proves anything about PostgreSQL (the integration tests do).
"""

from collections.abc import AsyncIterator, Collection, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import cast

from fanfeed.db.repositories import Connection, LeagueSummary, MatchContentUpdate, NaturalKey
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import DatabaseQueryError
from fanfeed.domain.models import Match
from fanfeed.matching.alias_matcher import AliasMatcher
from fanfeed.normalize.lookup import MatchLookup
from fanfeed.pipeline.load_fixtures import LoadHooks
from fanfeed.pipeline.save_fixtures import FixtureStore, StoredState
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.flashscore.config import FlashscoreFixturesConfig, FlashscoreLeague
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from tests.fakes.fixture_store import InMemoryFixtureStore
from tests.fakes.made_up_fixtures import LEAGUE_KEY, OTHER_LEAGUE_KEY, made_up_matcher

MADE_UP_CONFIG = FlashscoreFixturesConfig(
    base_url="https://made-up.invalid",
    path_pattern="/{country_slug}/{league_slug}/",
    headers=(),
    leagues=(
        FlashscoreLeague(LEAGUE_KEY, "made-up-country", "made-up-one", "made-up-t1", "made-up-s1"),
        FlashscoreLeague(
            OTHER_LEAGUE_KEY, "made-up-country", "made-up-two", "made-up-t2", "made-up-s2"
        ),
    ),
)


class FakeDatabase:
    """The pool, as far as `load_fixtures` uses it."""

    def __init__(self) -> None:
        self.connections_opened = 0
        self.close_calls = 0
        self.close_error: Exception | None = None

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[Connection]:
        self.connections_opened += 1
        yield cast(Connection, object())

    async def close(self) -> None:
        self.close_calls += 1
        if self.close_error is not None:
            raise self.close_error


class FakeLeagueAdapter:
    """A fixtures adapter with one queued outcome per league key. Records every call."""

    def __init__(self, outcomes: Mapping[str, ParseResult[FixtureRecord] | Exception]) -> None:
        self._outcomes = dict(outcomes)
        self.calls: list[str | None] = []

    @property
    def source(self) -> Source:
        return Source.FLASHSCORE

    async def fetch_fixtures(self, league_key: str | None = None) -> ParseResult[FixtureRecord]:
        self.calls.append(league_key)
        assert league_key is not None, "load_fixtures must always pass the league key"
        outcome = self._outcomes[league_key]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class NoNetworkFetcher:
    """A `Fetcher` for tests that must never fetch: any request is a failure of the test."""

    def __init__(self) -> None:
        self.requests = 0
        self.closed = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.requests += 1
        raise AssertionError("a test reached the network (NoNetworkFetcher.fetch was called)")

    async def aclose(self) -> None:
        self.closed += 1


class WriteRejectingStore:
    """Reads and transactions go to the inner store; every write fails with a typed error."""

    def __init__(self, inner: InMemoryFixtureStore) -> None:
        self._inner = inner

    def transaction(self) -> AbstractAsyncContextManager[None]:
        return self._inner.transaction()

    async def read_state(
        self, source: Source, source_match_ids: Sequence[str], keys: Sequence[NaturalKey]
    ) -> StoredState:
        return await self._inner.read_state(source, source_match_ids, keys)

    async def insert_matches(self, matches: Sequence[Match]) -> int:
        raise DatabaseQueryError("made-up database failure while inserting")

    async def update_matches(self, updates: Sequence[MatchContentUpdate]) -> int:
        raise DatabaseQueryError("made-up database failure while updating")

    async def add_mappings(self, source: Source, links: Sequence[tuple[str, str]]) -> int:
        raise DatabaseQueryError("made-up database failure while linking")


class StoreSequence:
    """`make_store` for the hooks. The calls are numbered from 1; the numbers in `bad_calls` get a
    store whose writes fail. Every other call gets the inner store itself."""

    def __init__(self, inner: InMemoryFixtureStore, bad_calls: Collection[int] = ()) -> None:
        self._inner = inner
        self._bad_calls = set(bad_calls)
        self.calls = 0

    def __call__(self, conn: Connection) -> FixtureStore:
        self.calls += 1
        if self.calls in self._bad_calls:
            return cast(FixtureStore, WriteRejectingStore(self._inner))
        return self._inner


def made_up_hooks(
    store: InMemoryFixtureStore,
    *,
    make_store: StoreSequence | None = None,
    matcher: AliasMatcher | None = None,
    matcher_error: Exception | None = None,
    summaries_error: Exception | None = None,
) -> LoadHooks:
    """The database pieces of `load_fixtures`, answered from `store` (no SQL anywhere)."""
    chosen = matcher if matcher is not None else made_up_matcher()

    async def load_matcher(conn: Connection) -> AliasMatcher:
        if matcher_error is not None:
            raise matcher_error
        return chosen

    def make_lookup(conn: Connection) -> MatchLookup:
        return store

    def default_store(conn: Connection) -> FixtureStore:
        return store

    async def read_summaries(
        conn: Connection, league_ids: Sequence[str]
    ) -> Mapping[str, LeagueSummary]:
        if summaries_error is not None:
            raise summaries_error
        found: dict[str, LeagueSummary] = {}
        for league_id in league_ids:
            kickoffs = [m.kickoff for m in store.matches.values() if m.league_id == league_id]
            if kickoffs:  # a league without matches is left out: the function fills in zero
                first, last = min(kickoffs), max(kickoffs)
                found[league_id] = LeagueSummary(league_id, len(kickoffs), first, last)
        return found

    return LoadHooks(
        load_matcher=load_matcher,
        make_lookup=make_lookup,
        make_store=make_store if make_store is not None else default_store,
        read_summaries=read_summaries,
    )
