"""The events repository (A14c step 2): ONE batch read and ONE batch apply on `match_events`.

This module is the whole contact of the pipeline with the `match_events` table. It knows nothing
about the A14 rules: it reads rows and applies writes that somebody else already decided. The
save step (A14c step 3) turns A14 decisions into the small typed classes below. Nothing from
`fanfeed.validate` is imported here, so no import cycle can appear.

READ (`get_stored_events`): ONE query for any number of match ids and ONE source. The answer is
keyed by the INTERNAL match id; a match without stored events is absent. Every status is read
(`valid` and `voided`), because a decision about a voided event needs to see it. No query at all
for an empty set of match ids.

APPLY (`apply_event_writes`): all the writes of one batch in ONE transaction, with at most FOUR
statements, one per kind of write, whatever the number of events or matches. They run in this
fixed order: inserts, voids, reinstates, updates (a kind that is not in the batch is skipped):
- `EventInsert`: all the fields of a new event, status `valid`. `ON CONFLICT (match_id,
  dedupe_key) DO NOTHING`: an event that is already stored (a repeated or a concurrent insert,
  or the same key with another source incident id) creates nothing and raises nothing.
- `EventUpdate`: only the columns it lists (`None` is a real value: an assist cleared). The row
  is found by match id, dedupe key and source.
- `EventVoid`: status `voided`, `voided_at` set. The row stays.
- `EventReinstate`: status `valid`, `voided_at` cleared.
Every update, void and reinstate compares inside its own statement (`IS DISTINCT FROM`) and
writes a row ONLY when it really differs, so a repeated batch writes nothing and gives no row a
new version (no Realtime message). They never touch the key, the source or the match.

THE CLOCK. `updated_at` means "last content change" (A04). Like every A04 write, the time comes
from the CALLER as a timezone-aware value: `updated_at` of an insert or update, `at` of a void or
reinstate (`voided_at` and `updated_at` of that row both become `at`). The repository never reads
the database clock for them. A row that is not really changed keeps its `updated_at` and its
`voided_at`. Only `created_at` is the database's own `now()` (its default, migration 4).

NOT FOUND. A write whose target row does not exist (a race, or a wrong key) changes nothing and
is counted in `not_found`. It is reported, never invented, and it is not an error.

NO REMOVAL. Events are never removed from the table: this module has no statement and no function
for that, and a test scans its source.

ATOMICITY. The batch runs inside `conn.transaction()`. A failing statement rolls the WHOLE batch
back and leaves as a typed `DatabaseError` without driver text (so no row value and no secret).
Called inside a transaction that is already open, it is a savepoint, and the caller's transaction
is not left aborted.

A batch must not name the same event (match id and dedupe key) twice: that is a `ValueError`
before any query (two writes on one row would have no clear order).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, LiteralString, assert_never

from psycopg.types.json import Jsonb

from fanfeed.db.errors import translating_errors
from fanfeed.db.repositories import Connection, _fetch_rows, _iso
from fanfeed.domain.enums import CardColour, EventStatus, EventType, Source

# The most statements one apply runs: one per kind of write. The constant is checked by tests.
MAX_APPLY_STATEMENTS = 4
# The queries of one read.
READ_QUERIES = 1

_GET_STORED_EVENTS: LiteralString = """
SELECT id, match_id, dedupe_key, type, status, voided_at, minute, added_time, team_id,
       player_name, assist_player_name, colour, player_on_name, player_off_name,
       source_event_id, raw_kind, source
FROM public.match_events
WHERE source = %s AND match_id = ANY(%s)
ORDER BY match_id, minute, added_time NULLS FIRST, id
"""

_INSERT_EVENTS: LiteralString = """
INSERT INTO public.match_events AS e (
    match_id, type, minute, added_time, team_id, player_name, assist_player_name, colour,
    player_on_name, player_off_name, status, voided_at, source, dedupe_key, source_event_id,
    raw_kind, updated_at
)
SELECT x.match_id, x.type, x.minute, x.added_time, x.team_id, x.player_name,
       x.assist_player_name, x.colour, x.player_on_name, x.player_off_name, 'valid', NULL,
       x.source, x.dedupe_key, x.source_event_id, x.raw_kind, x.updated_at
