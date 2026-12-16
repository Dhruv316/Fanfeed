"""`decide_live_update` (A11): what to do with each new live state record. PURE.

No network, no database, no clock (only the `now` parameter), no randomness, no scheduler. The
inputs are never changed. The same inputs give the same output.

PER RECORD, in this order (each flag is in `live_update_flags`, the status table in
`live_status_order`):
1. UNMAPPED: no internal match for the source match id, or no stored state for it: `skip`.
2. EXPIRY: a hold older than `hold_expiry_seconds` (measured from its `since` to `now`; strictly
   more) is dropped with the flag `hold_expired`. The record of the SAME poll is then judged as a
   fresh record against the stored state (step 3) and may create a new hold (agreeing polls 1).
3. NO HOLD: the record is compared with the stored state field by field:
   - status: same, forward (accepted) or backwards / unknown (suspicious);
   - scores: a bigger increase than the setting, a decrease, a score before the start (suspicious);
   - minute, only when the record carries one: a regression beyond the tolerance, an impossible
     minute (suspicious); a live record without a minute gets the information flag
     `minute_unavailable`;
   - kickoff sanity: information flag `kickoff_suspect`.
   A record that changes nothing is never suspicious (nothing to hold). Any suspicious part makes
   ONE `hold` that carries all the flags; the hold is new in the
   returned `HoldState` (agreeing polls 1, since `now`, source of the record). Held changes are
   never written. No suspicious part: `apply` with exactly the fields that differ, or `no_change`.
4. A HOLD EXISTS for the match (the record is judged the same way, then):
   - nothing suspicious and nothing different from the stored state: CLEARING, `no_change` with
     `hold_cleared`, hold removed (the source corrected itself). Nothing suspicious but a change
     that is fine on its own: `apply` with `hold_cleared`, hold removed;
   - suspicious and AGREEING with the hold (same status and score values and the same suspicious
     codes; minute and added time are compared only when the hold has a minute code): the agreeing
     polls go up by one. At `hold_confirm_polls` the change is CONFIRMED: `apply` of the changes
     of this record against the STORED state, hold removed, the confirmed suspicious codes stay on
     the decision. Fewer: `hold` with `hold_pending`. A record of ANOTHER source than the hold's,
     or a `confirming` record that agrees, confirms at once: `apply` with
     `confirmed_by_other_source`;
   - a held `status_unknown` or `minute_impossible` is NEVER confirmed (a value that cannot be
     true is not written, even if repeated): `hold` with `hold_pending` until it expires;
   - suspicious but another value: RESTART, `hold` with `hold_restarted`, new hold from this record.
   A confirming record that does not agree changes nothing. A confirming record that is the only
   one for a held match (the feed has no record of it) gives an extra `apply` after the records.
5. ABSENCE and EMPTY FEEDS: see `live_update_absence` (no decision, counts and a report only).

WHAT "DIFFERENT" MEANS.
- A field the record leaves empty is "no information", not a change: a score is never erased; a
  record without a minute leaves the stored minute and added time alone. A record WITH a minute
  also states the added time, so a missing added time is a real change then.
- The first score of a match whose stored score is empty is accepted without a jump check (the
  service may join a match in the middle); a score above `MAX_GOALS_PER_SIDE` is still a
  `score_jump`.
- A different source of the last update alone is not a change.

The `confirming` records are matched to internal matches with the same `id_map`.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Final

from fanfeed.config.live_update import LiveUpdateSettings
from fanfeed.domain.enums import MatchStatus
from fanfeed.sources.flashscore.events_checks import MAX_PLAUSIBLE_MINUTE
from fanfeed.sources.flashscore.live_state_checks import MAX_GOALS_PER_SIDE
from fanfeed.sources.records import LiveStateRecord
from fanfeed.validate.live_status_order import StatusMove, classify_status_move
from fanfeed.validate.live_update_absence import LIVE_STATUSES, empty_feed_flags, track_absence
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

_LIVE_STATUSES: Final = LIVE_STATUSES
_MINUTE_CODES: Final = frozenset({LiveFlagCode.MINUTE_REGRESS, LiveFlagCode.MINUTE_IMPOSSIBLE})
_MINUTE_FIELDS: Final = frozenset({LiveField.MINUTE, LiveField.ADDED_TIME})
# A value that cannot be true is never written, however often it is repeated: the hold stays
# (`hold_pending`) until it expires. An unknown status is not in the table; a minute above the
# largest plausible minute is not a minute.
_NEVER_CONFIRMED: Final = frozenset({LiveFlagCode.STATUS_UNKNOWN, LiveFlagCode.MINUTE_IMPOSSIBLE})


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


@dataclass(frozen=True, slots=True)
class _Evaluation:
    """One record judged against the stored state, before any hold is looked at."""

    changes: tuple[FieldChange, ...]
    suspicious: tuple[LiveFlagCode, ...]
    information: tuple[LiveFlagCode, ...]


def _evaluate(
    stored: StoredLiveState, record: LiveStateRecord, now: datetime, settings: LiveUpdateSettings
) -> _Evaluation:
    changes = _changes(stored, record)
    suspicious = (
        _status_flags(stored, record)
        + _score_flags(stored, record, settings)
        + _minute_flags(stored, record, settings)
    )
    # A record that changes nothing has nothing to hold (A11 step 2 fix: without this, a record
    # that equals a confirmed odd value, such as a score above 25, would be held again, empty).
    return _Evaluation(
        changes,
        tuple(suspicious) if changes else (),
        tuple(_information_flags(stored, record, now, settings)),
    )


def _decision(
    record: LiveStateRecord,
    internal_id: str,
    action: LiveAction,
    codes: Sequence[LiveFlagCode],
    changes: tuple[FieldChange, ...] = (),
    pending: tuple[FieldChange, ...] | None = None,
) -> LiveDecision:
    return LiveDecision(
        record.match_id,
        internal_id,
        action,
        changes=changes,
        flags=_flags(codes),
        pending=pending,
    )


def _new_hold(
    internal_id: str, record: LiveStateRecord, ev: _Evaluation, now: datetime
) -> PendingHold:
    return PendingHold(
        match_id=internal_id,
        changes=ev.changes,
        flags=ev.suspicious,
        since=now,
        agreeing_polls=1,
        source=record.source,
    )


def _plain(
    internal_id: str,
    record: LiveStateRecord,
    ev: _Evaluation,
    now: datetime,
    flow: Sequence[LiveFlagCode],
) -> tuple[LiveDecision, PendingHold | None]:
    """The step 1 outcome of an evaluation: hold (new), apply or no change. `flow` goes between
    the suspicious codes and the information codes."""
    codes = [*ev.suspicious, *flow, *ev.information]
    if ev.suspicious:
        hold = _new_hold(internal_id, record, ev, now)
        return _decision(record, internal_id, LiveAction.HOLD, codes, pending=ev.changes), hold
    if ev.changes:
        return _decision(record, internal_id, LiveAction.APPLY, codes, changes=ev.changes), None
    return _decision(record, internal_id, LiveAction.NO_CHANGE, codes), None


def _core(changes: tuple[FieldChange, ...], with_minute: bool) -> tuple[FieldChange, ...]:
    return tuple(c for c in changes if with_minute or c.field not in _MINUTE_FIELDS)


def _agrees(pending: PendingHold, ev: _Evaluation) -> bool:
    """The same new values and the same suspicious codes. The minute (and added time) is part of
    the values only when the hold is about the minute: a source's clock moves on every poll."""
    with_minute = any(code in _MINUTE_CODES for code in pending.flags)
    return set(ev.suspicious) == set(pending.flags) and _core(
        pending.changes, with_minute
    ) == _core(ev.changes, with_minute)


