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

from enum import StrEnum
from typing import Any, LiteralString

from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row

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


ALIAS_KEY_CONSTRAINT = "team_aliases_pkey"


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
