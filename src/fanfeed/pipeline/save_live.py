"""The live save step (A12 step 1): A11 decisions in, `matches` rows out.

TWO SMALL PARTS, no decision of its own. The rules are `decide_live_update` (A11, pure); this
module only reads what the rules need and writes what they decided.
- `read_live_inputs`: the id map (source match id to internal id, the EXISTING batch mapping
  lookup) and the stored live fields of the mapped matches. 2 queries, whatever the number of
  matches (0 for an empty list).
- `save_live_decisions`: takes the decisions of one poll and writes the `apply` ones in ONE
  statement inside one transaction, through `update_live_fields` (see `db/live_matches.py`):
  only the listed columns, only when the row really differs, `updated_at` only on a real change,
  never kickoff, teams or league, never a delete.

QUERIES PER LIVE POLL: at most 3, a constant. 1 mapping lookup + 1 live read + 1 update. The
update is skipped when no decision applies, and the reads are skipped when the feed has no record.

NON-APPLY DECISIONS ARE IGNORED, WITH A COUNT (decision documented and tested). The caller can
hand over the whole `decisions` tuple of `decide_live_update`; `hold`, `reject`, `skip` and
`no_change` decisions are counted in `ignored` and never written, even if one carries changes (a
hold carries `pending`, not `changes`). A wrong `apply` is an error, not an ignore: an `apply`
without an internal match id, or two `apply` decisions for the same match, raise `ValueError`
before any query.

THE MINUTE. The step writes a minute and an added time when a decision carries them, and leaves
the minute columns untouched when it does not. It never invents one (A12 decision: the minute
stays an open item, `parse_live_states` gives none).

RESTART-SAFE. No state is kept here. Repeating the same decisions writes nothing.
"""

import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from fanfeed.db.live_matches import LiveRowUpdate
from fanfeed.domain.enums import Source
from fanfeed.validate.live_update_types import LiveAction, LiveDecision, StoredLiveState

QUERIES_PER_LIVE_POLL = 3  # mapping + live read + update: the most one poll ever makes


class LiveStore(Protocol):
    """The database side of the live save step. The real one is `fanfeed.db.live_store`."""

    def transaction(self) -> AbstractAsyncContextManager[None]:
        """One transaction: commit when the block ends, roll back on any error."""
        ...

    async def read_id_map(self, source: Source, source_match_ids: Sequence[str]) -> dict[str, str]:
        """Source match id to internal match id (only mapped ids). One query. Reads only."""
        ...

    async def read_live_states(
        self, match_ids: Sequence[str], *, include_live: bool = False
    ) -> dict[str, StoredLiveState]:
        """The stored live fields of the internal ids that exist. One query. Reads only.

        With `include_live` the same query also returns every stored live or half-time match.
        """
        ...

    async def apply_live_updates(self, updates: Sequence[LiveRowUpdate]) -> int:
        """Write the updates in one statement. Returns the rows really written."""
        ...


@dataclass(frozen=True, slots=True)
class LiveInputs:
    """What `decide_live_update` needs from the database: the id map and the stored states."""

    id_map: Mapping[str, str]
    stored: Mapping[str, StoredLiveState]


@dataclass(frozen=True, slots=True)
class LiveSaveReport:
    """The result of one save. Counts only: no secret and no text from a source.

    `received` = `applied` + `ignored`. `applied` decisions are `updated` (written) plus
    `unchanged` (the row already held the values, or the decision listed no change).
    """

    received: int
    ignored: int
    applied: int
    updated: int
    unchanged: int
    elapsed_seconds: float


def _check_aware(now: datetime) -> None:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")


async def read_live_inputs(
    store: LiveStore,
    source: Source,
    source_match_ids: Sequence[str],
    *,
    include_live: bool = False,
) -> LiveInputs:
    """Read the id map and the stored live fields of the mapped matches (2 queries at most).

    Reads only; call it inside the store's transaction when the read and the write must see the
    same data. Source ids without a mapping are simply absent from the map (A11 skips them).

    `include_live` (A12 step 2, used by the live handler) makes the live read also return every
    stored live or half-time match, so the rules can see a live match that the feed does not
    list. It is the same ONE query, but it runs even when no source id is mapped.
    """
    unique_ids = sorted(set(source_match_ids))
    id_map = await store.read_id_map(source, unique_ids) if unique_ids else {}
    internal_ids = sorted(set(id_map.values()))
    if internal_ids or include_live:
        stored = await store.read_live_states(internal_ids, include_live=include_live)
    else:
        stored = {}
    return LiveInputs(id_map=id_map, stored=stored)


def plan_live_updates(
    decisions: Sequence[LiveDecision], *, source: Source, now: datetime
) -> tuple[list[LiveRowUpdate], int, int]:
    """Pure: the row updates of the `apply` decisions, the ignored count, the empty-apply count."""
    _check_aware(now)
    now_utc = now.astimezone(UTC)
    updates: list[LiveRowUpdate] = []
    seen: set[str] = set()
    ignored = 0
    empty = 0
    for decision in decisions:
        if decision.action is not LiveAction.APPLY:
            ignored += 1
            continue
        if decision.match_id is None:
            raise ValueError("an apply decision has no internal match id")
        if decision.match_id in seen:
            raise ValueError("two apply decisions target the same match")
        seen.add(decision.match_id)
        if not decision.changes:
            empty += 1
            continue
        updates.append(
            LiveRowUpdate(
                match_id=decision.match_id,
                changes=decision.changes,
                source=source,
                updated_at=now_utc,
            )
        )
    return updates, ignored, empty


async def save_live_decisions(
    store: LiveStore,
    decisions: Sequence[LiveDecision],
    *,
    source: Source,
    now: datetime,
    timer: Callable[[], float] = time.monotonic,
) -> LiveSaveReport:
    """Write the `apply` decisions of one poll. At most ONE query, in ONE transaction.

    `source` is the source of the records (written with a real change); `now` is the
    `updated_at` of every row that really changes. On any failure the transaction rolls back and
    the error is raised unchanged. No `apply` decision means no query and no transaction.
    """
    started = timer()
    updates, ignored, empty = plan_live_updates(decisions, source=source, now=now)
    updated = 0
    if updates:
        async with store.transaction():
            updated = await store.apply_live_updates(updates)
    applied = len(updates) + empty
    return LiveSaveReport(
        received=len(decisions),
        ignored=ignored,
        applied=applied,
        updated=updated,
        unchanged=applied - updated,
        elapsed_seconds=timer() - started,
    )
