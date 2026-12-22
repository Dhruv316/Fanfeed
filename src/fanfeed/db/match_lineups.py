"""The lineups repository (A14a): ONE batch read and ONE batch apply on `match_lineups`.

This module is the whole contact of the pipeline with the `match_lineups` table. It knows nothing
about the lineup rules: it reads rows and applies writes that somebody else already decided. The
save step (`pipeline/save_lineups.py`) turns the decisions of `decide_lineup_update` into the
small typed classes below. Nothing from `fanfeed.validate` is imported here.

READ (`get_stored_lineups`): ONE query for any number of match ids and ONE source. The answer is
keyed by the INTERNAL match id; a match without stored entries is absent. No query at all for an
empty set of match ids.

APPLY (`apply_lineup_writes`): all the writes of one batch in ONE transaction, with at most THREE
statements, one per kind of write, whatever the number of players or matches. They run in this
fixed order: removals, updates, inserts (a kind that is not in the batch is skipped). The order
matters: a removal frees a shirt number before an update or an insert may use it, and an update
frees one before an insert may use it (the table keeps one row per shirt number in a team).
- `LineupRemoval`: the CONFIRMED removal of one stored entry. It is the only statement of this
  module that takes a row away, and it lives in `_remove_entries` alone.
- `LineupUpdate`: only the columns it lists (`None` is a real value: a position cleared). The row
  is found by match id, team id, lineup key and source.
- `LineupInsert`: all the fields of a new entry. `ON CONFLICT (match_id, source, team_id,
  lineup_key) DO NOTHING`: an entry that is already stored (a repeated or a concurrent insert)
  creates nothing and raises nothing.
Every update compares inside its own statement (`IS DISTINCT FROM`) and writes a row ONLY when it
really differs, so a repeated batch writes nothing and gives no row a new version (no Realtime
message). Updates never touch the key, the team, the match or the source.

THE CLOCK. `updated_at` means "last content change" (A04). Like every A04 write, the time comes
from the CALLER as a timezone-aware value. The repository never reads the database clock for it.
A row that is not really changed keeps its `updated_at`. Only `created_at` is the database's own
`now()` (its default).

NOT FOUND. An update or a removal whose target row does not exist (a race, or a wrong key)
changes nothing and is counted in `not_found`. It is reported, never invented, and not an error.

ATOMICITY. The batch runs inside `conn.transaction()`. A failing statement rolls the WHOLE batch
back and leaves as a typed `DatabaseError` without driver text (so no row value and no secret).
Called inside a transaction that is already open, it is a savepoint.

A batch must not name the same entry (match id, team id, key and source) twice: that is a
`ValueError` before any query.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, LiteralString, assert_never

from psycopg.types.json import Jsonb

from fanfeed.db.errors import translating_errors
from fanfeed.db.repositories import Connection, _fetch_rows, _iso
from fanfeed.domain.enums import LineupRole, Source

# The most statements one apply runs: one per kind of write. The constant is checked by tests.
MAX_APPLY_STATEMENTS = 3
# The queries of one read.
READ_QUERIES = 1

_GET_STORED_LINEUPS: LiteralString = """
SELECT id, match_id, team_id, lineup_key, player_name, source_player_id, role, shirt_number,
       position, source
FROM public.match_lineups
WHERE source = %s AND match_id = ANY(%s)
ORDER BY match_id, team_id, role DESC, shirt_number NULLS LAST, id
"""

_INSERT_LINEUPS: LiteralString = """
INSERT INTO public.match_lineups AS l (
    match_id, team_id, lineup_key, player_name, source_player_id, role, shirt_number, position,
    source, updated_at
)
SELECT x.match_id, x.team_id, x.lineup_key, x.player_name, x.source_player_id, x.role,
       x.shirt_number, x.position, x.source, x.updated_at
FROM jsonb_to_recordset(%s::jsonb) AS x (
    match_id text, team_id text, lineup_key text, player_name text, source_player_id text,
    role text, shirt_number smallint, position text, source text, updated_at timestamptz
)
ON CONFLICT (match_id, source, team_id, lineup_key) DO NOTHING
RETURNING l.id
"""

# Both statements below end in the same three counts. `sent` is the number of writes, `found` how
# many of them have a target row (read in the statement's own snapshot, so the rows the statement
# changes are counted as found too) and `changed` how many rows were written or taken away.
_COUNTS: LiteralString = """
SELECT (SELECT count(*) FROM u) AS sent,
       (SELECT count(*) FROM u JOIN public.match_lineups AS f
            ON f.match_id = u.match_id AND f.team_id = u.team_id
           AND f.lineup_key = u.lineup_key AND f.source = u.source) AS found,
       (SELECT count(*) FROM changed) AS changed
