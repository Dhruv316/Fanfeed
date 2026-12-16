"""Typed repository functions: plain SQL, domain models in and out.

Every function takes an open psycopg connection, so the caller decides the transaction (use
`Database.connection()`). Errors leave as typed `DatabaseError`s.

WRITE RULE (why an unchanged row is never written again): every write to a table that the app
watches can become a Supabase Realtime message, and the free plan has a monthly quota. So an
upsert only changes a row when its CONTENT differs. Content means the fields the app shows:
for a league or team the name; for a match the league, kickoff, the two teams, status, minute,
added time and both scores. NOT content: `source` and `updated_at`. They record who we asked and
when, not what the match looks like. They are written together with a real change and are left
alone otherwise. Consequence: `updated_at` means "when this content last changed", not "when we
last looked" (the last look belongs to `scrape_runs` and `source_health`, built later).
The comparison runs inside the SQL statement (`ON CONFLICT ... DO UPDATE ... WHERE ... IS
DISTINCT FROM`), so there is no read-then-write gap and an unchanged row gets no new version.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, LiteralString

from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg.types.json import Jsonb

from fanfeed.db.errors import translating_errors
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import DatabaseConstraintError, DatabaseQueryError
from fanfeed.domain.models import League, Match, Team
from fanfeed.matching.alias_matcher import AliasRow

Connection = AsyncConnection[Any]


def _literal(text: str) -> LiteralString:
    """psycopg wants literal SQL text. Ours is built only from the constants in this file."""
    return text


class WriteOutcome(StrEnum):
    """What an upsert did. `UNCHANGED` means no row was written."""

    INSERTED = "inserted"
    UPDATED = "updated"
    UNCHANGED = "unchanged"


class MappingKind(StrEnum):
    """What a source mapping points at (A08a part 2). Only `MATCH` is used so far.

    `TEAM` is reserved for A18 (cross-source linking). The values are the two texts that the
    CHECK constraint `source_mappings_kind_valid` allows.
    """

    MATCH = "match"
    TEAM = "team"


ALIAS_KEY_CONSTRAINT = "team_aliases_pkey"
MAPPING_KEY_CONSTRAINT = "source_mappings_pkey"


class AliasConflictError(DatabaseConstraintError):
    """The alias already points to a different team. Aliases are never moved silently.

    It names the source and both team ids (the one the alias already has and the one that was
    asked for), and never the alias text. Added in A08 part 4.1: before, it carried no ids.
    """

    def __init__(self, source: Source, existing_team_id: str, requested_team_id: str) -> None:
        message = (
            f"the alias is already used by another team for source {source.value}: "
            f"it points to team {existing_team_id!r}, not to team {requested_team_id!r}"
        )
        super().__init__(message, constraint=ALIAS_KEY_CONSTRAINT)
        # Passing every value keeps the error picklable and copyable.
        self.args = (source, existing_team_id, requested_team_id)
        self.source = source
        self.existing_team_id = existing_team_id
        self.requested_team_id = requested_team_id


class UnknownTeamError(DatabaseConstraintError):
    """An alias was asked for a team id that is not in `teams` (A08 part 4.1).

    A `DatabaseConstraintError`, because the database would reject the row too (foreign key), so
    code that handles constraint errors still works. It is raised BEFORE the insert, so the
    transaction is not left aborted by a failed statement.
    """

    def __init__(self, team_id: str) -> None:
        super().__init__(f"the team {team_id!r} does not exist, so no alias can point to it")
        # Passing every value keeps the error picklable and copyable.
        self.args = (team_id,)
        self.team_id = team_id


class UnknownMatchError(DatabaseConstraintError):
    """A mapping was asked for a match id that is not in `matches` (A08a part 2).

    Added because no existing error fits: `UnknownTeamError` names a team. It is a
    `DatabaseConstraintError`, because the database would reject the row too (foreign key), and
    it is raised BEFORE the insert, so the transaction is not left aborted by a failed statement.
    """

    def __init__(self, match_id: str) -> None:
        super().__init__(f"the match {match_id!r} does not exist, so no mapping can point to it")
        # Passing every value keeps the error picklable and copyable.
        self.args = (match_id,)
        self.match_id = match_id


class MappingConflictError(DatabaseConstraintError):
    """The source id is already linked to a different internal id. A mapping is never moved.

    It names the source, the kind and both internal ids (the one the source id already has and
    the one that was asked for), and never the source's own id text (as for aliases).
    """

    def __init__(
        self, source: Source, kind: MappingKind, existing_id: str, requested_id: str
    ) -> None:
        message = (
            f"the source id is already linked to another {kind.value} for source {source.value}: "
            f"it points to {kind.value} {existing_id!r}, not to {kind.value} {requested_id!r}"
        )
        super().__init__(message, constraint=MAPPING_KEY_CONSTRAINT)
        # Passing every value keeps the error picklable and copyable.
        self.args = (source, kind, existing_id, requested_id)
        self.source = source
        self.kind = kind
        self.existing_id = existing_id
        self.requested_id = requested_id


_GET_LEAGUE = "SELECT id, name FROM public.leagues WHERE id = %s"

_UPSERT_LEAGUE = """
INSERT INTO public.leagues AS t (id, name)
VALUES (%(id)s, %(name)s)
ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name
WHERE t.name IS DISTINCT FROM EXCLUDED.name
RETURNING (xmax = 0) AS inserted
"""

_GET_TEAM = "SELECT id, name FROM public.teams WHERE id = %s"

_UPSERT_TEAM = """
INSERT INTO public.teams AS t (id, name)
VALUES (%(id)s, %(name)s)
ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name
WHERE t.name IS DISTINCT FROM EXCLUDED.name
RETURNING (xmax = 0) AS inserted
"""

_INSERT_ALIAS = """
INSERT INTO public.team_aliases (source, alias, team_id)
VALUES (%s, %s, %s)
ON CONFLICT (source, alias) DO NOTHING
RETURNING team_id
"""

_GET_ALIAS_TEAM_ID = "SELECT team_id FROM public.team_aliases WHERE source = %s AND alias = %s"

# `COLLATE "C"` (byte order) makes the order the same on every database, whatever its locale.
# `source` and `alias` are the primary key, so no two rows tie and the order is total.
_LIST_ALIASES = """
SELECT source, alias, team_id
FROM public.team_aliases
ORDER BY source COLLATE "C", alias COLLATE "C"
"""

_FIND_TEAM_BY_ALIAS = """
SELECT t.id, t.name
FROM public.team_aliases AS a
JOIN public.teams AS t ON t.id = a.team_id
WHERE a.source = %s AND a.alias = %s
"""

# Source mappings. One fixed text per kind, because the internal id sits in a different column
# (and table) for each kind. Every value, the kind included, is a bound parameter.
_GET_MATCH_MAPPING = """
SELECT match_id AS internal_id FROM public.source_mappings
WHERE source = %s AND kind = %s AND source_id = %s
"""

_GET_TEAM_MAPPING = """
SELECT team_id AS internal_id FROM public.source_mappings
WHERE source = %s AND kind = %s AND source_id = %s
"""

_INSERT_MATCH_MAPPING = """
INSERT INTO public.source_mappings (source, kind, source_id, match_id)
VALUES (%s, %s, %s, %s)
ON CONFLICT (source, kind, source_id) DO NOTHING
RETURNING source_id
"""

_INSERT_TEAM_MAPPING = """
INSERT INTO public.source_mappings (source, kind, source_id, team_id)
VALUES (%s, %s, %s, %s)
ON CONFLICT (source, kind, source_id) DO NOTHING
RETURNING source_id
"""

_MATCH_EXISTS = "SELECT id FROM public.matches WHERE id = %s"

_GET_MAPPED_MATCH = """
SELECT m.id, m.kickoff
FROM public.source_mappings AS s
JOIN public.matches AS m ON m.id = s.match_id
WHERE s.source = %s AND s.kind = %s AND s.source_id = %s
"""

# The A04 natural key `matches_natural_key`: an exact comparison, no window.
_FIND_MATCH_ID_BY_NATURAL_KEY = """
SELECT id FROM public.matches
WHERE league_id = %s AND home_team_id = %s AND away_team_id = %s AND kickoff = %s
"""

_MATCH_COLUMNS = (
    "id, league_id, kickoff, home_team_id, away_team_id, status, minute, added_time, "
    "home_score, away_score, source, updated_at"
)

_GET_MATCH = _literal(f"SELECT {_MATCH_COLUMNS} FROM public.matches WHERE id = %s")

# Content columns, in one fixed order for the old and the new side of the comparison.
_MATCH_CONTENT = (
    "league_id, kickoff, home_team_id, away_team_id, status, minute, added_time, "
    "home_score, away_score"
)


def _prefixed(prefix: str) -> str:
    return ", ".join(f"{prefix}.{column.strip()}" for column in _MATCH_CONTENT.split(","))


_UPSERT_MATCH = _literal(
    f"""
