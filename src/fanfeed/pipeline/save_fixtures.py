"""The fixtures save step (A08b part 1): normalized fixtures of ONE league in, `matches` rows out.

TWO LAYERS.
- DECIDE (`decide_save`): a plain function. From the normalization result and the rows that were
  already read from the database (`StoredState`: the matches of the batch's source ids and of the
  batch's natural keys) it returns a `SavePlan`. It reads nothing, writes nothing, never fails
  because of a database, and changes none of its inputs.
- APPLY (`apply_plan`): executes a plan through a `FixtureStore`, in this order: insert the new
  matches, update the changed matches, add the mappings (a mapping needs its match first).
`save_fixtures` runs read, decide and apply inside ONE transaction of the store and measures the
time with an injected timer. It returns a `SaveReport`.

THE RULES (each one is tested):
1. HELD items of the normalizer (an ERROR flag, A08a) are never written. They are returned in the
   report with their flag codes and the raw team names.
2. A NEW match (no mapping and no natural key match in the database): the match and its mapping
   (source, kind `match`, source match id) are written together, in the one transaction.
3. A match found by MAPPING: the match is updated only when its content really differs: kickoff
   (this is how `kickoff_changed` takes effect), status or score. Otherwise nothing is written,
   and `updated_at` does not move (A04: it means "last content change").
4. A match found by NATURAL KEY and without a mapping: the mapping is added. The match itself is
   updated only if its content differs (the kickoff is equal by definition).
5. A kickoff change that would give the match the natural key of ANOTHER stored match is a
   `MatchKeyConflictError` for that fixture only: the fixture is HELD (reason `key_conflict`) and
   nothing is overwritten. Two more holds of the same kind, also for that fixture only:
   `identity_mismatch` (the mapped match has other teams or another league than the fixture, which
   is never overwritten) and `match_targeted_twice` (an earlier fixture of the batch already
   resolved to the same stored match).
6. A fixture without a score never erases a stored score: the fixtures list simply has none. The
   minute and the added time of a stored match are never touched (a fixtures list has none).
   A12 step 1: status and scores of an existing match change ONLY while its stored status is
   `not_started` (a postponed or cancelled mark of a not-started match and its kickoff change
   still work). Once the match has left `not_started` the live pipeline owns status, minute and
   scores; only the kickoff of such a match can still change (`_desired_update`).
7. BATCHING: the database is read with 2 queries and written with at most 3 per league, whatever
   the number of fixtures (an empty step makes no query). Details in docs/BUILD_LOG.md.
8. ONE LEAGUE = ONE TRANSACTION. If any step fails, nothing of that league stays written. The
   function takes one league's result, so rows of other leagues are never read or changed.
9. A fixture that is missing from a LATER response is NOT deleted and NOT changed (known limit):
   this step only sees what the current response contains.
10. The same input saved twice gives zero inserts, zero updates, zero mappings added and no write.

THE REPORT is a plain object: counts, the held items (source match id, flag codes or reason, and
team text) and the elapsed seconds. It holds no database URL, no secret and no page text.

INTERNAL MATCH IDS come from the injected `new_id` (default: a random UUID as 32 hex characters).
`now` is the `updated_at` of every row that is inserted or really changed.
"""

import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol

from fanfeed.db.repositories import (
    MatchContentUpdate,
    MatchKeyConflictError,
    NaturalKey,
    StoredMatchState,
)
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import DatabaseQueryError
from fanfeed.domain.models import Match
from fanfeed.normalize.fixtures import NormalizedFixtures
from fanfeed.pipeline.fixture_model import FixtureToSave, HeldFixture


def new_internal_match_id() -> str:
    """A fresh internal match id: a random UUID without dashes (the default `new_id`)."""
    return uuid.uuid4().hex


@dataclass(frozen=True, slots=True)
class StoredState:
    """What the database held for the batch: matches by source match id and by natural key."""

    by_mapping: Mapping[str, StoredMatchState]
    by_key: Mapping[NaturalKey, StoredMatchState]


class FixtureStore(Protocol):
    """The database side of the save step. The real one is `fanfeed.db.fixture_store`."""

    def transaction(self) -> AbstractAsyncContextManager[None]:
        """One transaction: commit when the block ends, roll back on any error."""
        ...

    async def read_state(
        self, source: Source, source_match_ids: Sequence[str], keys: Sequence[NaturalKey]
    ) -> StoredState:
        """Read the stored matches of the batch. Writes nothing."""
        ...

    async def insert_matches(self, matches: Sequence[Match]) -> int: ...

    async def update_matches(self, updates: Sequence[MatchContentUpdate]) -> int: ...

    async def add_mappings(self, source: Source, links: Sequence[tuple[str, str]]) -> int: ...