"""

# Every payload row says, per column, whether to set it (`set_*`) and the new value. A column that
# is not set keeps `l.<column>`. The WHERE clause lets a row through only when a SET column really
# differs. The key, the team, the match and the source are never in the SET list.
_UPDATE_LINEUPS: LiteralString = (
    """
WITH u AS (
    SELECT * FROM jsonb_to_recordset(%s::jsonb) AS u (
        match_id text, team_id text, lineup_key text, source text, updated_at timestamptz,
        set_player_name boolean, player_name text,
        set_role boolean, role text,
        set_shirt_number boolean, shirt_number smallint,
        set_position boolean, position text
    )
), changed AS (
    UPDATE public.match_lineups AS l
    SET player_name = CASE WHEN u.set_player_name THEN u.player_name ELSE l.player_name END,
        role = CASE WHEN u.set_role THEN u.role ELSE l.role END,
        shirt_number = CASE WHEN u.set_shirt_number THEN u.shirt_number ELSE l.shirt_number END,
        position = CASE WHEN u.set_position THEN u.position ELSE l.position END,
        updated_at = u.updated_at
    FROM u
    WHERE l.match_id = u.match_id AND l.team_id = u.team_id AND l.lineup_key = u.lineup_key
      AND l.source = u.source
      AND (
        (u.set_player_name AND l.player_name IS DISTINCT FROM u.player_name)
        OR (u.set_role AND l.role IS DISTINCT FROM u.role)
        OR (u.set_shirt_number AND l.shirt_number IS DISTINCT FROM u.shirt_number)
        OR (u.set_position AND l.position IS DISTINCT FROM u.position)
      )
    RETURNING l.id
)
"""
    + _COUNTS
)

# THE ONLY STATEMENT THAT TAKES A ROW AWAY. It is used by `_remove_entries` and nowhere else.
_REMOVE_LINEUPS: LiteralString = (
    """