INSERT INTO public.matches AS m ({_MATCH_COLUMNS})
VALUES (%(id)s, %(league_id)s, %(kickoff)s, %(home_team_id)s, %(away_team_id)s, %(status)s,
        %(minute)s, %(added_time)s, %(home_score)s, %(away_score)s, %(source)s, %(updated_at)s)
ON CONFLICT (id) DO UPDATE SET
    league_id = EXCLUDED.league_id,
    kickoff = EXCLUDED.kickoff,
    home_team_id = EXCLUDED.home_team_id,
    away_team_id = EXCLUDED.away_team_id,
    status = EXCLUDED.status,
    minute = EXCLUDED.minute,
    added_time = EXCLUDED.added_time,
    home_score = EXCLUDED.home_score,
    away_score = EXCLUDED.away_score,
    source = EXCLUDED.source,
    updated_at = EXCLUDED.updated_at
WHERE ({_prefixed("m")}) IS DISTINCT FROM ({_prefixed("EXCLUDED")})
RETURNING (xmax = 0) AS inserted
"""
)


async def _fetch_one(conn: Connection, query: LiteralString, params: Any) -> DictRow | None:
    async with conn.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(query, params)
        return await cursor.fetchone()


async def _upsert(conn: Connection, query: LiteralString, params: dict[str, Any]) -> WriteOutcome:
    row = await _fetch_one(conn, query, params)
    if row is None:
        return WriteOutcome.UNCHANGED
    return WriteOutcome.INSERTED if row["inserted"] else WriteOutcome.UPDATED


async def _fetch_all(conn: Connection, query: LiteralString) -> list[DictRow]:
    async with conn.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(query)
        return await cursor.fetchall()


# --- leagues ---------------------------------------------------------------------------------


async def get_league(conn: Connection, league_id: str) -> League | None:
    with translating_errors():
        row = await _fetch_one(conn, _GET_LEAGUE, (league_id,))
    return None if row is None else League(id=row["id"], name=row["name"])


async def upsert_league(conn: Connection, league: League) -> WriteOutcome:
    with translating_errors():
        return await _upsert(conn, _UPSERT_LEAGUE, {"id": league.id, "name": league.name})


# --- teams -----------------------------------------------------------------------------------


async def get_team(conn: Connection, team_id: str) -> Team | None:
    with translating_errors():
        row = await _fetch_one(conn, _GET_TEAM, (team_id,))
    return None if row is None else Team(id=row["id"], name=row["name"])


async def upsert_team(conn: Connection, team: Team) -> WriteOutcome:
    with translating_errors():
        return await _upsert(conn, _UPSERT_TEAM, {"id": team.id, "name": team.name})


# --- team aliases (source spelling -> internal team) ------------------------------------------
# Alias text is stored exactly as given, after trimming surrounding whitespace. Case and accent
# rules belong to the matching step (A08), not to the storage layer.


async def add_team_alias(conn: Connection, source: Source, alias: str, team_id: str) -> bool:
    """Save an alias. True if it was new, False if it already pointed to this team.

    The unique key of the table is (source, alias text), so "the same alias" means the same
    source and the same text after trimming. Nothing is ever overwritten. Raises:
    - `ValueError` if the alias is empty or only spaces;
    - `UnknownTeamError` if the team does not exist (checked first, nothing is written);
    - `AliasConflictError` (names the source and both team ids) if the alias already belongs to
      a different team;
    - `DatabaseQueryError` if the alias row vanished between the insert and the look-up (another
      session deleted it): nothing was changed, and trying again is safe.
    """
    clean = alias.strip()
    if not clean:
        raise ValueError("an alias must not be empty")
    with translating_errors():
        if await _fetch_one(conn, _GET_TEAM, (team_id,)) is None:
            raise UnknownTeamError(team_id)
        row = await _fetch_one(conn, _INSERT_ALIAS, (source.value, clean, team_id))
        if row is not None:
            return True
        existing = await _fetch_one(conn, _GET_ALIAS_TEAM_ID, (source.value, clean))
    if existing is None:
        raise DatabaseQueryError("the alias row changed while it was being added; try again")
    if existing["team_id"] == team_id:
        return False
    raise AliasConflictError(source, existing["team_id"], team_id)


async def list_aliases(conn: Connection) -> list[AliasRow]:
    """Every alias row, in a stable order (source, then alias text, in byte order).

    A read only: no write, no side effect. The alias text is returned exactly as stored.
    """
    with translating_errors():
        rows = await _fetch_all(conn, _LIST_ALIASES)
    return [
        AliasRow(source=Source(row["source"]), alias=row["alias"], team_id=row["team_id"])
        for row in rows
    ]


async def find_team_by_alias(conn: Connection, source: Source, alias: str) -> Team | None:
    with translating_errors():
        row = await _fetch_one(conn, _FIND_TEAM_BY_ALIAS, (source.value, alias.strip()))
    return None if row is None else Team(id=row["id"], name=row["name"])


# --- matches ---------------------------------------------------------------------------------


async def get_match(conn: Connection, match_id: str) -> Match | None:
    with translating_errors():
        row = await _fetch_one(conn, _GET_MATCH, (match_id,))
    if row is None:
        return None
    return Match(
        id=row["id"],
        league_id=row["league_id"],
        kickoff=row["kickoff"],
        home_team_id=row["home_team_id"],
        away_team_id=row["away_team_id"],
        status=MatchStatus(row["status"]),
        minute=row["minute"],
        added_time=row["added_time"],
        home_score=row["home_score"],
        away_score=row["away_score"],
        source=Source(row["source"]),
        updated_at=row["updated_at"],
    )


async def upsert_match(conn: Connection, match: Match) -> WriteOutcome:
    """Insert the match, or update it only if its content changed (see the module docstring).

    A second match with the same league, teams and kickoff but another id is rejected by the
    unique natural key (`DatabaseConstraintError`). Rescheduling keeps the id and changes the
    kickoff: A08 finds the id through source mappings.
    """
    params = {
        "id": match.id,
        "league_id": match.league_id,
        "kickoff": match.kickoff,
        "home_team_id": match.home_team_id,
        "away_team_id": match.away_team_id,
        "status": match.status.value,
        "minute": match.minute,
        "added_time": match.added_time,
        "home_score": match.home_score,
        "away_score": match.away_score,
        "source": match.source.value,
        "updated_at": match.updated_at,
    }
    with translating_errors():
        return await _upsert(conn, _UPSERT_MATCH, params)


async def find_match_id_by_natural_key(
    conn: Connection, league_id: str, home_team_id: str, away_team_id: str, kickoff: datetime
) -> str | None:
    """The id of the match with exactly this natural key, or None (a read only).

    The natural key is (league, home team, away team, kickoff), the unique constraint
    `matches_natural_key`. The comparison is exact: no time window, no fuzzy match (A18).
    The kickoff must be timezone-aware, so the database never guesses a time zone.
    """
    if kickoff.tzinfo is None or kickoff.utcoffset() is None:
        raise ValueError("the kickoff must be timezone-aware")
    params = (league_id, home_team_id, away_team_id, kickoff)
    with translating_errors():
        row = await _fetch_one(conn, _FIND_MATCH_ID_BY_NATURAL_KEY, params)
    return None if row is None else str(row["id"])


# --- source mappings (a source's own id -> our internal id, linked once) -----------------------
# The source's own id is stored exactly as given: no trimming, no case change. Only an empty id
# (or one of only spaces) is refused.


def _mapping_queries(kind: MappingKind) -> tuple[LiteralString, LiteralString]:
    """The fixed (read, insert) SQL texts of one kind."""
    if kind is MappingKind.MATCH:
        return _GET_MATCH_MAPPING, _INSERT_MATCH_MAPPING
    return _GET_TEAM_MAPPING, _INSERT_TEAM_MAPPING


async def find_source_mapping(
    conn: Connection, source: Source, kind: MappingKind, source_id: str
) -> str | None:
    """The internal id this (source, kind, source id) is linked to, or None (a read only)."""
    get_query, _insert_query = _mapping_queries(kind)
    params = (source.value, kind.value, source_id)
    with translating_errors():
        row = await _fetch_one(conn, get_query, params)
    return None if row is None else str(row["internal_id"])


async def get_mapped_match(
    conn: Connection, source: Source, source_id: str
) -> tuple[str, datetime] | None:
    """The internal match id of a `match` mapping and the kickoff stored for that match.

    One query (the mapping joined with its match). The kickoff comes back in UTC. None if the
    source id has no mapping. A read only.
    """
    params = (source.value, MappingKind.MATCH.value, source_id)
    with translating_errors():
        row = await _fetch_one(conn, _GET_MAPPED_MATCH, params)
    if row is None:
        return None
    stored: datetime = row["kickoff"]
    return str(row["id"]), stored.astimezone(UTC)


async def add_source_mapping(
    conn: Connection, source: Source, kind: MappingKind, source_id: str, internal_id: str
) -> bool:
    """Link a source id to an internal id. True if it was new, False if already linked so.

    The unique key is (source, kind, source id). Nothing is ever overwritten, and the same
    mapping again writes nothing (`ON CONFLICT DO NOTHING`). Raises:
    - `ValueError` if the source id is empty or only spaces;
    - `UnknownMatchError` (kind `match`) or `UnknownTeamError` (kind `team`) if the internal id
      does not exist (checked first, nothing is written);
    - `MappingConflictError` (names the source, the kind and both internal ids) if the source id
      is already linked to a different internal id;
    - `DatabaseQueryError` if the mapping row vanished between the insert and the look-up
      (another session deleted it): nothing was changed, and trying again is safe.
    """
    if not source_id.strip():
        raise ValueError("a source id must not be empty")
    get_query, insert_query = _mapping_queries(kind)
    with translating_errors():
        if kind is MappingKind.MATCH:
            if await _fetch_one(conn, _MATCH_EXISTS, (internal_id,)) is None:
                raise UnknownMatchError(internal_id)
        elif await _fetch_one(conn, _GET_TEAM, (internal_id,)) is None:
            raise UnknownTeamError(internal_id)
        params = (source.value, kind.value, source_id)
        if await _fetch_one(conn, insert_query, (*params, internal_id)) is not None:
            return True
        existing = await _fetch_one(conn, get_query, params)
    if existing is None:
        raise DatabaseQueryError("the mapping row changed while it was being added; try again")
    if existing["internal_id"] == internal_id:
        return False
    raise MappingConflictError(source, kind, str(existing["internal_id"]), internal_id)


# --- batch functions for the fixtures save step (A08b part 1) ---------------------------------
# One call is ONE statement, however many fixtures it covers, so a league costs a small constant
# number of queries (docs/BUILD_LOG.md, A08b-1). An empty batch makes no query at all. Every value
# is a bound parameter: the many rows travel as ONE `jsonb` parameter that the statement unpacks
# with `jsonb_to_recordset`, and a source id list as one text array (`= ANY(%s)`). Nothing is
# written into the SQL text. Errors leave as typed `DatabaseError`s, as everywhere in this file.

NaturalKey = tuple[str, str, str, datetime]
"""(league id, home team id, away team id, kickoff): the A04 natural key `matches_natural_key`."""

MATCH_KEY_CONSTRAINT = "matches_natural_key"


class MatchKeyConflictError(DatabaseConstraintError):
    """A kickoff change would give a match the natural key of ANOTHER match (A08b part 1).

    Added because no existing error fits: `AliasConflictError` and `MappingConflictError` name an
    alias or a source id. It names the two internal match ids, never any source text. It is a
    `DatabaseConstraintError`, because the database would reject the update too (unique key), and
    the save step raises it BEFORE any write, so no transaction is left aborted.
    """

    def __init__(self, match_id: str, other_match_id: str) -> None:
        message = (
            f"the new kickoff of match {match_id!r} would collide with the natural key of "
            f"match {other_match_id!r}"
        )
        super().__init__(message, constraint=MATCH_KEY_CONSTRAINT)
        # Passing every value keeps the error picklable and copyable.
        self.args = (match_id, other_match_id)
        self.match_id = match_id
        self.other_match_id = other_match_id


@dataclass(frozen=True, slots=True)
class StoredMatchState:
    """The columns of a stored match that the save step compares. Kickoff is UTC."""

    id: str
    league_id: str
    home_team_id: str
    away_team_id: str
    kickoff: datetime
    status: MatchStatus
    home_score: int | None
    away_score: int | None

    @property
    def natural_key(self) -> NaturalKey:
        return (self.league_id, self.home_team_id, self.away_team_id, self.kickoff)


@dataclass(frozen=True, slots=True)
class MatchContentUpdate:
    """The new content of one stored match. `source` and `updated_at` go with a real change."""

    match_id: str
    kickoff: datetime
    status: MatchStatus
    home_score: int | None
    away_score: int | None
    source: Source
    updated_at: datetime


_STATE_COLUMNS = (
    "m.id, m.league_id, m.home_team_id, m.away_team_id, m.kickoff, m.status, "
    "m.home_score, m.away_score"
)

_GET_STATES_BY_MAPPING = _literal(
    f"""
