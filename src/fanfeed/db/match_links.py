"""Storage of the cross-source match links (A18a step 3): two batch reads and one batch insert.

It only reads and writes what it is given. The linking rules are in `matching/match_links.py`.
Same style as the other batch functions: an open connection, bound parameters, fixed SQL texts,
typed errors without driver text.

QUERIES PER LEAGUE, whatever the number of games or matches:
- `get_link_candidates`: 1 query (none without a game id, unless the caller asks for it);
- `get_match_links`: 1 query (none when both id lists are empty);
- `add_match_links`: 1 transaction with 1 statement, plus 1 read in the same transaction only
  when a row was not inserted. No link to write: no transaction and no query.
`get_link_coverage` is the end of run summary: 1 query for all leagues together.

NOTHING IS EVER OVERWRITTEN. There is no UPDATE and no DELETE here. The insert skips a match that
already has another source id (with or without the unique index of migration 7) and ends in
`ON CONFLICT DO NOTHING` without a target, so both unique rules of the table are covered.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from types import MappingProxyType
from typing import LiteralString

from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from fanfeed.db.errors import translating_errors
from fanfeed.db.repositories import Connection, MappingKind, _fetch_rows
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.matching.match_links import LinkCandidate

# The second half of the OR brings in the matches that the batch's games are ALREADY linked to,
# whatever their league or kickoff: a link that is not among the candidates cannot be checked and
# would be reported as a conflict on every run.
_GET_CANDIDATES: LiteralString = """
SELECT m.id, m.league_id, m.home_team_id, m.away_team_id, m.kickoff, m.status
FROM public.matches AS m
WHERE (m.league_id = %(league_id)s AND m.kickoff >= %(start)s AND m.kickoff <= %(end)s)
   OR m.id IN (
       SELECT s.match_id FROM public.source_mappings AS s
       WHERE s.source = %(source)s AND s.kind = %(kind)s
         AND s.source_id = ANY(%(source_ids)s)
   )
ORDER BY m.kickoff, m.id COLLATE "C"
"""

_GET_LINKS: LiteralString = """
SELECT source_id, match_id
FROM public.source_mappings
WHERE source = %(source)s AND kind = %(kind)s
  AND (match_id = ANY(%(match_ids)s) OR source_id = ANY(%(source_ids)s))
"""

_INSERT_LINKS: LiteralString = """
INSERT INTO public.source_mappings (source, kind, source_id, match_id)
SELECT %(source)s::text, %(kind)s::text, x.source_id, x.match_id
FROM jsonb_to_recordset(%(links)s::jsonb) AS x (source_id text, match_id text)
WHERE NOT EXISTS (
    SELECT 1 FROM public.source_mappings AS s
    WHERE s.source = %(source)s AND s.kind = %(kind)s
      AND s.match_id = x.match_id AND s.source_id <> x.source_id
)
ON CONFLICT DO NOTHING
RETURNING source_id
"""

# Read only when the insert left rows out: which of them are stored exactly as asked.
_GET_STORED_LINKS: LiteralString = """
SELECT source_id, match_id
FROM public.source_mappings
WHERE source = %(source)s AND kind = %(kind)s AND source_id = ANY(%(source_ids)s)
"""

# DISTINCT, so that bad data (two links on one match, possible before migration 7) is not
# counted twice.
_GET_COVERAGE: LiteralString = """
SELECT m.league_id, count(DISTINCT m.id) AS matches, count(DISTINCT s.match_id) AS linked
FROM public.matches AS m
LEFT JOIN public.source_mappings AS s
    ON s.match_id = m.id AND s.source = %(source)s AND s.kind = %(kind)s
WHERE m.league_id = ANY(%(league_ids)s)
GROUP BY m.league_id
"""


@dataclass(frozen=True, slots=True)
class StoredLinks:
    """The stored `match` links of one source, in both directions."""

    by_game: Mapping[str, str]
    by_match: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class LinkWriteResult:
    """What one batch insert did. `conflicts` holds the source ids of the rows that were not
    written because that source id or that match is already linked to something else."""

    inserted: int
    already_present: int
    conflicts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class LinkCoverage:
    """How many of one league's stored matches carry a link of the source."""

    league_id: str
    matches: int
    linked: int


def _base(source: Source) -> dict[str, object]:
    return {"source": source.value, "kind": MappingKind.MATCH.value}