WITH u AS (
    SELECT * FROM jsonb_to_recordset(%s::jsonb) AS u (
        match_id text, team_id text, lineup_key text, source text
    )
), changed AS (
    DELETE FROM public.match_lineups AS l
    USING u
    WHERE l.match_id = u.match_id AND l.team_id = u.team_id AND l.lineup_key = u.lineup_key
      AND l.source = u.source
    RETURNING l.id
)
"""
    + _COUNTS
)


class LineupColumn(StrEnum):
    """The columns a `LineupUpdate` can set. The value is the column name."""

    PLAYER_NAME = "player_name"
    ROLE = "role"
    SHIRT_NUMBER = "shirt_number"
    POSITION = "position"


type ColumnValue = LineupRole | str | int | None


def _need_aware(moment: datetime, what: str) -> None:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError(f"{what} must be timezone-aware")


def _need_target(match_id: str, team_id: str, lineup_key: str) -> None:
    if not match_id:
        raise ValueError("a lineup write needs a match id")
    if not team_id:
        raise ValueError("a lineup write needs a team id")
    if not lineup_key:
        raise ValueError("a lineup write needs a lineup key")


def _is_whole_number(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True, slots=True)
class StoredLineupRow:
    """One stored lineup entry, as the read returns it."""

    id: str
    match_id: str
    team_id: str
    lineup_key: str
    player_name: str
    source_player_id: str | None
    role: LineupRole
    shirt_number: int | None
    position: str | None
    source: Source


@dataclass(frozen=True, slots=True)
class LineupInsert:
    """A new lineup entry. `updated_at` is the time of the change.

    Checked on creation: the three parts of the target, a timezone-aware time and a whole shirt
    number. What the TABLE decides (a shirt number of 100, a duplicate shirt number, ...) is left
    to the table, which rejects it with a typed error.
    """

    match_id: str
    team_id: str
    lineup_key: str
    player_name: str
    role: LineupRole
    source: Source
    updated_at: datetime
    shirt_number: int | None = None
    position: str | None = None
    source_player_id: str | None = None

    def __post_init__(self) -> None:
        _need_target(self.match_id, self.team_id, self.lineup_key)
        _need_aware(self.updated_at, "updated_at")
        if self.shirt_number is not None and not _is_whole_number(self.shirt_number):
            raise ValueError("the shirt number of a lineup insert must be a whole number or empty")


@dataclass(frozen=True, slots=True)
class LineupColumnChange:
    """One column and the value it should get. `None` is a real value (a position cleared)."""

    column: LineupColumn
    value: ColumnValue

    def __post_init__(self) -> None:
        value = self.value
        if value is None:
            if self.column in (LineupColumn.PLAYER_NAME, LineupColumn.ROLE):
                raise ValueError(f"the value of {self.column.value} cannot be empty")
            return
        if self.column is LineupColumn.ROLE:
            ok = isinstance(value, LineupRole)
        elif self.column is LineupColumn.SHIRT_NUMBER:
            ok = _is_whole_number(value)
        else:
            ok = isinstance(value, str) and not isinstance(value, LineupRole)
        if not ok:
            raise ValueError(f"the value of {self.column.value} has the wrong type")


@dataclass(frozen=True, slots=True)
class LineupUpdate:
    """New values for some columns of one stored entry.

    The entry is found by match id, team id, key and source, and none of the four can change.
    `changes` lists only the columns to set; a column that is not listed is never touched.
    """

    match_id: str
    team_id: str
    lineup_key: str
    source: Source
    changes: tuple[LineupColumnChange, ...]
    updated_at: datetime

    def __post_init__(self) -> None:
        _need_target(self.match_id, self.team_id, self.lineup_key)
        _need_aware(self.updated_at, "updated_at")
        if not self.changes:
            raise ValueError("a lineup update needs at least one change")
        columns = [change.column for change in self.changes]
        if len(set(columns)) != len(columns):
            raise ValueError("a lineup update lists a column twice")


@dataclass(frozen=True, slots=True)
class LineupRemoval:
    """The CONFIRMED removal of one stored entry (decided by the rules, before kickoff only)."""

    match_id: str
    team_id: str
    lineup_key: str
    source: Source

    def __post_init__(self) -> None:
        _need_target(self.match_id, self.team_id, self.lineup_key)


type LineupWrite = LineupInsert | LineupUpdate | LineupRemoval


@dataclass(frozen=True, slots=True)
class LineupApplyCounts:
    """What one apply did. Every write is counted exactly once.

    `inserted`, `updated` and `removed` are rows really written or taken away. `unchanged` are
    writes that found their row (or, for an insert, found the entry already stored) and changed
    nothing. `not_found` are updates and removals whose target row does not exist.
    """

    inserted: int = 0
    updated: int = 0
    removed: int = 0
    unchanged: int = 0
    not_found: int = 0

    @property
    def written(self) -> int:
        """Rows really written or removed (each may become one Realtime message)."""
        return self.inserted + self.updated + self.removed

    @property
    def total(self) -> int:
        """Every write of the batch."""
        return self.written + self.unchanged + self.not_found

    def __add__(self, other: "LineupApplyCounts") -> "LineupApplyCounts":
        return LineupApplyCounts(
            inserted=self.inserted + other.inserted,
            updated=self.updated + other.updated,
            removed=self.removed + other.removed,
            unchanged=self.unchanged + other.unchanged,
            not_found=self.not_found + other.not_found,
        )


def _stored_lineup(row: dict[str, Any]) -> StoredLineupRow:
    return StoredLineupRow(
        id=str(row["id"]),
        match_id=row["match_id"],
        team_id=row["team_id"],
        lineup_key=row["lineup_key"],
        player_name=row["player_name"],
        source_player_id=row["source_player_id"],
        role=LineupRole(row["role"]),
        shirt_number=row["shirt_number"],
        position=row["position"],
        source=Source(row["source"]),
    )


async def get_stored_lineups(
    conn: Connection, source: Source, match_ids: Sequence[str]
) -> dict[str, tuple[StoredLineupRow, ...]]:
    """The stored lineup entries of each internal match id, for ONE source (a read only).

    ONE query for the whole list (none for an empty list). Keyed by the internal match id; a
    match without entries of that source is absent. Each match comes in the order of the app's
    read: team, starters first, shirt number (none last), id.
    """
    if not match_ids:
        return {}
    ids = list(dict.fromkeys(match_ids))
    with translating_errors():
        rows = await _fetch_rows(conn, _GET_STORED_LINEUPS, (source.value, ids))
    grouped: dict[str, list[StoredLineupRow]] = {}
    for row in rows:
        entry = _stored_lineup(row)
        grouped.setdefault(entry.match_id, []).append(entry)
    return {match_id: tuple(entries) for match_id, entries in grouped.items()}


def _insert_row(write: LineupInsert) -> dict[str, Any]:
    return {
        "match_id": write.match_id,
        "team_id": write.team_id,
        "lineup_key": write.lineup_key,
        "player_name": write.player_name,
        "source_player_id": write.source_player_id,
        "role": write.role.value,
        "shirt_number": write.shirt_number,
        "position": write.position,
        "source": write.source.value,
        "updated_at": _iso(write.updated_at),
    }


def _column_value(value: ColumnValue) -> str | int | None:
    if isinstance(value, LineupRole):
        return value.value
    return value


def _update_row(write: LineupUpdate) -> dict[str, Any]:
    row: dict[str, Any] = {
        "match_id": write.match_id,
        "team_id": write.team_id,
        "lineup_key": write.lineup_key,
        "source": write.source.value,
        "updated_at": _iso(write.updated_at),
    }
    for column in LineupColumn:
        row[f"set_{column.value}"] = False
        row[column.value] = None
    for change in write.changes:
        row[f"set_{change.column.value}"] = True
        row[change.column.value] = _column_value(change.value)
    return row


def _removal_row(write: LineupRemoval) -> dict[str, Any]:
    return {
        "match_id": write.match_id,
        "team_id": write.team_id,
        "lineup_key": write.lineup_key,
        "source": write.source.value,
    }


def _check_batch(writes: Sequence[LineupWrite]) -> None:
    seen: set[tuple[str, str, str, str]] = set()
    for write in writes:
        if isinstance(write, LineupInsert | LineupUpdate | LineupRemoval):
            target = (write.match_id, write.team_id, write.lineup_key, write.source.value)
        else:
            assert_never(write)
        if target in seen:
            raise ValueError("a lineup entry appears twice in one write batch")
        seen.add(target)


async def _apply_changed(
    conn: Connection, query: LiteralString, payload: list[dict[str, Any]]
) -> tuple[int, int, int]:
    """Run one counted statement. Returns (sent, found, changed)."""
    rows = await _fetch_rows(conn, query, (Jsonb(payload),))
    row = rows[0]
    return int(row["sent"]), int(row["found"]), int(row["changed"])


async def _remove_entries(conn: Connection, payload: list[dict[str, Any]]) -> LineupApplyCounts:
    """The confirmed removal of stored entries: the ONLY place that takes rows away."""
    sent, found, changed = await _apply_changed(conn, _REMOVE_LINEUPS, payload)
    return LineupApplyCounts(removed=changed, unchanged=found - changed, not_found=sent - found)


async def apply_lineup_writes(conn: Connection, writes: Sequence[LineupWrite]) -> LineupApplyCounts:
    """Apply already-decided writes in ONE transaction, with at most three statements.

    See the module text. An empty batch makes no query. Returns what was really written and what
    was not (`LineupApplyCounts`). A failing statement rolls the whole batch back and raises a
    typed `DatabaseError` (a `DatabaseConstraintError` for data the table refuses).
    """
    if not writes:
        return LineupApplyCounts()
    _check_batch(writes)
    inserts: list[dict[str, Any]] = []
    updates: list[dict[str, Any]] = []
    removals: list[dict[str, Any]] = []
    for write in writes:
        if isinstance(write, LineupInsert):
            inserts.append(_insert_row(write))
        elif isinstance(write, LineupUpdate):
            updates.append(_update_row(write))
        elif isinstance(write, LineupRemoval):
            removals.append(_removal_row(write))
        else:
            assert_never(write)
    counts = LineupApplyCounts()
    with translating_errors():
        async with conn.transaction():
            if removals:
                counts += await _remove_entries(conn, removals)
            if updates:
                sent, found, changed = await _apply_changed(conn, _UPDATE_LINEUPS, updates)
                counts += LineupApplyCounts(
                    updated=changed, unchanged=found - changed, not_found=sent - found
                )
            if inserts:
                rows = await _fetch_rows(conn, _INSERT_LINEUPS, (Jsonb(inserts),))
                counts += LineupApplyCounts(inserted=len(rows), unchanged=len(inserts) - len(rows))
    return counts