FROM jsonb_to_recordset(%s::jsonb) AS x (
    match_id text, type text, minute integer, added_time integer, team_id text,
    player_name text, assist_player_name text, colour text, player_on_name text,
    player_off_name text, dedupe_key text, source text, source_event_id text, raw_kind text,
    updated_at timestamptz
)
ON CONFLICT (match_id, dedupe_key) DO NOTHING
RETURNING e.id
"""

# The three statements below end in the same three counts. `sent` is the number of writes,
# `found` how many of them have a target row (read in the statement's own snapshot, so the
# rows the statement changes are counted as found too) and `changed` how many rows were written.
_COUNTS: LiteralString = """
SELECT (SELECT count(*) FROM u) AS sent,
       (SELECT count(*) FROM u JOIN public.match_events AS f
            ON f.match_id = u.match_id AND f.dedupe_key = u.dedupe_key
           AND f.source = u.source) AS found,
       (SELECT count(*) FROM changed) AS changed
"""

# Every payload row says, per column, whether to set it (`set_*`) and the new value. A column
# that is not set keeps `e.<column>`. The WHERE clause lets a row through only when a SET column
# really differs. The key, the source and the match are never in the SET list.
_UPDATE_EVENTS: LiteralString = (
    """
WITH u AS (
    SELECT * FROM jsonb_to_recordset(%s::jsonb) AS u (
        match_id text, dedupe_key text, source text, updated_at timestamptz,
        set_type boolean, type text,
        set_minute boolean, minute integer,
        set_added_time boolean, added_time integer,
        set_team_id boolean, team_id text,
        set_player_name boolean, player_name text,
        set_assist_player_name boolean, assist_player_name text,
        set_colour boolean, colour text,
        set_player_on_name boolean, player_on_name text,
        set_player_off_name boolean, player_off_name text
    )
), changed AS (
    UPDATE public.match_events AS e
    SET type = CASE WHEN u.set_type THEN u.type ELSE e.type END,
        minute = CASE WHEN u.set_minute THEN u.minute ELSE e.minute END,
        added_time = CASE WHEN u.set_added_time THEN u.added_time ELSE e.added_time END,
        team_id = CASE WHEN u.set_team_id THEN u.team_id ELSE e.team_id END,
        player_name = CASE WHEN u.set_player_name THEN u.player_name ELSE e.player_name END,
        assist_player_name = CASE
            WHEN u.set_assist_player_name THEN u.assist_player_name ELSE e.assist_player_name
        END,
        colour = CASE WHEN u.set_colour THEN u.colour ELSE e.colour END,
        player_on_name = CASE
            WHEN u.set_player_on_name THEN u.player_on_name ELSE e.player_on_name
        END,
        player_off_name = CASE
            WHEN u.set_player_off_name THEN u.player_off_name ELSE e.player_off_name
        END,
        updated_at = u.updated_at
    FROM u
    WHERE e.match_id = u.match_id AND e.dedupe_key = u.dedupe_key AND e.source = u.source
      AND (
        (u.set_type AND e.type IS DISTINCT FROM u.type)
        OR (u.set_minute AND e.minute IS DISTINCT FROM u.minute)
        OR (u.set_added_time AND e.added_time IS DISTINCT FROM u.added_time)
        OR (u.set_team_id AND e.team_id IS DISTINCT FROM u.team_id)
        OR (u.set_player_name AND e.player_name IS DISTINCT FROM u.player_name)
        OR (u.set_assist_player_name
            AND e.assist_player_name IS DISTINCT FROM u.assist_player_name)
        OR (u.set_colour AND e.colour IS DISTINCT FROM u.colour)
        OR (u.set_player_on_name AND e.player_on_name IS DISTINCT FROM u.player_on_name)
        OR (u.set_player_off_name AND e.player_off_name IS DISTINCT FROM u.player_off_name)
      )
    RETURNING e.id
)
"""
    + _COUNTS
)

_VOID_EVENTS: LiteralString = (
    """
WITH u AS (
    SELECT * FROM jsonb_to_recordset(%s::jsonb) AS u (
        match_id text, dedupe_key text, source text, at timestamptz
    )
), changed AS (
    UPDATE public.match_events AS e
    SET status = 'voided', voided_at = u.at, updated_at = u.at
    FROM u
    WHERE e.match_id = u.match_id AND e.dedupe_key = u.dedupe_key AND e.source = u.source
      AND e.status IS DISTINCT FROM 'voided'
    RETURNING e.id
)
"""
    + _COUNTS
)

_REINSTATE_EVENTS: LiteralString = (
    """
