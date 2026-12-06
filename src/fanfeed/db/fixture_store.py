"""The database `FixtureStore` (A08b part 1): the save step's reads and writes on PostgreSQL.

It implements the protocol of `fanfeed/pipeline/save_fixtures.py` on top of the batch repository
functions (`get_match_states_by_mapping`, `get_match_states_by_natural_keys`, `insert_matches`,
`update_match_contents`, `add_match_mappings`). It takes an open connection, like every repository
function.

TRANSACTION. `transaction()` is `conn.transaction()`. On a connection that has not run a query
yet (a fresh `Database.connection()`), it starts a real transaction: commit at the end, rollback
on any error. If the connection already ran queries (so psycopg is inside an implicit
transaction), psycopg makes a SAVEPOINT instead: a failure still undoes everything of the block,
and the outer transaction decides about the rest. Use a fresh connection for the save.
"""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

from fanfeed.db.errors import translating_errors
from fanfeed.db.repositories import (
    Connection,
    MatchContentUpdate,
    NaturalKey,
    add_match_mappings,
    get_match_states_by_mapping,
    get_match_states_by_natural_keys,
    insert_matches,
    update_match_contents,
)
from fanfeed.domain.enums import Source
from fanfeed.domain.models import Match
from fanfeed.pipeline.save_fixtures import StoredState


class DatabaseFixtureStore:
    """Implements `FixtureStore` on an open connection."""

    def __init__(self, conn: Connection) -> None:
        self._conn = conn

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        with translating_errors():
            async with self._conn.transaction():
                yield

    async def read_state(
        self, source: Source, source_match_ids: Sequence[str], keys: Sequence[NaturalKey]
    ) -> StoredState:
        by_mapping = await get_match_states_by_mapping(self._conn, source, source_match_ids)
        by_key = await get_match_states_by_natural_keys(self._conn, keys)
        return StoredState(by_mapping=by_mapping, by_key=by_key)

    async def insert_matches(self, matches: Sequence[Match]) -> int:
        return await insert_matches(self._conn, matches)

    async def update_matches(self, updates: Sequence[MatchContentUpdate]) -> int:
        return await update_match_contents(self._conn, updates)

    async def add_mappings(self, source: Source, links: Sequence[tuple[str, str]]) -> int:
        return await add_match_mappings(self._conn, source, links)