class HoldReason(StrEnum):
    """Why a fixture was not saved."""

    FLAGS = "flags"
    KEY_CONFLICT = "key_conflict"
    IDENTITY_MISMATCH = "identity_mismatch"
    MATCH_TARGETED_TWICE = "match_targeted_twice"


@dataclass(frozen=True, slots=True)
class HeldEntry:
    """A fixture that was not saved. Only safe text: ids, codes, team names, a fixed sentence.

    For a hold by flags the team text is the raw team names of the source (what the owner sees in
    the held list). For a hold of this step it is the internal team ids, because the names are no
    longer known here. `detail` is the fixed text of the error or empty for a hold by flags.
    """

    source_match_id: str
    home_team: str
    away_team: str
    reason: HoldReason
    flag_codes: tuple[str, ...] = ()
    detail: str = ""


@dataclass(frozen=True, slots=True)
class PlannedInsert:
    """A new match and the source match id that gets linked to it."""

    match: Match
    source_match_id: str


@dataclass(frozen=True, slots=True)
class SavePlan:
    """What the apply layer will do. `unchanged` counts fixtures that need no match write."""

    source: Source
    league_id: str
    inserts: tuple[PlannedInsert, ...]
    updates: tuple[MatchContentUpdate, ...]
    mappings: tuple[tuple[str, str], ...]
    unchanged: int
    held: tuple[HeldEntry, ...]
    warning_flags: int


@dataclass(frozen=True, slots=True)
class SaveReport:
    """The result of one league's save. A plain object: no secret and no body text in it."""

    source: Source
    league_id: str
    inserted: int
    updated: int
    unchanged: int
    mappings_added: int
    held: tuple[HeldEntry, ...]
    warning_flags: int
    elapsed_seconds: float

    @property
    def written(self) -> bool:
        """True when any row was written."""
        return bool(self.inserted or self.updated or self.mappings_added)


def _key_of(fixture: FixtureToSave) -> NaturalKey:
    return (fixture.league_id, fixture.home_team_id, fixture.away_team_id, fixture.kickoff)


def _held_by_flags(held: HeldFixture) -> HeldEntry:
    home, away = held.raw_team_names
    codes = tuple(flag.code.value for flag in held.flags if flag.holds)
    return HeldEntry(held.source_match_id, home, away, HoldReason.FLAGS, flag_codes=codes)


def _held_by_save(fixture: FixtureToSave, reason: HoldReason, detail: str) -> HeldEntry:
    return HeldEntry(
        fixture.source_match_id,
        fixture.home_team_id,
        fixture.away_team_id,
        reason,
        detail=detail,
    )


def _desired_update(
    fixture: FixtureToSave, stored: StoredMatchState, now: datetime
) -> MatchContentUpdate | None:
    """The update that brings the stored match to the fixture's content, or None if equal.

    LIVE DATA GUARD (A12 step 1). Status and scores come from the fixture ONLY while the stored
    status is `not_started`. Once a match has left `not_started` the live pipeline owns status,
    minute and scores: a fixtures page can be stale or carry no score for a match that has
    started, and it must never undo live data. Then only the kickoff can change, and the update
    carries the STORED status and scores (so it changes nothing else). The SQL of
    `update_match_contents` repeats the guard against a race with the live pipeline.
    """
    owned_by_live = stored.status is not MatchStatus.NOT_STARTED
    if owned_by_live:
        status = stored.status
        home_score = stored.home_score
        away_score = stored.away_score
    else:
        status = fixture.status
        home_score = fixture.home_score if fixture.home_score is not None else stored.home_score
        away_score = fixture.away_score if fixture.away_score is not None else stored.away_score
    same = (
        stored.kickoff == fixture.kickoff
        and stored.status is status
        and stored.home_score == home_score
        and stored.away_score == away_score
    )
    if same:
        return None
    return MatchContentUpdate(
        match_id=stored.id,
        kickoff=fixture.kickoff,
        status=status,
        home_score=home_score,
        away_score=away_score,
        source=fixture.source,
        updated_at=now,
    )


def _same_identity(fixture: FixtureToSave, stored: StoredMatchState) -> bool:
    return (
        stored.league_id == fixture.league_id
        and stored.home_team_id == fixture.home_team_id
        and stored.away_team_id == fixture.away_team_id
    )


def _check_aware(now: datetime) -> None:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")


def batch_keys(normalized: NormalizedFixtures) -> tuple[list[str], list[NaturalKey]]:
    """The source match ids and the natural keys to read for a batch (what `read_state` needs)."""
    ids = [fixture.source_match_id for fixture in normalized.to_save]
    keys = [_key_of(fixture) for fixture in normalized.to_save]
    return ids, keys