WITH u AS (
    SELECT * FROM jsonb_to_recordset(%s::jsonb) AS u (
        match_id text, dedupe_key text, source text, at timestamptz
    )
), changed AS (
    UPDATE public.match_events AS e
    SET status = 'valid', voided_at = NULL, updated_at = u.at
    FROM u
    WHERE e.match_id = u.match_id AND e.dedupe_key = u.dedupe_key AND e.source = u.source
      AND e.status IS DISTINCT FROM 'valid'
    RETURNING e.id
)
"""
    + _COUNTS
)


class EventColumn(StrEnum):
    """The columns an `EventUpdate` can set. The value is the column name."""

    TYPE = "type"
    MINUTE = "minute"
    ADDED_TIME = "added_time"
    TEAM_ID = "team_id"
    PLAYER_NAME = "player_name"
    ASSIST_PLAYER_NAME = "assist_player_name"
    COLOUR = "colour"
    PLAYER_ON_NAME = "player_on_name"
    PLAYER_OFF_NAME = "player_off_name"


type ColumnValue = EventType | CardColour | str | int | None

_INTEGER_COLUMNS = frozenset({EventColumn.MINUTE, EventColumn.ADDED_TIME})
_TEXT_COLUMNS = frozenset(
    {
        EventColumn.TEAM_ID,
        EventColumn.PLAYER_NAME,
        EventColumn.ASSIST_PLAYER_NAME,
        EventColumn.PLAYER_ON_NAME,
        EventColumn.PLAYER_OFF_NAME,
    }
)


def _need_aware(moment: datetime, what: str) -> None:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError(f"{what} must be timezone-aware")


def _need_target(match_id: str, dedupe_key: str) -> None:
    if not match_id:
        raise ValueError("an event write needs a match id")
    if not dedupe_key:
        raise ValueError("an event write needs a dedupe key")


def _is_whole_number(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True, slots=True)
class StoredEventRow:
    """One stored event, as the read returns it. Fields of another kind are `None`."""

    id: str
    match_id: str
    dedupe_key: str
    type: EventType
    status: EventStatus
    voided_at: datetime | None
    minute: int
    added_time: int | None
    team_id: str
    player_name: str | None
    assist_player_name: str | None
    colour: CardColour | None
    player_on_name: str | None
    player_off_name: str | None
    source_event_id: str | None
    raw_kind: str | None
    source: Source


@dataclass(frozen=True, slots=True)
class EventInsert:
    """A new event, stored with status `valid`. `updated_at` is the time of the change.

    Checked on creation: a match id and a key, a timezone-aware time, whole numbers for the
    minute and the added time. What the TABLE decides (a negative minute, a goal without a
    player, ...) is left to the table, which rejects it with a typed error.
    """

    match_id: str
    dedupe_key: str
    type: EventType
    minute: int
    team_id: str
    source: Source
    updated_at: datetime
    added_time: int | None = None
    player_name: str | None = None
    assist_player_name: str | None = None
    colour: CardColour | None = None
    player_on_name: str | None = None
    player_off_name: str | None = None
    source_event_id: str | None = None
    raw_kind: str | None = None

    def __post_init__(self) -> None:
        _need_target(self.match_id, self.dedupe_key)
        _need_aware(self.updated_at, "updated_at")
        if not _is_whole_number(self.minute):
            raise ValueError("the minute of an event insert must be a whole number")
        if self.added_time is not None and not _is_whole_number(self.added_time):
            raise ValueError("the added time of an event insert must be a whole number or empty")


@dataclass(frozen=True, slots=True)
class EventColumnChange:
    """One column and the value it should get. `None` is a real value (an assist cleared)."""

    column: EventColumn
    value: ColumnValue

    def __post_init__(self) -> None:
        value = self.value
        if value is None:
            return
        if self.column is EventColumn.TYPE:
            ok = isinstance(value, EventType)
        elif self.column is EventColumn.COLOUR:
            ok = isinstance(value, CardColour)
        elif self.column in _INTEGER_COLUMNS:
            ok = _is_whole_number(value)
        else:
            ok = isinstance(value, str) and not isinstance(value, EventType | CardColour)
        if not ok:
            raise ValueError(f"the value of {self.column.value} has the wrong type")


@dataclass(frozen=True, slots=True)
class EventUpdate:
    """New values for some columns of one stored event.

    The event is found by match id, dedupe key and source, and none of the three can change.
    `changes` lists only the columns to set; a column that is not listed is never touched.
    """

    match_id: str
    dedupe_key: str
    source: Source
    changes: tuple[EventColumnChange, ...]
    updated_at: datetime

    def __post_init__(self) -> None:
        _need_target(self.match_id, self.dedupe_key)
        _need_aware(self.updated_at, "updated_at")
        if not self.changes:
            raise ValueError("an event update needs at least one change")
        columns = [change.column for change in self.changes]
        if len(set(columns)) != len(columns):
            raise ValueError("an event update lists a column twice")


@dataclass(frozen=True, slots=True)
class EventVoid:
    """Mark one stored event `voided` at time `at`. It is never removed."""

    match_id: str
    dedupe_key: str
    source: Source
    at: datetime

    def __post_init__(self) -> None:
        _need_target(self.match_id, self.dedupe_key)
        _need_aware(self.at, "at")


@dataclass(frozen=True, slots=True)
class EventReinstate:
    """Mark one voided event `valid` again at time `at` (`voided_at` is cleared)."""

    match_id: str
    dedupe_key: str
    source: Source
    at: datetime

    def __post_init__(self) -> None:
        _need_target(self.match_id, self.dedupe_key)
        _need_aware(self.at, "at")


type EventWrite = EventInsert | EventUpdate | EventVoid | EventReinstate


@dataclass(frozen=True, slots=True)
class EventApplyCounts:
    """What one apply did. Every write is counted exactly once.

    `inserted`, `updated`, `voided` and `reinstated` are rows really written. `unchanged` are
    writes that found their row (or, for an insert, found the event already stored) and changed
    nothing. `not_found` are updates, voids and reinstates whose target row does not exist.
    """

    inserted: int = 0
    updated: int = 0
    voided: int = 0
    reinstated: int = 0
    unchanged: int = 0
    not_found: int = 0

    @property
    def written(self) -> int:
        """Rows really written (each may become one Realtime message)."""
        return self.inserted + self.updated + self.voided + self.reinstated

    @property
    def total(self) -> int:
        """Every write of the batch."""
        return self.written + self.unchanged + self.not_found

    def __add__(self, other: "EventApplyCounts") -> "EventApplyCounts":
        return EventApplyCounts(
            inserted=self.inserted + other.inserted,
            updated=self.updated + other.updated,
            voided=self.voided + other.voided,
            reinstated=self.reinstated + other.reinstated,
            unchanged=self.unchanged + other.unchanged,
            not_found=self.not_found + other.not_found,
        )


def _stored_event(row: dict[str, Any]) -> StoredEventRow:
    colour = row["colour"]
    voided_at: datetime | None = row["voided_at"]
    return StoredEventRow(
        id=str(row["id"]),
        match_id=row["match_id"],
        dedupe_key=row["dedupe_key"],
        type=EventType(row["type"]),
        status=EventStatus(row["status"]),
        voided_at=None if voided_at is None else voided_at.astimezone(UTC),
        minute=row["minute"],
        added_time=row["added_time"],
        team_id=row["team_id"],
        player_name=row["player_name"],
        assist_player_name=row["assist_player_name"],
        colour=None if colour is None else CardColour(colour),
        player_on_name=row["player_on_name"],
        player_off_name=row["player_off_name"],
        source_event_id=row["source_event_id"],
        raw_kind=row["raw_kind"],
        source=Source(row["source"]),
    )


async def get_stored_events(
    conn: Connection, source: Source, match_ids: Sequence[str]
) -> dict[str, tuple[StoredEventRow, ...]]:
    """The stored events of each internal match id, for ONE source (a read only).

    ONE query for the whole list (none for an empty list). Keyed by the internal match id; a
    match without events of that source is absent. Rows of both statuses come back, each match
    in the order of the app's read: minute, added time (none first), id.
    """
    if not match_ids:
        return {}
    ids = list(dict.fromkeys(match_ids))
    with translating_errors():
        rows = await _fetch_rows(conn, _GET_STORED_EVENTS, (source.value, ids))
    grouped: dict[str, list[StoredEventRow]] = {}
    for row in rows:
        event = _stored_event(row)
        grouped.setdefault(event.match_id, []).append(event)
    return {match_id: tuple(events) for match_id, events in grouped.items()}


def _insert_row(write: EventInsert) -> dict[str, Any]:
    return {
        "match_id": write.match_id,
        "dedupe_key": write.dedupe_key,
        "type": write.type.value,
        "minute": write.minute,
        "added_time": write.added_time,
        "team_id": write.team_id,
        "player_name": write.player_name,
        "assist_player_name": write.assist_player_name,
        "colour": None if write.colour is None else write.colour.value,
        "player_on_name": write.player_on_name,
        "player_off_name": write.player_off_name,
        "source": write.source.value,
        "source_event_id": write.source_event_id,
        "raw_kind": write.raw_kind,
        "updated_at": _iso(write.updated_at),
    }


def _column_value(value: ColumnValue) -> str | int | None:
    if isinstance(value, EventType | CardColour):
        return value.value
    return value


def _update_row(write: EventUpdate) -> dict[str, Any]:
    row: dict[str, Any] = {
        "match_id": write.match_id,
        "dedupe_key": write.dedupe_key,
        "source": write.source.value,
        "updated_at": _iso(write.updated_at),
    }
    for column in EventColumn:
        row[f"set_{column.value}"] = False
        row[column.value] = None
    for change in write.changes:
        row[f"set_{change.column.value}"] = True
        row[change.column.value] = _column_value(change.value)
    return row


def _moment_row(write: EventVoid | EventReinstate) -> dict[str, Any]:
    return {
        "match_id": write.match_id,
        "dedupe_key": write.dedupe_key,
        "source": write.source.value,
        "at": _iso(write.at),
    }


def _check_batch(writes: Sequence[EventWrite]) -> None:
    seen: set[tuple[str, str]] = set()
    for write in writes:
        target = (write.match_id, write.dedupe_key)
        if target in seen:
            raise ValueError("an event appears twice in one write batch")
        seen.add(target)


async def _apply_changed(
    conn: Connection, query: LiteralString, payload: list[dict[str, Any]]
) -> tuple[int, int, int]:
    """Run one counted statement. Returns (sent, found, changed)."""
    rows = await _fetch_rows(conn, query, (Jsonb(payload),))
    row = rows[0]
    return int(row["sent"]), int(row["found"]), int(row["changed"])


async def apply_event_writes(conn: Connection, writes: Sequence[EventWrite]) -> EventApplyCounts:
    """Apply already-decided writes in ONE transaction, with at most four statements.

    See the module text. An empty batch makes no query. Returns what was really written and
    what was not (`EventApplyCounts`). A failing statement rolls the whole batch back and raises
    a typed `DatabaseError` (a `DatabaseConstraintError` for data the table refuses).
    """
    if not writes:
        return EventApplyCounts()
    _check_batch(writes)
    inserts: list[dict[str, Any]] = []
    updates: list[dict[str, Any]] = []
    voids: list[dict[str, Any]] = []
    reinstates: list[dict[str, Any]] = []
    for write in writes:
        if isinstance(write, EventInsert):
            inserts.append(_insert_row(write))
        elif isinstance(write, EventUpdate):
            updates.append(_update_row(write))
        elif isinstance(write, EventVoid):
            voids.append(_moment_row(write))
        elif isinstance(write, EventReinstate):
            reinstates.append(_moment_row(write))
        else:
            assert_never(write)
    counts = EventApplyCounts()
    with translating_errors():
        async with conn.transaction():
            if inserts:
                rows = await _fetch_rows(conn, _INSERT_EVENTS, (Jsonb(inserts),))
                counts += EventApplyCounts(inserted=len(rows), unchanged=len(inserts) - len(rows))
            if voids:
                sent, found, changed = await _apply_changed(conn, _VOID_EVENTS, voids)
                counts += EventApplyCounts(
                    voided=changed, unchanged=found - changed, not_found=sent - found
                )
            if reinstates:
                sent, found, changed = await _apply_changed(conn, _REINSTATE_EVENTS, reinstates)
                counts += EventApplyCounts(
                    reinstated=changed, unchanged=found - changed, not_found=sent - found
                )
            if updates:
                sent, found, changed = await _apply_changed(conn, _UPDATE_EVENTS, updates)
                counts += EventApplyCounts(
                    updated=changed, unchanged=found - changed, not_found=sent - found
                )
    return counts
