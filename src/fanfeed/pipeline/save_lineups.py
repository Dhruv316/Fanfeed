"""The lineups save step (A14a): lineup decisions in, `match_lineups` writes out.

TWO SMALL PARTS, no decision of its own. The rules are `decide_lineup_update` (pure); this module
only reads what the rules need and writes what they decided. It is the lineup twin of
`save_events.py` (A14c) and follows its conventions.
- `read_stored_lineups`: the stored entries of ONE match and ONE source as the rules'
  `StoredLineupEntry` objects, with the repository's batch read (ONE query).
- `save_lineup_decisions`: the decisions of ONE source and ONE match, converted into repository
  writes and applied in ONE repository batch (one transaction, at most three statements).

So the three lines of a poll are: `stored = await read_stored_lineups(...)`, then
`result = decide_lineup_update(...)`, then `report = await save_lineup_decisions(...)`.

HOW A DECISION BECOMES A WRITE (`plan_lineup_writes`, pure):
- `insert`  -> `LineupInsert`: all the fields of the decision, the source, the match id and the key.
- `update`  -> `LineupUpdate`: exactly the changed fields. The key, the team, the match and the
               source are never in the list of columns.
- `remove`  -> `LineupRemoval`: the confirmed removal (the rules decide it only before kickoff).
- `hold` and `no_change` are NEVER written; they are counted (a hold with its flag codes).
- An `update` that carries no changed field (the decision type forbids it, so only a hand-made
  object can) writes nothing and is counted as a skipped no-op.

BEFORE ANY WRITE. Every team id a decision carries must be one of the two teams of the
`LineupMatchContext`; otherwise `LineupSaveError` is raised and nothing is written.

ONE SOURCE PER CALL. The writes carry the given source and the repository finds rows by match,
team, key and source, so a call never touches the rows of another source.

NOT FOUND. An update or removal whose row no longer exists (a race) is counted by the repository
as `not_found`; it is reported and skipped, never invented.

THE CLOCK. `now` (timezone-aware) is `updated_at` of an insert or update; the repository writes
it only on a real change.

THE REPORT holds counts, flag codes, the availability and the elapsed time: no key, no player or
team name, no URL, no body text.
"""

import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from fanfeed.db.match_lineups import (
    LineupApplyCounts,
    LineupColumn,
    LineupColumnChange,
    LineupInsert,
    LineupRemoval,
    LineupUpdate,
    LineupWrite,
    StoredLineupRow,
)
from fanfeed.domain.enums import LineupRole, Source
from fanfeed.domain.errors import FanFeedError
from fanfeed.sources.parsing import LineupAvailability
from fanfeed.validate.lineup_update_flags import LineupFlagCode
from fanfeed.validate.lineup_update_types import (
    LineupAction,
    LineupDecision,
    LineupField,
    LineupMatchContext,
    LineupUpdateResult,
    StoredLineupEntry,
)

# The most queries one read plus one save ever make: 1 read + at most 3 statements of ONE batch.
READ_QUERIES = 1
MAX_WRITE_STATEMENTS = 3


class LineupSaveError(FanFeedError):
    """The decisions cannot be saved. Raised BEFORE any write. The message never holds a name."""


class LineupStore(Protocol):
    """The database side of the lineup save step. The real one is `fanfeed.db.lineup_store`."""

    async def read_lineups(
        self, source: Source, match_ids: Sequence[str]
    ) -> dict[str, tuple[StoredLineupRow, ...]]:
        """The stored entries of ONE source, keyed by internal match id. One query. Reads only."""
        ...

    async def apply_writes(self, writes: Sequence[LineupWrite]) -> LineupApplyCounts:
        """Apply the writes as ONE batch (one transaction). Returns what was really written."""
        ...


@dataclass(frozen=True, slots=True)
class LineupSaveReport:
    """The result of one save. Counts and flag codes only.

    `received` is the number of decisions. Every decision is counted exactly once:
    `received` = `inserted` + `updated` + `removed` + `unchanged` + `not_found` + `no_change`
    + `held` + `skipped_noop`.
    - `inserted`, `updated`, `removed`: rows really written or taken away.
    - `unchanged`: writes whose row was found (or, for an insert, already stored) and did not
      differ. `not_found`: writes whose row no longer exists (a race).
    - `no_change`: decisions that need no write. `held`: removals kept back (NOT written);
      `held_flags` lists each flag code of the holds with how many holds carry it (sorted by code).
    - `skipped_noop`: updates without a changed field.
    """

    received: int
    inserted: int
    updated: int
    removed: int
    unchanged: int
    not_found: int
    no_change: int
    held: int
    held_flags: tuple[tuple[LineupFlagCode, int], ...]
    skipped_noop: int
    availability: LineupAvailability
    elapsed_seconds: float

    def __post_init__(self) -> None:
        counted = (
            self.inserted
            + self.updated
            + self.removed
            + self.unchanged
            + self.not_found
            + self.no_change
            + self.held
            + self.skipped_noop
        )
        if counted != self.received:
            raise ValueError("every decision must be counted exactly once")

    @property
    def written(self) -> int:
        """Rows really written or removed (each may become one Realtime message)."""
        return self.inserted + self.updated + self.removed


@dataclass(frozen=True, slots=True)
class LineupPlan:
    """What `plan_lineup_writes` found: the writes and how the other decisions are counted."""

    writes: tuple[LineupWrite, ...]
    no_change: int
    held: int
    held_flags: tuple[tuple[LineupFlagCode, int], ...]
    skipped_noop: int


