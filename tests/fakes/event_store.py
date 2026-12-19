"""An in-memory `EventStore` for the events save step tests (A14c step 3). It lives under tests/.

It plays the repository of `db/match_events.py` on a made-up table: `read_events` answers from
the rows, `apply_writes` follows the SQL of the real repository (an insert is ignored when the
(match, key) pair exists, an update, void or reinstate finds its row by match, key and source and
writes only when something really differs, a missing row is counted as not found, the key, the
source and the match are never changed). A batch is applied to a copy and kept only when it ends
without an error, so a failing batch leaves nothing behind. It records every call (`read_calls`,
`apply_calls`). It proves nothing about PostgreSQL: the integration tests do that.
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime

from fanfeed.db.match_events import (
    EventApplyCounts,
    EventInsert,
    EventReinstate,
    EventUpdate,
    EventVoid,
    EventWrite,
    StoredEventRow,
)
from fanfeed.domain.enums import EventStatus, Source

Table = dict[tuple[str, str], StoredEventRow]


class InMemoryEventStore:
    def __init__(self) -> None:
        self.rows: Table = {}
        self.updated_at: dict[tuple[str, str], datetime] = {}
        self.read_calls: list[tuple[Source, tuple[str, ...]]] = []
        self.apply_calls: list[tuple[EventWrite, ...]] = []
        self.fail_with: Exception | None = None
        self._next_id = 1

    def put(self, row: StoredEventRow, updated_at: datetime | None = None) -> None:
        self.rows[(row.match_id, row.dedupe_key)] = row
        if updated_at is not None:
            self.updated_at[(row.match_id, row.dedupe_key)] = updated_at

    def snapshot(self) -> tuple[Table, dict[tuple[str, str], datetime]]:
        return dict(self.rows), dict(self.updated_at)

    async def read_events(
        self, source: Source, match_ids: Sequence[str]
    ) -> dict[str, tuple[StoredEventRow, ...]]:
        self.read_calls.append((source, tuple(match_ids)))
        found: dict[str, list[StoredEventRow]] = {}
        for row in self.rows.values():
            if row.source is source and row.match_id in match_ids:
                found.setdefault(row.match_id, []).append(row)
        return {
            match_id: tuple(sorted(rows, key=lambda r: (r.minute, r.added_time or 0, r.id)))
            for match_id, rows in found.items()
        }

    async def apply_writes(self, writes: Sequence[EventWrite]) -> EventApplyCounts:
        self.apply_calls.append(tuple(writes))
        rows = dict(self.rows)
        stamps = dict(self.updated_at)
        counts = EventApplyCounts()
        for write in writes:
            counts += self._one(rows, stamps, write)
        if self.fail_with is not None:
            raise self.fail_with
        self.rows, self.updated_at = rows, stamps
        return counts

    def _one(
        self, rows: Table, stamps: dict[tuple[str, str], datetime], write: EventWrite
    ) -> EventApplyCounts:
        target = (write.match_id, write.dedupe_key)
        if isinstance(write, EventInsert):
            if target in rows:
                return EventApplyCounts(unchanged=1)
            rows[target] = StoredEventRow(
                id=f"made-up-{self._next_id}",
                match_id=write.match_id,
                dedupe_key=write.dedupe_key,
                type=write.type,
                status=EventStatus.VALID,
                voided_at=None,
                minute=write.minute,
                added_time=write.added_time,
                team_id=write.team_id,
                player_name=write.player_name,
                assist_player_name=write.assist_player_name,
                colour=write.colour,
                player_on_name=write.player_on_name,
                player_off_name=write.player_off_name,
                source_event_id=write.source_event_id,
                raw_kind=write.raw_kind,
                source=write.source,
            )
            stamps[target] = write.updated_at
            self._next_id += 1
            return EventApplyCounts(inserted=1)
        row = rows.get(target)
        if row is None or row.source is not write.source:
            return EventApplyCounts(not_found=1)
        if isinstance(write, EventUpdate):
            values = {change.column.value: change.value for change in write.changes}
            if all(getattr(row, name) == value for name, value in values.items()):
                return EventApplyCounts(unchanged=1)
            rows[target] = replace(row, **values)  # type: ignore[arg-type]
            stamps[target] = write.updated_at
            return EventApplyCounts(updated=1)
        if isinstance(write, EventVoid):
            if row.status is EventStatus.VOIDED:
                return EventApplyCounts(unchanged=1)
            rows[target] = replace(row, status=EventStatus.VOIDED, voided_at=write.at)
            stamps[target] = write.at
            return EventApplyCounts(voided=1)
        assert isinstance(write, EventReinstate)
        if row.status is EventStatus.VALID:
            return EventApplyCounts(unchanged=1)
        rows[target] = replace(row, status=EventStatus.VALID, voided_at=None)
        stamps[target] = write.at
        return EventApplyCounts(reinstated=1)
