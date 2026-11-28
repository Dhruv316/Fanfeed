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
from fanfeed.domain.errors import DatabaseConstraintError
from fanfeed.domain.models import League, Match, Team

Connection = AsyncConnection[Any]


def _literal(text: str) -> LiteralString:
    """psycopg wants literal SQL text. Ours is built only from the constants in this file."""
    return text


class WriteOutcome(StrEnum):
    """What an upsert did. `UNCHANGED` means no row was written."""

    INSERTED = "inserted"
    UPDATED = "updated"
    UNCHANGED = "unchanged"


class AliasConflictError(DatabaseConstraintError):
    """The alias already points to a different team. Aliases are never moved silently."""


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

    Raises `AliasConflictError` if the alias already belongs to a different team, and
    `DatabaseConstraintError` if the team does not exist.
    """
    clean = alias.strip()
    if not clean:
        raise ValueError("an alias must not be empty")
    with translating_errors():
        row = await _fetch_one(conn, _INSERT_ALIAS, (source.value, clean, team_id))
        if row is not None:
            return True
        existing = await _fetch_one(conn, _GET_ALIAS_TEAM_ID, (source.value, clean))
    if existing is not None and existing["team_id"] == team_id:
        return False
    raise AliasConflictError(
        f"the alias is already used by another team for source {source.value}",
        constraint="team_aliases_pkey",
    )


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
