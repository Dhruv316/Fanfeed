"""An in-memory `FixtureStore` for the save step tests (A08b part 1). It lives under tests/.

It keeps MADE UP matches, mappings and `updated_at` values in dictionaries. It is also the
`MatchLookup` of the normalizer (it answers from the same dictionaries), so a test can normalize
and save against one consistent made-up database. It records every call (`calls`), counts the
rows it wrote (`write_rows`) and the queries a real database would have run (`queries`: a step on
an empty list is no query). `reject_all_writes` makes any write of rows fail, `fail_on` makes one
named write fail. A transaction restores the dictionaries when its block raises, as a rollback
does. It proves nothing about PostgreSQL (the integration tests do that).
"""

import copy
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime

from fanfeed.db.repositories import MatchContentUpdate, NaturalKey, StoredMatchState
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import DatabaseQueryError
from fanfeed.domain.models import Match
from fanfeed.normalize.lookup import MappedMatch, MatchNaturalKey
from fanfeed.pipeline.save_fixtures import StoredState


class InMemoryFixtureStore:
    def __init__(self) -> None:
        self.matches: dict[str, StoredMatchState] = {}
        self.updated_at: dict[str, datetime] = {}
        self.mappings: dict[str, str] = {}
        self.calls: list[str] = []
        self.queries = 0
        self.write_rows = 0
        self.transactions = 0
        self.reject_all_writes = False
        self.fail_on: str | None = None

    # ---- helpers for the test --------------------------------------------------------------

    def put_match(
        self, state: StoredMatchState, updated_at: datetime, source_match_id: str | None = None
    ) -> None:
        self.matches[state.id] = state
        self.updated_at[state.id] = updated_at
        if source_match_id is not None:
            self.mappings[source_match_id] = state.id

    def snapshot(self) -> tuple[object, ...]:
        return copy.deepcopy((self.matches, self.updated_at, self.mappings))

    # ---- the MatchLookup of the normalizer -------------------------------------------------

    async def find_mapped_match(self, source: Source, source_match_id: str) -> MappedMatch | None:
        match_id = self.mappings.get(source_match_id)
        if match_id is None:
            return None
        return MappedMatch(match_id, self.matches[match_id].kickoff)

    async def find_match_by_natural_key(self, key: MatchNaturalKey) -> str | None:
        wanted = (key.league_id, key.home_team_id, key.away_team_id, key.kickoff)
        for match_id, state in self.matches.items():
            if state.natural_key == wanted:
                return match_id
        return None

    # ---- the FixtureStore ------------------------------------------------------------------

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        self.transactions += 1
        before = copy.deepcopy((self.matches, self.updated_at, self.mappings))
        try:
            yield
        except BaseException:
            self.matches, self.updated_at, self.mappings = before
            raise

    async def read_state(
        self, source: Source, source_match_ids: Sequence[str], keys: Sequence[NaturalKey]
    ) -> StoredState:
        self.calls.append("read_state")
        by_mapping: dict[str, StoredMatchState] = {}
        if source_match_ids:
            self.queries += 1
            for source_id in source_match_ids:
                match_id = self.mappings.get(source_id)
                if match_id is not None:
                    by_mapping[source_id] = self.matches[match_id]
        by_key: dict[NaturalKey, StoredMatchState] = {}
        if keys:
            self.queries += 1
            wanted = set(keys)
            for state in self.matches.values():
                if state.natural_key in wanted:
                    by_key[state.natural_key] = state
        return StoredState(by_mapping=by_mapping, by_key=by_key)

    def _write(self, name: str, rows: int) -> None:
        self.calls.append(name)
        if rows == 0:
            return
        self.queries += 1
        if self.reject_all_writes or self.fail_on == name:
            raise DatabaseQueryError(f"made-up failure of {name}")

    async def insert_matches(self, matches: Sequence[Match]) -> int:
        self._write("insert_matches", len(matches))
        for match in matches:
            assert match.id not in self.matches, "the fake got an id that already exists"
            state = StoredMatchState(
                id=match.id,
                league_id=match.league_id,
                home_team_id=match.home_team_id,
                away_team_id=match.away_team_id,
                kickoff=match.kickoff,
                status=match.status,
                home_score=match.home_score,
                away_score=match.away_score,
            )
            assert all(other.natural_key != state.natural_key for other in self.matches.values()), (
                "the fake got a natural key that already exists"
            )
            self.matches[match.id] = state
            self.updated_at[match.id] = match.updated_at
        self.write_rows += len(matches)
        return len(matches)

    async def update_matches(self, updates: Sequence[MatchContentUpdate]) -> int:
        self._write("update_matches", len(updates))
        changed = 0
        for update in updates:
            old = self.matches[update.match_id]
            # The live data guard of the real SQL (A12 step 1): status and scores come from the
            # update only while the stored status is not_started.
            if old.status is MatchStatus.NOT_STARTED:
                new = replace(
                    old,
                    kickoff=update.kickoff,
                    status=update.status,
                    home_score=update.home_score,
                    away_score=update.away_score,
                )
            else:
                new = replace(old, kickoff=update.kickoff)
            if new == old:
                continue
            assert all(
                other.natural_key != new.natural_key
                for other_id, other in self.matches.items()
                if other_id != update.match_id
            ), "the fake got an update that breaks the natural key"
            self.matches[update.match_id] = new
            self.updated_at[update.match_id] = update.updated_at
            changed += 1
        self.write_rows += changed
        return changed

    async def add_mappings(self, source: Source, links: Sequence[tuple[str, str]]) -> int:
        self._write("add_mappings", len(links))
        added = 0
        for source_id, match_id in links:
            assert match_id in self.matches, "the fake got a mapping to an unknown match"
            if source_id in self.mappings:
                continue
            self.mappings[source_id] = match_id
            added += 1
        self.write_rows += added
        return added
