"""The events save step (A14c step 3): A14 decisions in, `match_events` writes out.

TWO SMALL PARTS, no decision of its own. The rules are `decide_event_updates` (A14, pure); this
module only reads what the rules need and writes what they decided. It is the event twin of
`save_live.py` (A12) and follows its conventions.
- `read_stored_events`: the stored events of ONE match and ONE source as the A14 `StoredEvent`
  objects, with the repository's batch read (ONE query).
- `save_event_decisions`: the decisions of ONE source and ONE match, converted into repository
  writes and applied in ONE repository batch (one transaction, at most four statements).

So the three lines of a poll are: `stored = await read_stored_events(...)`, then
`result = decide_event_updates(...)`, then `report = await save_event_decisions(...)`.

HOW A DECISION BECOMES A WRITE (`plan_event_writes`, pure):
- `insert`   -> `EventInsert`: every field of the decision, status `valid`, the source, the
                match id and the key. The source's own incident id comes from the optional
                `records` (the same list the rules were given); `raw_kind` stays empty, because
                no record holds one yet (open since A13).
- `update`   -> `EventUpdate`: exactly the changed fields, found by match, key and source. The key,
                the source and the match are never in the list of columns.
- `void`     -> `EventVoid`, `reinstate` -> `EventReinstate`, both at the time `now`.
- `hold` and `no_change` are NEVER written; they are counted (a hold with its flag codes).
- An `update` that carries no changed field (the decision type forbids it, so only a hand-made
  object can) writes nothing and is counted as a skipped no-op.

BEFORE ANY WRITE. Every team id a decision carries must be one of the two teams of the
`MatchContext`; otherwise `EventSaveError` is raised and nothing is written. The decisions of
`decide_event_updates` already hold the internal team id (the rules resolved the team name), so
this is a check that the save step never writes an event for a team that is not in the match.

ONE SOURCE PER CALL. The writes carry the given source and the repository finds rows by match,
key and source, so a call never touches the rows of another source (their keys differ anyway).

NOT FOUND. A void, reinstate or update whose row no longer exists (a race) is counted by the
repository as `not_found`; it is reported and skipped, never invented.

THE CLOCK. `now` (timezone-aware) is `updated_at` of an insert or update, and `voided_at` and
`updated_at` of a void; the repository writes it only on a real change.

THE REPORT holds counts, flag codes and the elapsed time: no key, no player or team name, no URL.
"""

import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from fanfeed.db.match_events import (
    EventApplyCounts,
    EventColumn,
    EventColumnChange,
    EventInsert,
    EventReinstate,
    EventUpdate,
    EventVoid,
    EventWrite,
    StoredEventRow,
)
from fanfeed.domain.enums import CardColour, EventType, Source
from fanfeed.domain.errors import FanFeedError
from fanfeed.sources.records import EventRecord
from fanfeed.validate.event_identity import event_dedupe_keys
from fanfeed.validate.event_update_flags import EventFlagCode
from fanfeed.validate.event_update_types import (
    EventAction,
    EventDecision,
    EventField,
    MatchContext,
    StoredEvent,
)

# The most queries one read plus one save ever make: 1 read + at most 4 statements of ONE batch.
READ_QUERIES = 1
MAX_WRITE_STATEMENTS = 4


class EventSaveError(FanFeedError):
    """The decisions cannot be saved. Raised BEFORE any write. The message never holds a name."""


class EventStore(Protocol):
    """The database side of the events save step. The real one is `fanfeed.db.event_store`."""

    async def read_events(
        self, source: Source, match_ids: Sequence[str]
    ) -> dict[str, tuple[StoredEventRow, ...]]:
        """The stored events of ONE source, keyed by internal match id. One query. Reads only."""
        ...

    async def apply_writes(self, writes: Sequence[EventWrite]) -> EventApplyCounts:
        """Apply the writes as ONE batch (one transaction). Returns what was really written."""
        ...


