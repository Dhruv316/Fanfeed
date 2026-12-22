"""The database `LineupStore` (A14a): the lineup save step's reads and writes on PostgreSQL.

It implements the protocol of `fanfeed/pipeline/save_lineups.py` on an open connection, like
`DatabaseEventStore`. It adds nothing of its own: the read is `get_stored_lineups` (ONE query) and
the write is `apply_lineup_writes` (ONE transaction, at most three statements), both from
`db/match_lineups.py`.
"""

from collections.abc import Sequence

from fanfeed.db.match_lineups import (
    LineupApplyCounts,
    LineupWrite,
    StoredLineupRow,
    apply_lineup_writes,
    get_stored_lineups,
)
from fanfeed.db.repositories import Connection
from fanfeed.domain.enums import Source


class DatabaseLineupStore:
    """Implements `LineupStore` on an open connection."""

    def __init__(self, conn: Connection) -> None:
        self._conn = conn

    async def read_lineups(
        self, source: Source, match_ids: Sequence[str]
    ) -> dict[str, tuple[StoredLineupRow, ...]]:
        return await get_stored_lineups(self._conn, source, match_ids)

    async def apply_writes(self, writes: Sequence[LineupWrite]) -> LineupApplyCounts:
        return await apply_lineup_writes(self._conn, writes)