def _agreeing_other(
    candidates: Sequence[LiveStateRecord],
    stored: StoredLiveState,
    pending: PendingHold,
    now: datetime,
    settings: LiveUpdateSettings,
) -> tuple[LiveStateRecord, _Evaluation] | None:
    """The first record of the OTHER source (not the hold's source) that agrees with the hold."""
    if _NEVER_CONFIRMED & set(pending.flags):
        return None
    for candidate in candidates:
        if candidate.source is pending.source:
            continue
        ev = _evaluate(stored, candidate, now, settings)
        if ev.suspicious and _agrees(pending, ev):
            return candidate, ev
    return None


def _with_hold(
    internal_id: str,
    stored: StoredLiveState,
    record: LiveStateRecord,
    pending: PendingHold,
    other_agrees: bool,
    now: datetime,
    settings: LiveUpdateSettings,
) -> tuple[LiveDecision, PendingHold | None]:
    ev = _evaluate(stored, record, now, settings)
    if not ev.suspicious:
        # The source went back to the stored values, or says something fine on its own.
        codes = [LiveFlagCode.HOLD_CLEARED, *ev.information]
        if ev.changes:
            return _decision(record, internal_id, LiveAction.APPLY, codes, ev.changes), None
        return _decision(record, internal_id, LiveAction.NO_CHANGE, codes), None
    if not _agrees(pending, ev):
        decision, hold = _plain(internal_id, record, ev, now, [LiveFlagCode.HOLD_RESTARTED])
        return decision, hold
    polls = pending.agreeing_polls + 1
    unknown = bool(_NEVER_CONFIRMED & set(pending.flags))
    by_other = record.source is not pending.source or other_agrees
    if not unknown and (by_other or polls >= settings.hold_confirm_polls):
        flow = [LiveFlagCode.CONFIRMED_BY_OTHER_SOURCE] if by_other else []
        codes = [*pending.flags, *flow, *ev.information]
        return _decision(record, internal_id, LiveAction.APPLY, codes, ev.changes), None
    codes = [*pending.flags, LiveFlagCode.HOLD_PENDING, *ev.information]
    kept = replace(pending, agreeing_polls=polls)
    return _decision(record, internal_id, LiveAction.HOLD, codes, pending=pending.changes), kept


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


