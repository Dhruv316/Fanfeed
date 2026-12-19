"""The database `EventStore` (A14c step 3): the events save step's reads and writes on PostgreSQL.

It implements the protocol of `fanfeed/pipeline/save_events.py` on an open connection, like
`DatabaseLiveStore`. It adds nothing of its own: the read is `get_stored_events` (ONE query) and
the write is `apply_event_writes` (ONE transaction, at most four statements), both from
`db/match_events.py`.
"""

from collections.abc import Sequence

from fanfeed.db.match_events import (
    EventApplyCounts,
    EventWrite,
    StoredEventRow,
    apply_event_writes,
    get_stored_events,
)
from fanfeed.db.repositories import Connection
from fanfeed.domain.enums import Source


class DatabaseEventStore:
    """Implements `EventStore` on an open connection."""

    def __init__(self, conn: Connection) -> None:
        self._conn = conn

    async def read_events(
        self, source: Source, match_ids: Sequence[str]
    ) -> dict[str, tuple[StoredEventRow, ...]]:
        return await get_stored_events(self._conn, source, match_ids)

    async def apply_writes(self, writes: Sequence[EventWrite]) -> EventApplyCounts:
        return await apply_event_writes(self._conn, writes)
