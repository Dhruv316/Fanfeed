"""The team alias matcher (A08 part 2.2): a pure class and its result types.

`AliasMatcher` is built once from alias rows (source, alias text, team id) and then answers
`match(source, raw_name)`. Docs/04: teams are matched through an explicit alias table; an unknown
team is flagged, never silently guessed. Nothing here reads a database, a file, the network, the
clock or the environment, and nothing is kept in a global. Loading the rows from the database is a
later part (part 4).

BUILDING. For every row the name key of the alias is computed with `name_key` (A08 part 2.1).
Rows are read in order, and the first problem stops the build:
- a row whose key is empty raises `EmptyAliasKeyError` (it names the source and the row position);
- two rows with the same source and the same key and the SAME team id are harmless duplicates and
  are kept once (even if the alias texts differ, for example in case);
- two rows with the same source and the same key and DIFFERENT team ids raise
  `AmbiguousAliasError` (it names the source, the key and both team ids).
A row is never dropped, merged or fixed silently. The same key with different team ids under two
DIFFERENT sources is not an ambiguity: each source has its own aliases.

MATCHING. `match` computes the key of the raw name and looks it up among the aliases of THAT source
only. The comparison is exact on the key. There is no fuzzy matching, no nickname, no stop-word
removal, no fallback to another source and no closest candidate. The answer is a `TeamMatch` (team
id and the key used) or an `UnknownTeam` (the source and the raw name exactly as given). An unknown,
empty or blank name is just unknown: `match` raises nothing. A name whose key is empty is unknown,
never matched.

IMMUTABLE. The matcher copies what it needs while it is built. It never changes the rows it was
given, a change of the given list afterwards does not reach it, no public method changes it, and
setting or deleting an attribute raises `AttributeError`. Its results are frozen dataclasses.

Team ids are opaque text. They are not checked here: the database guarantees them (the alias table
points to a team by a foreign key).
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import NoReturn, final

from fanfeed.domain.common import InternalId
from fanfeed.domain.enums import Source
from fanfeed.matching.errors import AmbiguousAliasError, EmptyAliasKeyError
from fanfeed.matching.name_key import name_key


@dataclass(frozen=True, slots=True)
class AliasRow:
    """One row of the alias table: a team as ONE source spells it, and our team id."""

    source: Source
    alias: str
    team_id: InternalId


@dataclass(frozen=True, slots=True)
class TeamMatch:
    """The raw name matched a team. `key` is the name key that was compared."""

    source: Source
    team_id: InternalId
    key: str


@dataclass(frozen=True, slots=True)
class UnknownTeam:
    """The raw name matched no team. Both values are exactly as given to `match`."""

    source: Source
    raw_name: str


MatchResult = TeamMatch | UnknownTeam


@dataclass(frozen=True, slots=True)
class SourceCounts:
    """How many aliases (distinct keys) and how many distinct teams one source holds."""

    aliases: int
    teams: int


_NO_ALIASES: Mapping[str, InternalId] = MappingProxyType({})


@final
class AliasMatcher:
    """Exact matching of team names to team ids, per source. See the module text."""

    __slots__ = ("_counts", "_index")

    _counts: Mapping[Source, SourceCounts]
    _index: Mapping[Source, Mapping[str, InternalId]]

    def __init__(self, rows: Iterable[AliasRow]) -> None:
        index: dict[Source, dict[str, InternalId]] = {}
        for position, row in enumerate(rows):
            key = name_key(row.alias)
            if key == "":
                raise EmptyAliasKeyError(row.source, position, row.alias)
            keys = index.setdefault(row.source, {})
            if key not in keys:
                keys[key] = row.team_id
            elif keys[key] != row.team_id:
                first, second = sorted((keys[key], row.team_id))
                raise AmbiguousAliasError(row.source, key, first, second)
        counts = {
            source: SourceCounts(
                aliases=len(index.get(source, {})),
                teams=len(set(index.get(source, {}).values())),
            )
            for source in Source
        }
        frozen = {source: MappingProxyType(keys) for source, keys in index.items()}
        object.__setattr__(self, "_counts", MappingProxyType(counts))
        object.__setattr__(self, "_index", MappingProxyType(frozen))

    def match(self, source: Source, raw_name: str) -> MatchResult:
        """The team of `raw_name` among the aliases of `source`, or the unknown result."""
        key = name_key(raw_name)
        if key == "":
            return UnknownTeam(source, raw_name)
        team_id = self._index.get(source, _NO_ALIASES).get(key)
        if team_id is None:
            return UnknownTeam(source, raw_name)
        return TeamMatch(source, team_id, key)

    def counts(self) -> Mapping[Source, SourceCounts]:
        """Alias and team counts for EVERY source (zeros for a source without aliases).

        A read-only copy of numbers, for logs and tests. `aliases` counts the distinct keys, so a
        harmless duplicate row counts once; `teams` counts the distinct team ids.
        """
        return MappingProxyType(dict(self._counts))

    def __setattr__(self, name: str, value: object) -> NoReturn:
        raise AttributeError("an AliasMatcher cannot be changed after it is built")

    def __delattr__(self, name: str) -> NoReturn:
        raise AttributeError("an AliasMatcher cannot be changed after it is built")
