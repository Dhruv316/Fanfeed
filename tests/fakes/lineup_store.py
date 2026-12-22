"""An in-memory `LineupStore` for the lineups save step tests (A14a). It lives under tests/.

It plays `db/match_lineups.py` on a made-up table: `read_lineups` answers from the rows, and
`apply_writes` follows the SQL of the real repository (removals, then updates, then inserts; an
insert of a stored entry is ignored; an update writes only when a column really differs; a
missing row is counted as not found; a clashing shirt number is refused as the table's unique
index would). A batch is applied to a copy and kept only when it ends without an error. It records
every call. It proves nothing about PostgreSQL: the integration tests do that.
"""

from collections.abc import Sequence
from dataclasses import replace

from fanfeed.db.match_lineups import (
    LineupApplyCounts,
    LineupInsert,
    LineupRemoval,
    LineupUpdate,
    LineupWrite,
    StoredLineupRow,
)
from fanfeed.domain.enums import Source

Table = dict[tuple[str, str, str, str], StoredLineupRow]


class ShirtClash(Exception):
    """The made-up table refused a second row with the same shirt number."""


class InMemoryLineupStore:
    def __init__(self) -> None:
        self.rows: Table = {}
        self.read_calls: list[tuple[Source, tuple[str, ...]]] = []
        self.apply_calls: list[tuple[LineupWrite, ...]] = []
        self.fail_with: Exception | None = None
        self._next_id = 1

    async def read_lineups(
        self, source: Source, match_ids: Sequence[str]
    ) -> dict[str, tuple[StoredLineupRow, ...]]:
        self.read_calls.append((source, tuple(match_ids)))
        found: dict[str, list[StoredLineupRow]] = {}
        for row in self.rows.values():
            if row.source is source and row.match_id in match_ids:
                found.setdefault(row.match_id, []).append(row)
        return {match_id: tuple(rows) for match_id, rows in found.items()}

    async def apply_writes(self, writes: Sequence[LineupWrite]) -> LineupApplyCounts:
        self.apply_calls.append(tuple(writes))
        rows = dict(self.rows)
        counts = LineupApplyCounts()
        for kind in (LineupRemoval, LineupUpdate, LineupInsert):
            for write in writes:
                if isinstance(write, kind):
                    counts += self._one(rows, write)
        if self.fail_with is not None:
            raise self.fail_with
        self.rows = rows
        return counts

    def _clash(self, rows: Table, row: StoredLineupRow) -> bool:
        return row.shirt_number is not None and any(
            o.shirt_number == row.shirt_number
            and (o.match_id, o.source, o.team_id) == (row.match_id, row.source, row.team_id)
            and o.lineup_key != row.lineup_key
            for o in rows.values()
        )

    def _one(self, rows: Table, write: LineupWrite) -> LineupApplyCounts:
        target = (write.match_id, write.team_id, write.lineup_key, write.source.value)
        if isinstance(write, LineupInsert):
            if target in rows:
                return LineupApplyCounts(unchanged=1)
            row = StoredLineupRow(
                id=f"made-up-{self._next_id}",
                match_id=write.match_id,
                team_id=write.team_id,
                lineup_key=write.lineup_key,
                player_name=write.player_name,
                source_player_id=write.source_player_id,
                role=write.role,
                shirt_number=write.shirt_number,
                position=write.position,
                source=write.source,
            )
            if self._clash(rows, row):
                raise ShirtClash
            rows[target] = row
            self._next_id += 1
            return LineupApplyCounts(inserted=1)
        old = rows.get(target)
        if old is None:
            return LineupApplyCounts(not_found=1)
        if isinstance(write, LineupRemoval):
            del rows[target]
            return LineupApplyCounts(removed=1)
        values = {change.column.value: change.value for change in write.changes}
        if all(getattr(old, name) == value for name, value in values.items()):
            return LineupApplyCounts(unchanged=1)
        new = replace(old, **values)  # type: ignore[arg-type]
        if self._clash(rows, new):
            raise ShirtClash
        rows[target] = new
        return LineupApplyCounts(updated=1)
