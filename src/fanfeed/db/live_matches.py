"""Live fields of stored matches (A12 step 1): ONE batch read and ONE batch update.

The live pipeline owns the status, the minute, the added time and the two scores of a match once
it has left `not_started` (the fixtures refresh leaves them alone, see `save_fixtures.py`). These
two functions are its whole contact with the `matches` table. Same style as the other batch
functions of `repositories.py`: bound parameters, one fixed SQL text, no query for an empty list,
typed errors without driver text.

READ (`get_live_states`): ONE query for any number of match ids. The result is keyed by the
INTERNAL match id; an id that does not exist is absent. It carries what the A11 rules need as a
`StoredLiveState` (status, minute, added time, both scores, kickoff, source of the last update).

UPDATE (`update_live_fields`): ONE statement and one transaction step for any number of rows.
- It writes ONLY the columns the update lists (`FieldChange`); every other column keeps its value.
  A listed field whose value is `None` is a real value (added time cleared); a field that is not
  listed is "no information" and is never touched.
- A row is written ONLY if at least one listed field really differs from the stored value. The
  comparison (`IS DISTINCT FROM`) runs inside the statement, so a repeated update, or a race with
  another writer, writes nothing and gives the row no new version (no Realtime message).
- `source` and `updated_at` move only together with a real change: `updated_at` means "last
  content change" (A04).
- It never touches kickoff, teams or league, never inserts and never deletes.
It returns how many rows were really written; the caller derives "unchanged" from the list size.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, LiteralString

from psycopg.types.json import Jsonb

from fanfeed.db.errors import translating_errors
from fanfeed.db.repositories import Connection, _fetch_rows, _iso
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.validate.live_update_types import FieldChange, LiveField, StoredLiveState

_GET_LIVE_STATES: LiteralString = """
SELECT id, kickoff, status, minute, added_time, home_score, away_score, source
FROM public.matches
WHERE id = ANY(%s)
"""

# The same read, plus EVERY stored live or half-time match (A12 step 2). The live handler needs the
# stored live matches that are NOT in the feed (absence tracking and the midnight rule). Still ONE
# query; the fixed statuses are literals of this text, the ids are a bound parameter.
_GET_LIVE_STATES_AND_ALL_LIVE: LiteralString = """
SELECT id, kickoff, status, minute, added_time, home_score, away_score, source
FROM public.matches
WHERE id = ANY(%s) OR status IN ('live', 'half_time')
"""

# Every payload row says, per column, whether to set it (`set_*`) and the new value. A column that
# is not set keeps `m.<column>`. The WHERE clause lets a row through only when a SET column differs.
_UPDATE_LIVE_FIELDS: LiteralString = """
UPDATE public.matches AS m
SET status = CASE WHEN u.set_status THEN u.status ELSE m.status END,
    minute = CASE WHEN u.set_minute THEN u.minute ELSE m.minute END,
    added_time = CASE WHEN u.set_added_time THEN u.added_time ELSE m.added_time END,
    home_score = CASE WHEN u.set_home_score THEN u.home_score ELSE m.home_score END,
    away_score = CASE WHEN u.set_away_score THEN u.away_score ELSE m.away_score END,
    source = u.source,
    updated_at = u.updated_at
FROM jsonb_to_recordset(%s::jsonb) AS u (
    id text,
    set_status boolean, status text,
    set_minute boolean, minute integer,
    set_added_time boolean, added_time integer,
    set_home_score boolean, home_score integer,
    set_away_score boolean, away_score integer,
    source text, updated_at timestamptz
)
WHERE m.id = u.id
  AND (
    (u.set_status AND m.status IS DISTINCT FROM u.status)
    OR (u.set_minute AND m.minute IS DISTINCT FROM u.minute)
    OR (u.set_added_time AND m.added_time IS DISTINCT FROM u.added_time)
    OR (u.set_home_score AND m.home_score IS DISTINCT FROM u.home_score)
    OR (u.set_away_score AND m.away_score IS DISTINCT FROM u.away_score)
  )