def _candidate(row: DictRow) -> LinkCandidate:
    kickoff: datetime = row["kickoff"]
    return LinkCandidate(
        match_id=str(row["id"]),
        league_key=row["league_id"],
        home_team_id=row["home_team_id"],
        away_team_id=row["away_team_id"],
        kickoff=kickoff.astimezone(UTC),
        status=MatchStatus(row["status"]),
    )


async def get_link_candidates(
    conn: Connection,
    source: Source,
    league_id: str,
    *,
    start: datetime,
    end: datetime,
    source_ids: Sequence[str],
    read_without_source_ids: bool = False,
) -> tuple[LinkCandidate, ...]:
    """The matches of one league with `start <= kickoff <= end`, plus every match that one of
    `source_ids` is already linked to. A read only, ONE query. Without a source id no query is
    made, unless `read_without_source_ids` is set (the link job needs the window for coverage)."""
    for moment in (start, end):
        if moment.tzinfo is None or moment.utcoffset() is None:
            raise ValueError("the window must be timezone-aware")
    if not source_ids and not read_without_source_ids:
        return ()
    params = _base(source) | {
        "league_id": league_id,
        "start": start,
        "end": end,
        "source_ids": list(source_ids),
    }
    with translating_errors():
        rows = await _fetch_rows(conn, _GET_CANDIDATES, params)
    return tuple(_candidate(row) for row in rows)


async def get_match_links(
    conn: Connection, source: Source, match_ids: Sequence[str], source_ids: Sequence[str]
) -> StoredLinks:
    """The stored links of these matches and of these source ids. A read only, ONE query."""
    rows: list[DictRow] = []
    if match_ids or source_ids:
        params = _base(source) | {"match_ids": list(match_ids), "source_ids": list(source_ids)}
        with translating_errors():
            rows = await _fetch_rows(conn, _GET_LINKS, params)
    by_game = {str(row["source_id"]): str(row["match_id"]) for row in rows}
    by_match = {match_id: source_id for source_id, match_id in by_game.items()}
    return StoredLinks(MappingProxyType(by_game), MappingProxyType(by_match))


async def add_match_links(
    conn: Connection, source: Source, links: Sequence[tuple[str, str]]
) -> LinkWriteResult:
    """Insert (source id, match id) links in ONE transaction. Nothing is ever overwritten.

    The function opens the transaction itself, so give it a fresh connection. A blank source id,
    or a source id or match id given twice, is a `ValueError` before any query. An unknown match
    id breaks the foreign key: `DatabaseConstraintError`, and nothing of the batch is stored.
    """
    if not links:
        return LinkWriteResult(0, 0, ())
    wanted = dict(links)
    if any(not source_id.strip() for source_id in wanted):
        raise ValueError("a source id must not be empty")
    if len(wanted) != len(links) or len(set(wanted.values())) != len(links):
        raise ValueError("a source id or a match id appears twice in one batch of links")
    payload = [{"source_id": source_id, "match_id": match_id} for source_id, match_id in links]
    with translating_errors():
        async with conn.transaction():
            params = _base(source) | {"links": Jsonb(payload)}
            rows = await _fetch_rows(conn, _INSERT_LINKS, params)
            inserted = {str(row["source_id"]) for row in rows}
            left_out = [source_id for source_id in wanted if source_id not in inserted]
            stored: dict[str, str] = {}
            if left_out:
                params = _base(source) | {"source_ids": left_out}
                rows = await _fetch_rows(conn, _GET_STORED_LINKS, params)
                stored = {str(row["source_id"]): str(row["match_id"]) for row in rows}
    conflicts = tuple(i for i in left_out if stored.get(i) != wanted[i])
    return LinkWriteResult(len(inserted), len(left_out) - len(conflicts), conflicts)


async def get_link_coverage(
    conn: Connection, source: Source, league_ids: Sequence[str]
) -> tuple[LinkCoverage, ...]:
    """Matches and linked matches per league, in the order asked. A read only, ONE query."""
    if not league_ids:
        return ()
    params = _base(source) | {"league_ids": list(league_ids)}
    with translating_errors():
        rows = await _fetch_rows(conn, _GET_COVERAGE, params)
    found = {str(row["league_id"]): row for row in rows}
    return tuple(
        LinkCoverage(i, int(found[i]["matches"]), int(found[i]["linked"]))
        if i in found
        else LinkCoverage(i, 0, 0)
        for i in league_ids
    )