SELECT s.source_id, {_STATE_COLUMNS}
FROM public.source_mappings AS s
JOIN public.matches AS m ON m.id = s.match_id
WHERE s.source = %s AND s.kind = %s AND s.source_id = ANY(%s)
"""
)

_GET_STATES_BY_KEYS = _literal(
    f"""
SELECT {_STATE_COLUMNS}
FROM jsonb_to_recordset(%s::jsonb)
    AS k (league_id text, home_team_id text, away_team_id text, kickoff timestamptz)
JOIN public.matches AS m
    ON m.league_id = k.league_id AND m.home_team_id = k.home_team_id
    AND m.away_team_id = k.away_team_id AND m.kickoff = k.kickoff
"""
)

_INSERT_MATCHES = """
INSERT INTO public.matches (
    id, league_id, kickoff, home_team_id, away_team_id, status, minute, added_time,
    home_score, away_score, source, updated_at
)
SELECT x.id, x.league_id, x.kickoff, x.home_team_id, x.away_team_id, x.status, x.minute,
       x.added_time, x.home_score, x.away_score, x.source, x.updated_at
FROM jsonb_to_recordset(%s::jsonb) AS x (
    id text, league_id text, kickoff timestamptz, home_team_id text, away_team_id text,
    status text, minute integer, added_time integer, home_score integer, away_score integer,
    source text, updated_at timestamptz
)
RETURNING id
"""

# The comparison is in the statement (as for `_UPSERT_MATCH`): a row whose content is already the
# new content gets no new version, whatever the caller believed.
# LIVE DATA GUARD (A12 step 1): status and scores are taken from the update ONLY while the STORED
# status is `not_started` (the live pipeline owns them after that). The check is made on the
# stored row at write time, so a live update that landed after the save step read the row is not
# undone. For such a row only a kickoff difference lets the row through.
_UPDATE_MATCH_CONTENTS = """
UPDATE public.matches AS m
SET kickoff = u.kickoff,
    status = CASE WHEN m.status = 'not_started' THEN u.status ELSE m.status END,
    home_score = CASE WHEN m.status = 'not_started' THEN u.home_score ELSE m.home_score END,
    away_score = CASE WHEN m.status = 'not_started' THEN u.away_score ELSE m.away_score END,
    source = u.source, updated_at = u.updated_at