RETURNING m.id
"""


@dataclass(frozen=True, slots=True)
class LiveRowUpdate:
    """The live fields to write for one match. `changes` lists only the fields that differ.

    `source` is the source of the record (written with a real change); `updated_at` is the time
    of the change. Checked on creation: a non-empty list, every field once, a value of the right
    type for its field.
    """

    match_id: str
    changes: tuple[FieldChange, ...]
    source: Source
    updated_at: datetime

    def __post_init__(self) -> None:
        if not self.match_id:
            raise ValueError("a live update needs a match id")
        if not self.changes:
            raise ValueError("a live update needs at least one change")
        fields = [change.field for change in self.changes]
        if len(set(fields)) != len(fields):
            raise ValueError("a live update lists a field twice")
        for change in self.changes:
            _check_value(change)
        if self.updated_at.tzinfo is None or self.updated_at.utcoffset() is None:
            raise ValueError("updated_at must be timezone-aware")


def _check_value(change: FieldChange) -> None:
    value = change.value
    if change.field is LiveField.STATUS:
        if not isinstance(value, MatchStatus):
            raise ValueError("the status of a live update must be a MatchStatus")
    elif value is not None and (isinstance(value, bool) or not isinstance(value, int)):
        raise ValueError(f"the {change.field.value} of a live update must be an integer or empty")


def _live_state(row: dict[str, Any]) -> StoredLiveState:
    return StoredLiveState(
        match_id=str(row["id"]),
        status=MatchStatus(row["status"]),
        kickoff_utc=row["kickoff"],
        source=Source(row["source"]),
        minute=row["minute"],
        added_time=row["added_time"],
        home_score=row["home_score"],
        away_score=row["away_score"],
    )


async def get_live_states(
    conn: Connection, match_ids: Sequence[str], *, include_live: bool = False
) -> dict[str, StoredLiveState]:
    """The stored live fields of each internal match id that exists (a read only).

    ONE query for the whole list (none for an empty list). Keyed by the internal match id.
    With `include_live` the same single query also returns every stored `live` and `half_time`
    match, whether it is in the list or not, and it runs even for an empty list.
    """
    if not match_ids and not include_live:
        return {}
    sql = _GET_LIVE_STATES_AND_ALL_LIVE if include_live else _GET_LIVE_STATES
    with translating_errors():
        rows = await _fetch_rows(conn, sql, (list(match_ids),))
    return {state.match_id: state for state in (_live_state(row) for row in rows)}


def _payload_row(update: LiveRowUpdate) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": update.match_id,
        "source": update.source.value,
        "updated_at": _iso(update.updated_at),
    }
    for field in LiveField:
        row[f"set_{field.value}"] = False
        row[field.value] = None
    for change in update.changes:
        row[f"set_{change.field.value}"] = True
        value = change.value
        row[change.field.value] = value.value if isinstance(value, MatchStatus) else value
    return row


async def update_live_fields(conn: Connection, updates: Sequence[LiveRowUpdate]) -> int:
    """Write live fields in ONE statement. Returns how many rows were really written.

    See the module text. A row whose listed fields already hold the new values is not written,
    so the count can be lower than the list. An id that does not exist is not written either. A
    match id twice in one list is a `ValueError` (the statement would be ambiguous). An empty
    list makes no query. A value the table refuses (for example an added time without a minute)
    raises `DatabaseConstraintError`; the caller's transaction rolls back.
    """
    if not updates:
        return 0
    ids = [update.match_id for update in updates]
    if len(set(ids)) != len(ids):
        raise ValueError("a match id appears twice in one live update batch")
    payload = [_payload_row(update) for update in updates]
    with translating_errors():
        rows = await _fetch_rows(conn, _UPDATE_LIVE_FIELDS, (Jsonb(payload),))
    return len(rows)