def _counts(decisions: Sequence[LiveDecision], expired: int, missing: int) -> LiveUpdateCounts:
    def total(action: LiveAction) -> int:
        return sum(1 for decision in decisions if decision.action is action)

    unmapped = sum(1 for d in decisions if LiveFlagCode.UNMAPPED_MATCH in d.flag_codes)
    cleared = sum(1 for d in decisions if LiveFlagCode.HOLD_CLEARED in d.flag_codes)
    confirmed = sum(
        1
        for d in decisions
        if d.action is LiveAction.APPLY and any(flag.creates_hold for flag in d.flags)
    )
    return LiveUpdateCounts(
        applied=total(LiveAction.APPLY),
        no_change=total(LiveAction.NO_CHANGE),
        held=total(LiveAction.HOLD),
        rejected=total(LiveAction.REJECT),
        skipped=total(LiveAction.SKIP),
        unmapped=unmapped,
        confirmed=confirmed,
        cleared=cleared,
        expired=expired,
        missing_live=missing,
    )


def _split_holds(
    hold_state: HoldState, now: datetime, settings: LiveUpdateSettings
) -> tuple[dict[str, PendingHold], set[str]]:
    """The holds that are still alive and the match ids whose hold expired."""
    limit = timedelta(seconds=settings.hold_expiry_seconds)
    alive: dict[str, PendingHold] = {}
    expired: set[str] = set()
    for hold in hold_state.holds:
        if now - hold.since > limit:
            expired.add(hold.match_id)
        else:
            alive[hold.match_id] = hold
    return alive, expired


def _index_confirming(
    confirming: Sequence[LiveStateRecord],
    id_map: Mapping[str, str],
    stored: Mapping[str, StoredLiveState],
) -> dict[str, list[LiveStateRecord]]:
    index: dict[str, list[LiveStateRecord]] = {}
    for record in confirming:
        internal_id = id_map.get(record.match_id)
        if internal_id is not None and internal_id in stored:
            index.setdefault(internal_id, []).append(record)
    return index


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
    of a record is its `match_id`); the list may be empty (an empty feed). `id_map` maps a source
    match id, of either source, to an internal match id (from `source_mappings`). `hold_state` is
    what the caller kept from the last call (empty at start, and after a restart: that only
    delays confirmations). `confirming` holds records of the OTHER source (same shape, may be
    empty): they can only confirm an existing hold. Returns one decision per record in the order
    of the records, then the extra confirmations (see `LiveUpdateResult`), the new `HoldState`,
    the counts, the live matches missing from the feed and the flags of the poll.

    Raises `ValueError` (a wiring mistake) for a naive `now`, records of more than one source, the
    same source match id twice, or two source match ids mapped to one internal match.
    """
    _check_inputs(records, id_map, now)
    alive, expired = _split_holds(hold_state, now, settings)
    others = _index_confirming(confirming, id_map, stored)
    decisions: list[LiveDecision] = []
    new_holds: dict[str, PendingHold] = {}
    present: set[str] = set()
    for record in records:
        internal_id = id_map.get(record.match_id)
        current = None if internal_id is None else stored.get(internal_id)
        if internal_id is None or current is None:
            decisions.append(_unmapped(record, internal_id))
            continue
        present.add(internal_id)
        pending = alive.pop(internal_id, None)
        if pending is None:
            flow = [LiveFlagCode.HOLD_EXPIRED] if internal_id in expired else []
            decision, hold = _plain(
                internal_id, record, _evaluate(current, record, now, settings), now, flow
            )
        else:
            found = _agreeing_other(others.get(internal_id, ()), current, pending, now, settings)
            decision, hold = _with_hold(
                internal_id, current, record, pending, found is not None, now, settings
            )
        decisions.append(decision)
        if hold is not None:
            new_holds[internal_id] = hold
    # Holds without a record in this poll: only a record of the other source can confirm them.
    for internal_id in sorted(alive):
        pending = alive[internal_id]
        current = stored.get(internal_id)
        found = (
            None
            if current is None
            else _agreeing_other(others.get(internal_id, ()), current, pending, now, settings)
        )
        if found is None:
            new_holds[internal_id] = pending
            continue
        other, ev = found
        codes = [*pending.flags, LiveFlagCode.CONFIRMED_BY_OTHER_SOURCE, *ev.information]
        decisions.append(_decision(other, internal_id, LiveAction.APPLY, codes, ev.changes))
    previous = {entry.match_id: entry.polls for entry in hold_state.absences}
    absences, missing = track_absence(stored, present, previous, settings)
    holds = tuple(new_holds[match_id] for match_id in sorted(new_holds))
    new_state = HoldState(holds=holds, absences=absences)
    counts = _counts(decisions, len(expired), len(missing))
    return LiveUpdateResult(
        tuple(decisions),
        new_state,
        counts,
        missing_live=missing,
        flags=empty_feed_flags(stored, len(records)),
    )
