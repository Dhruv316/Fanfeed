"""The match lookup protocol (A08a part 1): what the fixtures normalizer asks about stored matches.

The normalizer depends on this small protocol, never on a database. Two questions:
- `find_mapped_match`: is there a source mapping for (source, kind `match`, the source's own match
  id)? If so, the internal match id and the kickoff that is stored for that match.
- `find_match_by_natural_key`: is there a match with exactly this natural key (league, home team,
  away team, kickoff)? If so, its internal match id. The key is the A04 unique constraint
  `matches_natural_key`. It is an exact comparison: no window, no fuzzy matching (A18).

ASYNC, because the A04 repository functions that part 2 will use are async functions that take an
open `psycopg` connection (`async def get_match(conn, match_id)` and the others). The in-memory
fake for tests is in `tests/fakes/match_lookup.py`. The database version is part 2 and does not
exist yet.

KIND. The mapping table of part 2 has a kind column. This protocol only asks about matches, so the
kind is fixed by the method (`MAPPING_KIND_MATCH`) and is not an argument.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Final, Protocol

from fanfeed.domain.enums import Source

MAPPING_KIND_MATCH: Final = "match"


@dataclass(frozen=True, slots=True)
class MatchNaturalKey:
    """The A04 natural key of a match: league, home team, away team and kickoff (aware, UTC)."""

    league_id: str
    home_team_id: str
    away_team_id: str
    kickoff: datetime

    def __post_init__(self) -> None:
        if self.kickoff.tzinfo is None or self.kickoff.utcoffset() is None:
            raise ValueError("the kickoff of a natural key must be timezone-aware")


@dataclass(frozen=True, slots=True)
class MappedMatch:
    """What a source mapping gives: the internal match id and the kickoff stored for it."""

    match_id: str
    kickoff: datetime

    def __post_init__(self) -> None:
        if not self.match_id.strip():
            raise ValueError("match_id must not be empty")
        if self.kickoff.tzinfo is None or self.kickoff.utcoffset() is None:
            raise ValueError("the stored kickoff must be timezone-aware")


class MatchLookup(Protocol):
    """Read-only questions about stored matches. Implementations write nothing."""

    async def find_mapped_match(self, source: Source, source_match_id: str) -> MappedMatch | None:
        """The mapping of this source match id (kind `match`), or None if there is none."""
        ...

    async def find_match_by_natural_key(self, key: MatchNaturalKey) -> str | None:
        """The internal match id with exactly this natural key, or None if there is none."""
        ...