FROM jsonb_to_recordset(%s::jsonb) AS u (
    id text, kickoff timestamptz, status text, home_score integer, away_score integer,
    source text, updated_at timestamptz
)
WHERE m.id = u.id
  AND (
    m.kickoff IS DISTINCT FROM u.kickoff
    OR (
      m.status = 'not_started'
      AND (m.status, m.home_score, m.away_score)
          IS DISTINCT FROM (u.status, u.home_score, u.away_score)
    )
  )
RETURNING m.id
"""

_INSERT_MATCH_MAPPINGS = """
INSERT INTO public.source_mappings (source, kind, source_id, match_id)
SELECT %s::text, %s::text, x.source_id, x.match_id
FROM jsonb_to_recordset(%s::jsonb) AS x (source_id text, match_id text)
ON CONFLICT (source, kind, source_id) DO NOTHING
RETURNING source_id
"""


def _iso(moment: datetime) -> str:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("a datetime sent to the database must be timezone-aware")
    return moment.astimezone(UTC).isoformat()


async def _fetch_rows(conn: Connection, query: LiteralString, params: Any) -> list[DictRow]:
    async with conn.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(query, params)
        return await cursor.fetchall()


def _state(row: DictRow) -> StoredMatchState:
    kickoff: datetime = row["kickoff"]
    return StoredMatchState(
        id=str(row["id"]),
        league_id=row["league_id"],
        home_team_id=row["home_team_id"],
        away_team_id=row["away_team_id"],
        kickoff=kickoff.astimezone(UTC),
        status=MatchStatus(row["status"]),
        home_score=row["home_score"],
        away_score=row["away_score"],
    )


async def get_match_states_by_mapping(
    conn: Connection, source: Source, source_ids: Sequence[str]
) -> dict[str, StoredMatchState]:
    """The stored match of each source match id that has a `match` mapping (a read only).

    ONE query for the whole list (none for an empty list). The result is keyed by the source id;
    an id without a mapping is simply absent.
    """
    if not source_ids:
        return {}
    params = (source.value, MappingKind.MATCH.value, list(source_ids))
    with translating_errors():
        rows = await _fetch_rows(conn, _GET_STATES_BY_MAPPING, params)
    return {str(row["source_id"]): _state(row) for row in rows}


async def get_match_states_by_natural_keys(
    conn: Connection, keys: Sequence[NaturalKey]
) -> dict[NaturalKey, StoredMatchState]:
    """The stored match of each exact natural key that exists (a read only).

    ONE query for the whole list (none for an empty list). Exact comparison, no window. The
    result is keyed by the natural key as asked, with the kickoff in UTC.
    """
    if not keys:
        return {}
    payload = [
        {
            "league_id": league_id,
            "home_team_id": home_team_id,
            "away_team_id": away_team_id,
            "kickoff": _iso(kickoff),
        }
        for league_id, home_team_id, away_team_id, kickoff in keys
    ]
    with translating_errors():
        rows = await _fetch_rows(conn, _GET_STATES_BY_KEYS, (Jsonb(payload),))
    states = (_state(row) for row in rows)
    return {state.natural_key: state for state in states}


async def insert_matches(conn: Connection, matches: Sequence[Match]) -> int:
    """Insert new matches in ONE statement. Returns how many rows were inserted.

    A plain INSERT: an id or natural key that already exists raises `DatabaseConstraintError`
    (the caller's transaction rolls back), so nothing is ever overwritten here. An empty list
    makes no query.
    """
    if not matches:
        return 0
    payload = [
        {
            "id": match.id,
            "league_id": match.league_id,
            "kickoff": _iso(match.kickoff),
            "home_team_id": match.home_team_id,
            "away_team_id": match.away_team_id,
            "status": match.status.value,
            "minute": match.minute,
            "added_time": match.added_time,
            "home_score": match.home_score,
            "away_score": match.away_score,
            "source": match.source.value,
            "updated_at": _iso(match.updated_at),
        }
        for match in matches
    ]
    with translating_errors():
        rows = await _fetch_rows(conn, _INSERT_MATCHES, (Jsonb(payload),))
    return len(rows)


async def update_match_contents(conn: Connection, updates: Sequence[MatchContentUpdate]) -> int:
    """Update the content of existing matches in ONE statement. Returns how many rows changed.

    Only kickoff, status and both scores are content here (minute and added time are left alone).
    A row whose content already equals the new content is NOT written (the comparison runs in the
    statement), so the count can be lower than the list. An empty list makes no query.
    Status and scores are written only for a row whose stored status is `not_started` (A12 step 1,
    see `_UPDATE_MATCH_CONTENTS`); for any other row only the kickoff can change.
    """
    if not updates:
        return 0
    payload = [
        {
            "id": update.match_id,
            "kickoff": _iso(update.kickoff),
            "status": update.status.value,
            "home_score": update.home_score,
            "away_score": update.away_score,
            "source": update.source.value,
            "updated_at": _iso(update.updated_at),
        }
        for update in updates
    ]
    with translating_errors():
        rows = await _fetch_rows(conn, _UPDATE_MATCH_CONTENTS, (Jsonb(payload),))
    return len(rows)


async def add_match_mappings(
    conn: Connection, source: Source, links: Sequence[tuple[str, str]]
) -> int:
    """Link source match ids to internal match ids in ONE statement. Returns how many are new.

    `links` holds (source match id, internal match id). Nothing is overwritten
    (`ON CONFLICT DO NOTHING`), so a link that already exists is not counted. The foreign key
    rejects an unknown match id (`DatabaseConstraintError`). A blank source id raises
    `ValueError` before any query. An empty list makes no query.
    """
    if not links:
        return 0
    if any(not source_id.strip() for source_id, _match_id in links):
        raise ValueError("a source id must not be empty")
    payload = [{"source_id": source_id, "match_id": match_id} for source_id, match_id in links]
    params = (source.value, MappingKind.MATCH.value, Jsonb(payload))
    with translating_errors():
        rows = await _fetch_rows(conn, _INSERT_MATCH_MAPPINGS, params)
    return len(rows)


@dataclass(frozen=True, slots=True)
class LeagueSummary:
    """A small read of one league's stored matches (A08b part 2). Kickoffs are UTC.

    A league without any stored match has `matches` 0 and no kickoffs.
    """

    league_id: str
    matches: int
    earliest_kickoff: datetime | None
    latest_kickoff: datetime | None


# ONE statement for any number of leagues. A league without a match gives no row here; the
# function below fills it in with zero.
_LEAGUE_SUMMARIES = """
SELECT league_id, count(*) AS matches, min(kickoff) AS earliest_kickoff,
       max(kickoff) AS latest_kickoff
FROM public.matches
WHERE league_id = ANY(%s)
GROUP BY league_id
"""


async def get_league_summaries(
    conn: Connection, league_ids: Sequence[str]
) -> dict[str, LeagueSummary]:
    """Number of matches, earliest and latest kickoff (UTC) for each given league (a read only).

    ONE query for the whole list (none for an empty list). Every asked league is in the result,
    in the order asked: a league without matches has 0 matches and no kickoffs.
    """
    if not league_ids:
        return {}
    with translating_errors():
        rows = await _fetch_rows(conn, _literal(_LEAGUE_SUMMARIES), (list(league_ids),))
    found: dict[str, LeagueSummary] = {}
    for row in rows:
        earliest: datetime | None = row["earliest_kickoff"]
        latest: datetime | None = row["latest_kickoff"]
        league_id = str(row["league_id"])
        found[league_id] = LeagueSummary(
            league_id=league_id,
            matches=int(row["matches"]),
            earliest_kickoff=earliest.astimezone(UTC) if earliest is not None else None,
            latest_kickoff=latest.astimezone(UTC) if latest is not None else None,
        )
    return {
        league_id: found.get(league_id, LeagueSummary(league_id, 0, None, None))
        for league_id in league_ids
    }
