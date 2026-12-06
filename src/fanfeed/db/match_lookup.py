"""The database `MatchLookup` (A08a part 2): the normalizer's two questions, asked of PostgreSQL.

It implements the part 1 protocol in `fanfeed/normalize/lookup.py` as written, with no change to
the protocol. It is built on the repository functions of `fanfeed/db/repositories.py`:
- `find_mapped_match` uses `get_mapped_match` (the `match` mapping joined with its match, so the
  stored kickoff comes with the internal id in one query);
- `find_match_by_natural_key` uses `find_match_id_by_natural_key` (the exact A04 natural key).

It takes an open connection, like every repository function, so the caller decides the
transaction (use `Database.connection()`). It only reads: it writes nothing.
"""

from fanfeed.db.repositories import Connection, find_match_id_by_natural_key, get_mapped_match
from fanfeed.domain.enums import Source
from fanfeed.normalize.lookup import MappedMatch, MatchNaturalKey


class DatabaseMatchLookup:
    """Mappings and matches read from the database. Implements `MatchLookup`."""

    def __init__(self, conn: Connection) -> None:
        self._conn = conn

    async def find_mapped_match(self, source: Source, source_match_id: str) -> MappedMatch | None:
        found = await get_mapped_match(self._conn, source, source_match_id)
        if found is None:
            return None
        match_id, kickoff = found
        return MappedMatch(match_id=match_id, kickoff=kickoff)

    async def find_match_by_natural_key(self, key: MatchNaturalKey) -> str | None:
        return await find_match_id_by_natural_key(
            self._conn, key.league_id, key.home_team_id, key.away_team_id, key.kickoff
        )