@dataclass(frozen=True, slots=True)
class EventSaveReport:
    """The result of one save. Counts and flag codes only.

    `received` is the number of decisions. Every decision is counted exactly once:
    `received` = `inserted` + `updated` + `voided` + `reinstated` + `unchanged` + `not_found`
    + `no_change` + `held` + `skipped_noop`.
    - `inserted`, `updated`, `voided`, `reinstated`: rows really written.
    - `unchanged`: writes whose row was found (or, for an insert, already stored) and did not
      differ. `not_found`: writes whose row no longer exists (a race).
    - `no_change`: decisions that need no write. `held`: decisions kept back; `held_flags` lists
      each flag code of the holds with how many holds carry it (sorted by code).
    - `skipped_noop`: updates without a changed field.
    """

    received: int
    inserted: int
    updated: int
    voided: int
    reinstated: int
    unchanged: int
    not_found: int
    no_change: int
    held: int
    held_flags: tuple[tuple[EventFlagCode, int], ...]
    skipped_noop: int
    elapsed_seconds: float

    def __post_init__(self) -> None:
        counted = (
            self.inserted
            + self.updated
            + self.voided
            + self.reinstated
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
        """Rows really written (each may become one Realtime message)."""
        return self.inserted + self.updated + self.voided + self.reinstated


@dataclass(frozen=True, slots=True)
class EventPlan:
    """What `plan_event_writes` found: the writes and how the other decisions are counted."""

    writes: tuple[EventWrite, ...]
    no_change: int
    held: int
    held_flags: tuple[tuple[EventFlagCode, int], ...]
    skipped_noop: int


def _check_aware(now: datetime) -> None:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")


def stored_event_of(row: StoredEventRow) -> StoredEvent:
    """The A14 view of a stored row (the id, the incident id and the raw kind are not needed)."""
    return StoredEvent(
        dedupe_key=row.dedupe_key,
        type=row.type,
        status=row.status,
        minute=row.minute,
        added_time=row.added_time,
        team_id=row.team_id,
        source=row.source,
        player_name=row.player_name,
        assist_player_name=row.assist_player_name,
        colour=row.colour,
        player_on_name=row.player_on_name,
        player_off_name=row.player_off_name,
    )


async def read_stored_events(
    store: EventStore, source: Source, context: MatchContext
) -> tuple[StoredEvent, ...]:
    """The stored events of this match and source (both statuses), in the app's order.

    ONE query. Reads only; the decision function needs exactly this as its `stored` argument.
    """
    found = await store.read_events(source, [context.match_id])
    return tuple(stored_event_of(row) for row in found.get(context.match_id, ()))


def _text(value: object, field: EventField) -> str | None:
    if value is None:
        return None
    if isinstance(value, str) and not isinstance(value, EventType | CardColour):
        return value
    raise EventSaveError(f"the value of {field.value} is not text")


def _number(value: object, field: EventField) -> int | None:
    if value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    raise EventSaveError(f"the value of {field.value} is not a whole number")


def _insert_of(
    decision: EventDecision,
    context: MatchContext,
    source: Source,
    now: datetime,
    incident_id: str | None,
) -> EventInsert:
    values = {change.field: change.value for change in decision.changes}
    kind = values.get(EventField.TYPE)
    minute = _number(values.get(EventField.MINUTE), EventField.MINUTE)
    team_id = _text(values.get(EventField.TEAM_ID), EventField.TEAM_ID)
    colour = values.get(EventField.COLOUR)
    if not isinstance(kind, EventType) or minute is None or team_id is None:
        raise EventSaveError("an insert decision lacks its kind, its minute or its team")
    if colour is not None and not isinstance(colour, CardColour):
        raise EventSaveError("the value of colour is not a card colour")
    return EventInsert(
        match_id=context.match_id,
        dedupe_key=decision.dedupe_key,
        type=kind,
        minute=minute,
        team_id=team_id,
        source=source,
        updated_at=now,
        added_time=_number(values.get(EventField.ADDED_TIME), EventField.ADDED_TIME),
        player_name=_text(values.get(EventField.PLAYER_NAME), EventField.PLAYER_NAME),
        assist_player_name=_text(
            values.get(EventField.ASSIST_PLAYER_NAME), EventField.ASSIST_PLAYER_NAME
        ),
        colour=colour,
        player_on_name=_text(values.get(EventField.PLAYER_ON_NAME), EventField.PLAYER_ON_NAME),
        player_off_name=_text(values.get(EventField.PLAYER_OFF_NAME), EventField.PLAYER_OFF_NAME),
        source_event_id=incident_id,
        raw_kind=None,
    )


def _update_of(
    decision: EventDecision, context: MatchContext, source: Source, now: datetime
) -> EventUpdate:
    return EventUpdate(
        match_id=context.match_id,
        dedupe_key=decision.dedupe_key,
        source=source,
        changes=tuple(
            EventColumnChange(EventColumn(change.field.value), change.value)
            for change in decision.changes
        ),
        updated_at=now,
    )


def _check_teams(decisions: Sequence[EventDecision], context: MatchContext) -> None:
    """Every team id in an insert or update must be a team of the match (nothing is written)."""
    teams = {context.home_team_id, context.away_team_id}
    for decision in decisions:
        if decision.action not in (EventAction.INSERT, EventAction.UPDATE):
            continue
        for change in decision.changes:
            if change.field is EventField.TEAM_ID and change.value not in teams:
                raise EventSaveError(
                    f"a {decision.action.value} decision names a team that is neither the home "
                    "nor the away team of the match; nothing was written"
                )


def _incident_ids(
    context: MatchContext, records: Sequence[EventRecord]
) -> Mapping[str, str | None]:
    if not records:
        return {}
    keys = event_dedupe_keys(context, records)
    return {key: record.source_event_id for key, record in zip(keys, records, strict=True)}


def plan_event_writes(
    decisions: Sequence[EventDecision],
    *,
    context: MatchContext,
    source: Source,
    now: datetime,
    records: Sequence[EventRecord] = (),
) -> EventPlan:
    """Pure: the repository writes of the decisions, and the counts of those that write nothing.

    Raises `EventSaveError` for a team that is not in the match, and `ValueError` for a naive
    `now`. The writes come in the order of the decisions.
    """
    _check_aware(now)
    _check_teams(decisions, context)
    at = now.astimezone(UTC)
    incident_ids = _incident_ids(context, records)
    writes: list[EventWrite] = []
    no_change = 0
    skipped = 0
    flag_counts: Counter[EventFlagCode] = Counter()
    held = 0
    for decision in decisions:
        action = decision.action
        if action is EventAction.INSERT:
            incident = incident_ids.get(decision.dedupe_key)
            writes.append(_insert_of(decision, context, source, at, incident))
        elif action is EventAction.UPDATE:
            if not decision.changes:
                skipped += 1
            else:
                writes.append(_update_of(decision, context, source, at))
        elif action is EventAction.VOID:
            writes.append(EventVoid(context.match_id, decision.dedupe_key, source, at))
        elif action is EventAction.REINSTATE:
            writes.append(EventReinstate(context.match_id, decision.dedupe_key, source, at))
        elif action is EventAction.HOLD:
            held += 1
            flag_counts.update(set(decision.flag_codes))
        else:
            no_change += 1
    held_flags = tuple(sorted(flag_counts.items(), key=lambda item: item[0].value))
    return EventPlan(tuple(writes), no_change, held, held_flags, skipped)


async def save_event_decisions(
    store: EventStore,
    decisions: Sequence[EventDecision],
    *,
    context: MatchContext,
    source: Source,
    now: datetime,
    records: Sequence[EventRecord] = (),
    timer: Callable[[], float] = time.monotonic,
) -> EventSaveReport:
    """Write the decisions of ONE source and ONE match as ONE repository batch.

    `records` is optional: the list the rules were given, used only to keep the source's own
    incident id of a new event. Nothing is written when no decision writes (no query at all).
    On any failure the repository's transaction rolls back and its typed error is raised unchanged.
    """
    started = timer()
    plan = plan_event_writes(decisions, context=context, source=source, now=now, records=records)
    counts = await store.apply_writes(plan.writes) if plan.writes else EventApplyCounts()
    return EventSaveReport(
        received=len(decisions),
        inserted=counts.inserted,
        updated=counts.updated,
        voided=counts.voided,
        reinstated=counts.reinstated,
        unchanged=counts.unchanged,
        not_found=counts.not_found,
        no_change=plan.no_change,
        held=plan.held,
        held_flags=plan.held_flags,
        skipped_noop=plan.skipped_noop,
        elapsed_seconds=timer() - started,
    )
