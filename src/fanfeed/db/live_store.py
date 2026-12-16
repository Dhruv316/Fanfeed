"""The database `LiveStore` (A12 step 1): the live save step's reads and writes on PostgreSQL.

It implements the protocol of `fanfeed/pipeline/save_live.py` on an open connection, like
`DatabaseFixtureStore`. The mapping lookup is the EXISTING batch function
`get_match_states_by_mapping` (source match id to stored match, one query); only the internal id
is used from its answer. Queries per live poll: 1 (mapping) + 1 (live fields) + at most 1 (update).

TRANSACTION. `transaction()` is `conn.transaction()` (see `DatabaseFixtureStore`): use a fresh
connection from `Database.connection()`.
"""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

from fanfeed.db.errors import translating_errors
from fanfeed.db.live_matches import LiveRowUpdate, get_live_states, update_live_fields
from fanfeed.db.repositories import Connection, get_match_states_by_mapping
from fanfeed.domain.enums import Source
from fanfeed.validate.live_update_types import StoredLiveState


class DatabaseLiveStore:
    """Implements `LiveStore` on an open connection."""

    def __init__(self, conn: Connection) -> None:
        self._conn = conn

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        with translating_errors():
            async with self._conn.transaction():
                yield

    async def read_id_map(self, source: Source, source_match_ids: Sequence[str]) -> dict[str, str]:
        states = await get_match_states_by_mapping(self._conn, source, source_match_ids)
        return {source_id: state.id for source_id, state in states.items()}

    async def read_live_states(
        self, match_ids: Sequence[str], *, include_live: bool = False
    ) -> dict[str, StoredLiveState]:
        return await get_live_states(self._conn, match_ids, include_live=include_live)

    async def apply_live_updates(self, updates: Sequence[LiveRowUpdate]) -> int:
        return await update_live_fields(self._conn, updates)