def _check_aware(now: datetime) -> None:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")


def stored_lineup_of(row: StoredLineupRow) -> StoredLineupEntry:
    """The rules' view of a stored row (the row id is not needed)."""
    return StoredLineupEntry(
        team_id=row.team_id,
        lineup_key=row.lineup_key,
        player_name=row.player_name,
        role=row.role,
        source=row.source,
        shirt_number=row.shirt_number,
        position=row.position,
        source_player_id=row.source_player_id,
    )


async def read_stored_lineups(
    store: LineupStore, source: Source, context: LineupMatchContext
) -> tuple[StoredLineupEntry, ...]:
    """The stored entries of this match and source, in the app's order. ONE query. Reads only."""
    found = await store.read_lineups(source, [context.match_id])
    return tuple(stored_lineup_of(row) for row in found.get(context.match_id, ()))


def _text(value: object, field: LineupField) -> str | None:
    if value is None:
        return None
    if isinstance(value, str) and not isinstance(value, LineupRole):
        return value
    raise LineupSaveError(f"the value of {field.value} is not text")


def _number(value: object, field: LineupField) -> int | None:
    if value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    raise LineupSaveError(f"the value of {field.value} is not a whole number")


def _insert_of(
    decision: LineupDecision, context: LineupMatchContext, source: Source, now: datetime
) -> LineupInsert:
    values = {change.field: change.value for change in decision.changes}
    name = _text(values.get(LineupField.PLAYER_NAME), LineupField.PLAYER_NAME)
    role = values.get(LineupField.ROLE)
    if name is None or not isinstance(role, LineupRole):
        raise LineupSaveError("an insert decision lacks its player name or its role")
    return LineupInsert(
        match_id=context.match_id,
        team_id=decision.team_id,
        lineup_key=decision.lineup_key,
        player_name=name,
        role=role,
        source=source,
        updated_at=now,
        shirt_number=_number(values.get(LineupField.SHIRT_NUMBER), LineupField.SHIRT_NUMBER),
        position=_text(values.get(LineupField.POSITION), LineupField.POSITION),
        source_player_id=_text(
            values.get(LineupField.SOURCE_PLAYER_ID), LineupField.SOURCE_PLAYER_ID
        ),
    )


def _update_of(
    decision: LineupDecision, context: LineupMatchContext, source: Source, now: datetime
) -> LineupUpdate:
    return LineupUpdate(
        match_id=context.match_id,
        team_id=decision.team_id,
        lineup_key=decision.lineup_key,
        source=source,
        changes=tuple(
            LineupColumnChange(LineupColumn(change.field.value), change.value)
            for change in decision.changes
        ),
        updated_at=now,
    )


def _check_teams(decisions: Sequence[LineupDecision], context: LineupMatchContext) -> None:
    """Every decision must name a team of the match (nothing is written otherwise)."""
    teams = set(context.team_ids)
    for decision in decisions:
        if decision.team_id not in teams:
            raise LineupSaveError(
                "a decision names a team that is neither the home nor the away team of the "
                "match; nothing was written"
            )


def plan_lineup_writes(
    decisions: Sequence[LineupDecision],
    *,
    context: LineupMatchContext,
    source: Source,
    now: datetime,
) -> LineupPlan:
    """Pure: the repository writes of the decisions, and the counts of those that write nothing.

    Raises `LineupSaveError` for a team that is not in the match, and `ValueError` for a naive
    `now`. The writes come in the order of the decisions.
    """
    _check_aware(now)
    _check_teams(decisions, context)
    at = now.astimezone(UTC)
    writes: list[LineupWrite] = []
    no_change = 0
    skipped = 0
    held = 0
    flag_counts: Counter[LineupFlagCode] = Counter()
    for decision in decisions:
        action = decision.action
        if action is LineupAction.INSERT:
            writes.append(_insert_of(decision, context, source, at))
        elif action is LineupAction.UPDATE:
            if not decision.changes:
                skipped += 1
            else:
                writes.append(_update_of(decision, context, source, at))
        elif action is LineupAction.REMOVE:
            writes.append(
                LineupRemoval(context.match_id, decision.team_id, decision.lineup_key, source)
            )
        elif action is LineupAction.HOLD:
            held += 1
            flag_counts.update(set(decision.flag_codes))
        else:
            no_change += 1
    held_flags = tuple(sorted(flag_counts.items(), key=lambda item: item[0].value))
    return LineupPlan(tuple(writes), no_change, held, held_flags, skipped)


async def save_lineup_decisions(
    store: LineupStore,
    result: LineupUpdateResult,
    *,
    context: LineupMatchContext,
    source: Source,
    now: datetime,
    timer: Callable[[], float] = time.monotonic,
) -> LineupSaveReport:
    """Write the decisions of ONE source and ONE match as ONE repository batch.

    Nothing is written when no decision writes (no query at all). On any failure the repository's
    transaction rolls back and its typed error is raised unchanged.
    """
    started = timer()
    plan = plan_lineup_writes(result.decisions, context=context, source=source, now=now)
    counts = await store.apply_writes(plan.writes) if plan.writes else LineupApplyCounts()
    return LineupSaveReport(
        received=len(result.decisions),
        inserted=counts.inserted,
        updated=counts.updated,
        removed=counts.removed,
        unchanged=counts.unchanged,
        not_found=counts.not_found,
        no_change=plan.no_change,
        held=plan.held,
        held_flags=plan.held_flags,
        skipped_noop=plan.skipped_noop,
        availability=result.availability,
        elapsed_seconds=timer() - started,
    )
