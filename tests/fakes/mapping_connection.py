"""A fake connection for the mapping repository tests (A08a part 2). It lives under tests/.

It follows the repository's own interface (`conn.cursor(row_factory=...)` as an async context
manager, `cursor.execute(query, params)`, `fetchone()`, `fetchall()`), like the fake in
`test_repository_aliases.py`. It keeps MADE UP teams, matches and mappings in dictionaries and
answers ONLY the exact SQL texts of `fanfeed.db.repositories` that the mapping code uses. Any other
text, for example one with a value written into it, fails the test. It checks that the values are
bound parameters and that the kind in the parameters is the kind the SQL text belongs to.

It copies only the rules of the real tables that the code relies on: the unique key (source, kind,
source id), the natural key of a match, and the join of a mapping with its match. It does not copy
anything else, and it proves nothing about PostgreSQL (the integration tests do that).
"""

import copy
import re
from dataclasses import dataclass
from datetime import datetime
from types import TracebackType
from typing import Any, Self, cast

from fanfeed.db import repositories
from fanfeed.db.repositories import Connection


@dataclass(frozen=True)
class StoredMatch:
    """A made-up row of `matches`: only the columns the mapping code reads."""

    league_id: str
    home_team_id: str
    away_team_id: str
    kickoff: datetime


Snapshot = tuple[dict[str, str], dict[str, StoredMatch], dict[tuple[str, str, str], str]]


@dataclass(frozen=True)
class Call:
    query: str
    params: object


class FakeMappingCursor:
    def __init__(self, owner: "FakeMappingConnection") -> None:
        self._owner = owner
        self._rows: list[dict[str, Any]] = []

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None

    async def execute(self, query: str, params: object = None) -> None:
        self._rows = self._owner.run(query, params)

    async def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    async def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)


class FakeMappingConnection:
    """MADE UP in-memory stand-in for an open connection (see the module text)."""

    def __init__(self) -> None:
        self.teams: dict[str, str] = {}
        self.matches: dict[str, StoredMatch] = {}
        self.mappings: dict[tuple[str, str, str], str] = {}
        self.calls: list[Call] = []
        self.vanish_on_lookup = False
        self.fail_with: BaseException | None = None

    def cursor(self, *, row_factory: object = None) -> FakeMappingCursor:
        return FakeMappingCursor(self)

    def snapshot(self) -> Snapshot:
        return copy.deepcopy((self.teams, self.matches, self.mappings))

    def run(self, query: str, params: object) -> list[dict[str, Any]]:
        self.calls.append(Call(query, params))
        if self.fail_with is not None:
            raise self.fail_with
        self._check_bound(query, params)
        if query == repositories._GET_TEAM:
            (team_id,) = cast(tuple[str], params)
            if team_id not in self.teams:
                return []
            return [{"id": team_id, "name": self.teams[team_id]}]
        if query == repositories._MATCH_EXISTS:
            (match_id,) = cast(tuple[str], params)
            return [{"id": match_id}] if match_id in self.matches else []
        if query == repositories._GET_MATCH_MAPPING:
            return self._get_mapping(params, "match")
        if query == repositories._GET_TEAM_MAPPING:
            return self._get_mapping(params, "team")
        if query == repositories._INSERT_MATCH_MAPPING:
            return self._insert_mapping(params, "match")
        if query == repositories._INSERT_TEAM_MAPPING:
            return self._insert_mapping(params, "team")
        if query == repositories._GET_MAPPED_MATCH:
            source, kind, source_id = cast(tuple[str, str, str], params)
            assert kind == "match", "the join query was asked for another kind"
            mapped_id = self.mappings.get((source, kind, source_id))
            if mapped_id is None:
                return []
            return [{"id": mapped_id, "kickoff": self.matches[mapped_id].kickoff}]
        if query == repositories._FIND_MATCH_ID_BY_NATURAL_KEY:
            league_id, home_id, away_id, kickoff = cast(tuple[str, str, str, datetime], params)
            assert kickoff.tzinfo is not None, "a naive kickoff reached the database"
            wanted = StoredMatch(league_id, home_id, away_id, kickoff)
            for match_id, stored in self.matches.items():
                if stored == wanted:
                    return [{"id": match_id}]
            return []
        raise AssertionError(f"the fake connection got an SQL text it does not know: {query!r}")

    def _get_mapping(self, params: object, expected_kind: str) -> list[dict[str, Any]]:
        source, kind, source_id = cast(tuple[str, str, str], params)
        assert kind == expected_kind, "the query was asked for another kind than its own"
        if self.vanish_on_lookup:
            self.mappings.pop((source, kind, source_id), None)
        found = self.mappings.get((source, kind, source_id))
        return [] if found is None else [{"internal_id": found}]

    def _insert_mapping(self, params: object, expected_kind: str) -> list[dict[str, Any]]:
        source, kind, source_id, internal_id = cast(tuple[str, str, str, str], params)
        assert kind == expected_kind, "the insert was asked for another kind than its own"
        # The real table would reject an unknown internal id with a foreign key error. The code
        # must never get here with one, so the fake fails loudly instead of copying that.
        known = self.matches if kind == "match" else self.teams
        assert internal_id in known, "an insert reached the database with an unknown internal id"
        if (source, kind, source_id) in self.mappings:
            return []
        self.mappings[(source, kind, source_id)] = internal_id
        return [{"source_id": source_id}]

    @staticmethod
    def _check_bound(query: str, params: object) -> None:
        assert params is None or isinstance(params, tuple | dict), "parameters must be bound"
        placeholders = query.count("%s") + len(re.findall(r"%\(\w+\)s", query))
        assert placeholders == (0 if params is None else len(params)), "placeholders != parameters"


def as_connection(fake: FakeMappingConnection) -> Connection:
    return cast(Connection, fake)
