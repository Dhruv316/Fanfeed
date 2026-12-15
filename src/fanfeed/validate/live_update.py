"""`decide_live_update` (A11 step 1): what to do with each new live state record. PURE.

No network, no database, no clock (only the `now` parameter), no randomness, no scheduler. The
inputs are never changed. The same inputs give the same output.

PER RECORD, in this order (each flag is in `live_update_flags`, the status table in
`live_status_order`):
1. UNMAPPED: no internal match for the source match id, or no stored state for it: `skip`.
2. PENDING HOLD in the incoming `HoldState`: `hold` with the pending value unchanged and the flag
   `hold_pending`. TEMPORARY (step 1): confirming, clearing, restarting and expiring a hold is
   step 2. Nothing is written.
3. Otherwise the record is compared with the stored state field by field:
   - status: same, forward (accepted) or backwards / unknown (suspicious);
   - scores: a bigger increase than the setting, a decrease, a score before the start (suspicious);
   - minute, only when the record carries one: a regression beyond the tolerance, an impossible
     minute (suspicious); a live record without a minute gets the information flag
     `minute_unavailable`;
   - kickoff sanity: information flag `kickoff_suspect`.
   Any suspicious part makes ONE `hold` that carries all the flags; the hold entry is new in the
   returned `HoldState` (first poll, since `now`, source of the record). Held changes are never
   written. No suspicious part: `apply` with exactly the fields that differ, or `no_change`.

WHAT "DIFFERENT" MEANS.
- A field the record leaves empty is "no information", not a change: a score is never erased; a
  record without a minute leaves the stored minute and added time alone. A record WITH a minute
  also states the added time, so a missing added time is a real change then.
- The first score of a match whose stored score is empty is accepted without a jump check (the
  service may join a match in the middle); a score above `MAX_GOALS_PER_SIDE` is still a
  `score_jump`.
- A different source of the last update alone is not a change.

The confirming records of the other source are accepted and NOT used in this step.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Final

from fanfeed.config.live_update import LiveUpdateSettings
from fanfeed.domain.enums import MatchStatus
from fanfeed.sources.flashscore.events_checks import MAX_PLAUSIBLE_MINUTE
from fanfeed.sources.flashscore.live_state_checks import MAX_GOALS_PER_SIDE
from fanfeed.sources.records import LiveStateRecord
from fanfeed.validate.live_status_order import StatusMove, classify_status_move
from fanfeed.validate.live_update_flags import LiveFlag, LiveFlagCode
from fanfeed.validate.live_update_types import (
    FieldChange,
    HoldState,
    LiveAction,
    LiveDecision,
    LiveField,
    LiveUpdateCounts,
    LiveUpdateResult,
    PendingHold,
    StoredLiveState,
)

# PROPOSAL (not a setting): a live status this long BEFORE the kickoff is flagged. The scheduler
# opens its window 10 minutes before kickoff, so an hour is generous.
KICKOFF_FUTURE_BOUND: Final = timedelta(hours=1)

_LIVE_STATUSES: Final = frozenset({MatchStatus.LIVE, MatchStatus.HALF_TIME})


def _clock(minute: int, added_time: int | None) -> int:
    return minute + (added_time or 0)


def _changes(stored: StoredLiveState, record: LiveStateRecord) -> tuple[FieldChange, ...]:
    found: list[FieldChange] = []
    if record.status != stored.status:
        found.append(FieldChange(LiveField.STATUS, record.status))
    if record.minute is not None:
        if record.minute != stored.minute:
            found.append(FieldChange(LiveField.MINUTE, record.minute))
        if record.added_time != stored.added_time:
            found.append(FieldChange(LiveField.ADDED_TIME, record.added_time))
    if record.home_score is not None and record.away_score is not None:
        if record.home_score != stored.home_score:
            found.append(FieldChange(LiveField.HOME_SCORE, record.home_score))
        if record.away_score != stored.away_score:
            found.append(FieldChange(LiveField.AWAY_SCORE, record.away_score))
    return tuple(found)


def _status_flags(stored: StoredLiveState, record: LiveStateRecord) -> list[LiveFlagCode]:
    move = classify_status_move(stored.status, record.status)
    if move is StatusMove.BACKWARD:
        return [LiveFlagCode.STATUS_BACKWARDS]
    if move is StatusMove.UNKNOWN:
        return [LiveFlagCode.STATUS_UNKNOWN]
    return []


def _score_flags(
    stored: StoredLiveState, record: LiveStateRecord, settings: LiveUpdateSettings
) -> list[LiveFlagCode]:
    if record.home_score is None or record.away_score is None:
        return []
    found: list[LiveFlagCode] = []
    if record.status is MatchStatus.NOT_STARTED:
        found.append(LiveFlagCode.SCORE_BEFORE_START)
    sides = ((stored.home_score, record.home_score), (stored.away_score, record.away_score))
    too_big = any(new > MAX_GOALS_PER_SIDE for _, new in sides)
    jump = any(old is not None and new > old + settings.max_score_jump for old, new in sides)
    if too_big or jump:
        found.append(LiveFlagCode.SCORE_JUMP)
    if any(old is not None and new < old for old, new in sides):
        found.append(LiveFlagCode.SCORE_DECREASE)
    return found


def _minute_flags(
    stored: StoredLiveState, record: LiveStateRecord, settings: LiveUpdateSettings
) -> list[LiveFlagCode]:
    if record.minute is None:
        return []
    found: list[LiveFlagCode] = []
    clock = _clock(record.minute, record.added_time)
    if (
        stored.minute is not None
        and stored.status == record.status
        and clock < _clock(stored.minute, stored.added_time) - settings.minute_regress_tolerance
    ):
        found.append(LiveFlagCode.MINUTE_REGRESS)
    if clock > MAX_PLAUSIBLE_MINUTE:
        found.append(LiveFlagCode.MINUTE_IMPOSSIBLE)
    return found


def _information_flags(
    stored: StoredLiveState,
    record: LiveStateRecord,
    now: datetime,
    settings: LiveUpdateSettings,
) -> list[LiveFlagCode]:
    found: list[LiveFlagCode] = []
    if record.status is MatchStatus.LIVE and record.minute is None:
        found.append(LiveFlagCode.MINUTE_UNAVAILABLE)
    if record.status in _LIVE_STATUSES:
        too_old = now - stored.kickoff_utc > timedelta(hours=settings.live_kickoff_max_age_hours)
        too_early = stored.kickoff_utc - now > KICKOFF_FUTURE_BOUND
        if too_old or too_early:
            found.append(LiveFlagCode.KICKOFF_SUSPECT)
    return found


def _flags(codes: Sequence[LiveFlagCode]) -> tuple[LiveFlag, ...]:
    return tuple(LiveFlag(code) for code in codes)


def _decide_one(
    internal_id: str,
    stored: StoredLiveState,
    record: LiveStateRecord,
    now: datetime,
    settings: LiveUpdateSettings,
) -> tuple[LiveDecision, PendingHold | None]:
    changes = _changes(stored, record)
    suspicious = (
        _status_flags(stored, record)
        + _score_flags(stored, record, settings)
        + _minute_flags(stored, record, settings)
    )
    information = _information_flags(stored, record, now, settings)
    flags = _flags(suspicious + information)
    if suspicious:
        hold = PendingHold(
            match_id=internal_id,
            changes=changes,
            flags=tuple(suspicious),
            since=now,
            agreeing_polls=1,
            source=record.source,
        )
        decision = LiveDecision(
            record.match_id, internal_id, LiveAction.HOLD, flags=flags, pending=changes
        )
        return decision, hold
    if changes:
        return LiveDecision(
            record.match_id, internal_id, LiveAction.APPLY, changes=changes, flags=flags
        ), None
    return LiveDecision(record.match_id, internal_id, LiveAction.NO_CHANGE, flags=flags), None


def _existing_hold(record: LiveStateRecord, pending: PendingHold) -> LiveDecision:
    # STEP 1 ONLY: the pending value is returned unchanged. Confirm, clear, restart and expire
    # are step 2.
    flags = _flags([*pending.flags, LiveFlagCode.HOLD_PENDING])
    return LiveDecision(
        record.match_id, pending.match_id, LiveAction.HOLD, flags=flags, pending=pending.changes
    )


def _unmapped(record: LiveStateRecord, internal_id: str | None) -> LiveDecision:
    flags = _flags([LiveFlagCode.UNMAPPED_MATCH])
    return LiveDecision(record.match_id, internal_id, LiveAction.SKIP, flags=flags)


def _check_inputs(
    records: Sequence[LiveStateRecord], id_map: Mapping[str, str], now: datetime
) -> None:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if len({record.source for record in records}) > 1:
        raise ValueError("the records of one call must all come from one source")
    source_ids = [record.match_id for record in records]
    if len(set(source_ids)) != len(source_ids):
        raise ValueError("a source match id appears twice in the records")
    internal_ids = [id_map[i] for i in source_ids if i in id_map]
    if len(set(internal_ids)) != len(internal_ids):
        raise ValueError("two source match ids map to one internal match")


def _counts(decisions: Sequence[LiveDecision]) -> LiveUpdateCounts:
    def total(action: LiveAction) -> int:
        return sum(1 for decision in decisions if decision.action is action)

    unmapped = sum(1 for d in decisions if LiveFlagCode.UNMAPPED_MATCH in d.flag_codes)
    return LiveUpdateCounts(
        applied=total(LiveAction.APPLY),
        no_change=total(LiveAction.NO_CHANGE),
        held=total(LiveAction.HOLD),
        rejected=total(LiveAction.REJECT),
        skipped=total(LiveAction.SKIP),
        unmapped=unmapped,
    )


def decide_live_update(
    stored: Mapping[str, StoredLiveState],
    records: Sequence[LiveStateRecord],
    id_map: Mapping[str, str],
    hold_state: HoldState,
    confirming: Sequence[LiveStateRecord],
    now: datetime,
    settings: LiveUpdateSettings,
) -> LiveUpdateResult:
    """Decide what to do with every record of ONE source. Pure.

    `stored` is keyed by internal match id. `records` come from one source (the source match id
    of a record is its `match_id`). `id_map` maps a source match id to an internal match id (from
    `source_mappings`). `confirming` holds records of the OTHER source (same shape, may be empty):
    accepted now, used in step 2. Returns one decision per record in the order of the records.

    Raises `ValueError` (a wiring mistake) for a naive `now`, records of more than one source, the
    same source match id twice, or two source match ids mapped to one internal match.
    """
    del confirming  # Step 2 uses it; the signature is final now.
    _check_inputs(records, id_map, now)
    decisions: list[LiveDecision] = []
    new_holds: list[PendingHold] = []
    for record in records:
        internal_id = id_map.get(record.match_id)
        current = None if internal_id is None else stored.get(internal_id)
        if internal_id is None or current is None:
            decisions.append(_unmapped(record, internal_id))
            continue
        pending = hold_state.pending_for(internal_id)
        if pending is not None:
            decisions.append(_existing_hold(record, pending))
            continue
        decision, hold = _decide_one(internal_id, current, record, now, settings)
        decisions.append(decision)
        if hold is not None:
            new_holds.append(hold)
    holds = tuple(sorted([*hold_state.holds, *new_holds], key=lambda h: h.match_id))
    new_state = HoldState(holds=holds, absences=hold_state.absences)
    return LiveUpdateResult(tuple(decisions), new_state, _counts(decisions))