def decide_save(
    normalized: NormalizedFixtures,
    state: StoredState,
    *,
    now: datetime,
    new_id: Callable[[], str] = new_internal_match_id,
) -> SavePlan:
    """DECIDE: the plan for one league. Pure: no database, no clock, no change to the inputs.

    The stored rows in `state` are the truth. The resolution that the normalizer wrote on each
    fixture is not trusted blindly, because the database may have moved since: a mapping that now
    exists is used, whatever the fixture says. `new_id` is only called for a new match.
    """
    _check_aware(now)
    held: list[HeldEntry] = [_held_by_flags(item) for item in normalized.held]
    inserts: list[PlannedInsert] = []
    updates: list[MatchContentUpdate] = []
    mappings: list[tuple[str, str]] = []
    unchanged = 0
    targeted: set[str] = set()
    now_utc = now.astimezone(UTC)

    for fixture in normalized.to_save:
        key = _key_of(fixture)
        mapped = state.by_mapping.get(fixture.source_match_id)
        by_key = state.by_key.get(key)
        stored = mapped if mapped is not None else by_key

        if stored is None:
            match = Match(
                id=new_id(),
                league_id=fixture.league_id,
                kickoff=fixture.kickoff,
                home_team_id=fixture.home_team_id,
                away_team_id=fixture.away_team_id,
                status=fixture.status,
                home_score=fixture.home_score,
                away_score=fixture.away_score,
                source=fixture.source,
                updated_at=now_utc,
            )
            inserts.append(PlannedInsert(match, fixture.source_match_id))
            mappings.append((fixture.source_match_id, match.id))
            continue

        if mapped is not None and not _same_identity(fixture, mapped):
            detail = "the stored match of this source id has other teams or another league"
            held.append(_held_by_save(fixture, HoldReason.IDENTITY_MISMATCH, detail))
            continue
        if mapped is not None and by_key is not None and by_key.id != mapped.id:
            error = MatchKeyConflictError(mapped.id, by_key.id)
            held.append(_held_by_save(fixture, HoldReason.KEY_CONFLICT, str(error)))
            continue
        if stored.id in targeted:
            detail = "an earlier fixture of this batch already points to the same stored match"
            held.append(_held_by_save(fixture, HoldReason.MATCH_TARGETED_TWICE, detail))
            continue
        targeted.add(stored.id)

        update = _desired_update(fixture, stored, now_utc)
        if update is None:
            unchanged += 1
        else:
            updates.append(update)
        if mapped is None:
            mappings.append((fixture.source_match_id, stored.id))

    warnings = sum(1 for flag in normalized.flags if not flag.holds)
    return SavePlan(
        source=normalized.source,
        league_id=normalized.league_id,
        inserts=tuple(inserts),
        updates=tuple(updates),
        mappings=tuple(mappings),
        unchanged=unchanged,
        held=tuple(held),
        warning_flags=warnings,
    )


async def apply_plan(store: FixtureStore, plan: SavePlan) -> None:
    """APPLY: execute a plan. Call it inside the store's transaction (`save_fixtures` does).

    Each step makes at most one query and none for an empty step. If the database reports a
    different number of rows than the plan expected (another writer changed the data between the
    read and the write), a `DatabaseQueryError` is raised so the transaction rolls back: nothing
    is half saved, and running the step again is safe.
    """
    inserted = await store.insert_matches([item.match for item in plan.inserts])
    if inserted != len(plan.inserts):
        raise DatabaseQueryError("the matches changed while they were being saved; try again")
    updated = await store.update_matches(plan.updates)
    if updated != len(plan.updates):
        raise DatabaseQueryError("the matches changed while they were being saved; try again")
    linked = await store.add_mappings(plan.source, plan.mappings)
    if linked != len(plan.mappings):
        raise DatabaseQueryError("the mappings changed while they were being saved; try again")


async def save_fixtures(
    store: FixtureStore,
    normalized: NormalizedFixtures,
    *,
    now: datetime,
    new_id: Callable[[], str] = new_internal_match_id,
    timer: Callable[[], float] = time.monotonic,
) -> SaveReport:
    """Save one league's normalized fixtures. Read, decide and apply in ONE transaction.

    On any failure the transaction rolls back (nothing of this league stays written) and the
    error is raised unchanged. `timer` is injected so a test needs no real clock.
    """
    _check_aware(now)
    started = timer()
    source_ids, keys = batch_keys(normalized)
    async with store.transaction():
        state = await store.read_state(normalized.source, source_ids, keys)
        plan = decide_save(normalized, state, now=now, new_id=new_id)
        await apply_plan(store, plan)
    return SaveReport(
        source=plan.source,
        league_id=plan.league_id,
        inserted=len(plan.inserts),
        updated=len(plan.updates),
        unchanged=plan.unchanged,
        mappings_added=len(plan.mappings),
        held=plan.held,
        warning_flags=plan.warning_flags,
        elapsed_seconds=timer() - started,
    )
