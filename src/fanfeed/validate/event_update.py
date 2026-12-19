"""`decide_event_updates` (A14 step 2): what to do with the events of one source. PURE.

No network, no database, no clock (only the `now` parameter), no randomness, no scheduler. The
inputs are never changed. The same inputs give the same output. It is the event twin of
`decide_live_update` (A11) and follows its conventions (flag table, hold, confirmation by a
second poll, expiry, `hold_cleared`).

WHAT IT COMPARES. The parse result of ONE source (`source`) against the stored events of the SAME
source only. A stored event of another source is never read, compared or changed, and a hold of
another source or another match is carried over untouched. Events are NEVER deleted: the worst
outcome is `void` (status voided), and a voided event can be `reinstate`d.

THE ORDER OF THE DECISIONS. First one decision per record, in source order. Then, in the order of
the stored list, one decision per stored event of this source that is missing from the list and
has something to say (a valid event that vanished; a voided event whose reinstate hold is
dropped). Then, sorted by key, a decision for a hold that belongs to no stored event any more. A
voided event that is missing from the list and has no hold has no decision.

PER RECORD (the key comes from the step 1 helper, the first rule that fits):
1. NEW: the key is not stored for this source: `insert`, status valid, every field of its kind.
   (A stale hold on that key is dropped with `hold_cleared`.)
2. STORED AND VALID:
   - same fields: `no_change` (a difference in the source of last update alone is not a change);
   - other fields differ (an assist appeared, a name or a colour or a minute was corrected, even
     under an incident-id key): `update` with exactly the changed fields, flag `event_corrected`.
     The key and the source are never touched;
   - the KIND differs (goal to card): HELD, flag `kind_changed`. The pending value is in the hold.
     It is written (`update`) after `event_vanish_confirm_polls` agreeing polls with the same
     pending value; another value restarts the hold.
   Any other hold on the event (it vanished earlier and is back) is dropped: `hold_cleared`.
3. STORED AND VOIDED, present again: REAPPEARED. Held first (`event_reinstated_pending`),
   `reinstate` after `event_reinstate_confirm_polls` agreeing polls. A difference of fields is
   not written by a `reinstate`; the next poll finds it as an ordinary `update`.

PER STORED VALID EVENT MISSING FROM A COMPLETE LIST (DISAPPEARED, the heart of corrections):
- the first poll creates a hold: `hold` (held action void), flag `event_vanished`; nothing is
  written;
- the next polls of the same source in which it is still missing AGREE; at
  `event_vanish_confirm_polls` the decision is `void`, the hold is removed;
- a poll in which the event is back clears the hold: `no_change` with `hold_cleared`;
- a hold older than `event_hold_expiry_seconds` (from its `since` to `now`, strictly more) is
  dropped with `hold_expired` BEFORE the record is judged. The same poll is then a fresh round
  against the stored state: it may create a new hold (agreeing polls 1).
- SUSPICIOUS BULK: when MORE than `event_max_voided_per_round` events are missing in one round,
  every one of them is held with the flags `event_vanished` and `mass_vanish` (one group, one
  decision per event). The group is confirmed only as a whole: the set of missing events must be
  the SAME in every poll, otherwise the whole group starts again (`hold_restarted`). When the
  set stays the same for `event_vanish_confirm_polls` polls all of them are voided together.
- EMPTY LIST (complete, no record, the match has stored valid events of this source): the polls
  are counted in `EmptyListCount`. Up to `event_empty_polls_tolerated` polls nothing is held
  (`no_change` with `empty_list_tolerated`). After that every valid event is held with
  `event_vanished` and `empty_event_list`, and such a hold is NEVER confirmed: an empty list
  never voids anything, however often it repeats. It stays (`hold_pending`) until a non-empty
  list arrives (the events in it clear, the others start a normal vanish hold) or the hold
  expires (then the next empty poll makes a new hold).
- A PARTIAL list (`complete=False`) never voids, holds or clears anything by absence: events
  missing from it say nothing. Its records are still judged (insert, update, reappeared). Its
  poll does not count for or against any hold; holds only age.

SANITY FLAGS (information only, never blocking): `too_many_events` (poll flag: more records than
`event_max_per_match`) and `minute_impossible` (on the record's decision: a minute above
`MAX_PLAUSIBLE_MINUTE`, the bound the parsers already use). The own-goal / penalty marker check
is NOT built, because no record has such a field.

GOAL CONSISTENCY (step 3). The result carries a `GoalConsistencyReport`: the valid goals of
`source` per side, as they will be AFTER this round's decisions are applied (a confirmed void
counts at once, a held one does not), against the match score of the `MatchContext`. It is
information only and changes no decision.

STATE. Everything the rules need between polls is in the stored events and the returned
`EventHoldState`, which the caller keeps in memory. If it is lost (a restart) nothing wrong can be
written: an empty state only means that holds start again, so a void or a reinstate comes after
the configured number of polls AFTER the restart. The empty-list count is kept per match; a
caller that polls two sources should keep one `EventHoldState` per source, otherwise the count
mixes. That can only change WHEN an empty list is held, never what is written, because an empty
list never writes anything.

AGREEING. A poll agrees with a hold when the held action and the suspicious flags (and for a kind
change the pending value) are the same. Another value is a RESTART (new hold, agreeing polls 1,
`hold_restarted`).
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from fanfeed.config.event_update import EventUpdateSettings
from fanfeed.domain.enums import EventStatus, Source
from fanfeed.sources.flashscore.events_checks import MAX_PLAUSIBLE_MINUTE
from fanfeed.sources.records import EventRecord
from fanfeed.validate.event_identity import event_dedupe_keys
from fanfeed.validate.event_update_fields import (
    FieldView,
    changes_kind,
    differences,
    insert_changes,
    record_view,
)
from fanfeed.validate.event_update_flags import EventFlag, EventFlagCode
from fanfeed.validate.event_update_types import (
    EmptyListCount,
    EventAction,
    EventDecision,
    EventFieldChange,
    EventHoldState,
    EventUpdateCounts,
    EventUpdateResult,
    MatchContext,
    PendingEventHold,
    StoredEvent,
)
from fanfeed.validate.goal_consistency import goals_after_decisions

_CODE_ORDER = {code: position for position, code in enumerate(EventFlagCode)}
_VANISH = (EventFlagCode.EVENT_VANISHED,)
_MASS = (EventFlagCode.EVENT_VANISHED, EventFlagCode.MASS_VANISH)
_EMPTY = (EventFlagCode.EVENT_VANISHED, EventFlagCode.EMPTY_EVENT_LIST)


def _flags(codes: Sequence[EventFlagCode]) -> tuple[EventFlag, ...]:
    """The flags of a decision: no repeats, always in the order of the flag table."""
    return tuple(EventFlag(code) for code in sorted(set(codes), key=_CODE_ORDER.__getitem__))


@dataclass(slots=True)
class _Round:
    """The working state of ONE call. Local to the call; nothing here outlives it."""

    context: MatchContext
    source: Source
    now: datetime
    settings: EventUpdateSettings
    holds: dict[str, PendingEventHold]
    expired: set[str]
    decisions: dict[str, EventDecision] = field(default_factory=dict)
    cleared: int = 0

    def decide(
        self,
        key: str,
        action: EventAction,
        codes: Sequence[EventFlagCode] = (),
        *,
        changes: tuple[EventFieldChange, ...] = (),
        held: EventAction | None = None,
        cleared: bool = False,
        extra: Sequence[EventFlagCode] = (),
    ) -> None:
        all_codes = [*codes, *extra]
        if cleared:
            all_codes.append(EventFlagCode.HOLD_CLEARED)
            self.cleared += 1
        if key in self.expired:
            all_codes.append(EventFlagCode.HOLD_EXPIRED)
        self.decisions[key] = EventDecision(
            dedupe_key=key,
            action=action,
            changes=changes,
            flags=_flags(all_codes),
            held_action=held,
        )

    def start_hold(
        self,
        key: str,
        held: EventAction,
        codes: tuple[EventFlagCode, ...],
        *,
        changes: tuple[EventFieldChange, ...] = (),
        replaced: PendingEventHold | None = None,
        extra: Sequence[EventFlagCode] = (),
    ) -> None:
        """A new hold (agreeing polls 1) and its `hold` decision."""
        self.holds[key] = PendingEventHold(
            match_id=self.context.match_id,
            dedupe_key=key,
            held_action=held,
            flags=codes,
            since=self.now,
            agreeing_polls=1,
            source=self.source,
            changes=changes,
        )
        restarted = [EventFlagCode.HOLD_RESTARTED] if replaced is not None else []
        self.decide(key, EventAction.HOLD, codes, held=held, extra=[*restarted, *extra])

    def agree(
        self,
        key: str,
        hold: PendingEventHold,
        confirm_polls: int,
        done: EventAction,
        *,
        changes: tuple[EventFieldChange, ...] = (),
        confirmed_extra: Sequence[EventFlagCode] = (),
        extra: Sequence[EventFlagCode] = (),
    ) -> None:
        """One more agreeing poll: confirm (`done`) or stay held (`hold_pending`)."""
        polls = hold.agreeing_polls + 1
        if polls >= confirm_polls:
            del self.holds[key]
            self.decide(
                key,
                done,
                hold.flags,
                changes=changes,
                extra=[*confirmed_extra, *extra],
            )
            return
        self.holds[key] = replace(hold, agreeing_polls=polls)
        self.decide(
            key,
            EventAction.HOLD,
            hold.flags,
            held=hold.held_action,
            extra=[EventFlagCode.HOLD_PENDING, *extra],
        )


def _agrees(
    hold: PendingEventHold | None,
    action: EventAction,
    codes: tuple[EventFlagCode, ...],
    changes: tuple[EventFieldChange, ...] = (),
) -> bool:
    return (
        hold is not None
        and hold.held_action is action
        and hold.flags == codes
        and hold.changes == changes
    )


def _present_valid(
    run: _Round, stored: StoredEvent, view: FieldView, sanity: list[EventFlagCode]
) -> None:
    key = stored.dedupe_key
    hold = run.holds.get(key)
    diff = differences(stored, view)
    settings = run.settings
    if not changes_kind(diff):
        cleared = hold is not None
        run.holds.pop(key, None)
        if diff:
            corrected = [EventFlagCode.EVENT_CORRECTED, *sanity]
            run.decide(key, EventAction.UPDATE, changes=diff, cleared=cleared, extra=corrected)
        else:
            run.decide(key, EventAction.NO_CHANGE, cleared=cleared, extra=sanity)
        return
    codes = (EventFlagCode.KIND_CHANGED,)
    if hold is not None and _agrees(hold, EventAction.UPDATE, codes, diff):
        run.agree(
            key,
            hold,
            settings.event_vanish_confirm_polls,
            EventAction.UPDATE,
            changes=diff,
            confirmed_extra=[EventFlagCode.EVENT_CORRECTED],
            extra=sanity,
        )
        return
    run.start_hold(key, EventAction.UPDATE, codes, changes=diff, replaced=hold, extra=sanity)


def _present_voided(
    run: _Round, stored: StoredEvent, view: FieldView, sanity: list[EventFlagCode]
) -> None:
    key = stored.dedupe_key
    hold = run.holds.get(key)
    codes: tuple[EventFlagCode, ...] = (EventFlagCode.EVENT_REINSTATED_PENDING,)
    if changes_kind(differences(stored, view)):
        codes = (*codes, EventFlagCode.KIND_CHANGED)
    if hold is not None and _agrees(hold, EventAction.REINSTATE, codes):
        run.agree(
            key,
            hold,
            run.settings.event_reinstate_confirm_polls,
            EventAction.REINSTATE,
            extra=sanity,
        )
        return
    run.start_hold(key, EventAction.REINSTATE, codes, replaced=hold, extra=sanity)


def _vanished_round(run: _Round, missing: Sequence[StoredEvent], group: set[str]) -> None:
    """Valid events missing from a complete, non-empty list. `group` is the set of keys that
    held a `mass_vanish` hold before this poll."""
    settings = run.settings
    mass = len(missing) > settings.event_max_voided_per_round
    codes = _MASS if mass else _VANISH
    same_group = group == {stored.dedupe_key for stored in missing}
    for stored in missing:
        key = stored.dedupe_key
        hold = run.holds.get(key)
        if hold is not None and _agrees(hold, EventAction.VOID, codes) and (same_group or not mass):
            run.agree(key, hold, settings.event_vanish_confirm_polls, EventAction.VOID)
        else:
            run.start_hold(key, EventAction.VOID, codes, replaced=hold)


def _empty_round(run: _Round, missing: Sequence[StoredEvent], empty_polls: int) -> bool:
    """An empty complete list while valid events are stored. True when it is HELD."""
    if empty_polls <= run.settings.event_empty_polls_tolerated:
        for stored in missing:
            run.decide(
                stored.dedupe_key,
                EventAction.NO_CHANGE,
                extra=[EventFlagCode.EMPTY_LIST_TOLERATED],
            )
        return False
    for stored in missing:
        key = stored.dedupe_key
        hold = run.holds.get(key)
        if hold is not None and _agrees(hold, EventAction.VOID, _EMPTY):
            # NEVER confirmed: the poll only counts, and the hold ages until it expires.
            run.holds[key] = replace(hold, agreeing_polls=hold.agreeing_polls + 1)
            run.decide(
                key,
                EventAction.HOLD,
                hold.flags,
                held=EventAction.VOID,
                extra=[EventFlagCode.HOLD_PENDING],
            )
        else:
            run.start_hold(key, EventAction.VOID, _EMPTY, replaced=hold)
    return True


def decide_event_updates(
    context: MatchContext,
    stored: Sequence[StoredEvent],
    records: Sequence[EventRecord],
    *,
    source: Source,
    complete: bool,
    hold_state: EventHoldState,
    now: datetime,
    settings: EventUpdateSettings,
) -> EventUpdateResult:
    """Decide what to do with the events of ONE source of ONE match. See the module text.

    `stored` holds the stored events of the match, all sources (only `source` is read).
    `records` is the latest parse result of `source`, in source order. `complete` is False for a
    list that may be partial or unknown: it then never voids anything. Raises `ValueError` for a
    naive `now`, a record of another source, or a repeated stored key, and `EventIdentityError`
    (a `ValueError`) for a record that cannot get a key or has an unknown team.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if any(record.source is not source for record in records):
        raise ValueError("every record must come from the given source")
    mine = [event for event in stored if event.source is source]
    by_key = {event.dedupe_key: event for event in mine}
    if len(by_key) != len(mine):
        raise ValueError("a stored key appears twice for this source")
    keys = event_dedupe_keys(context, records)
    views = [record_view(context, record) for record in records]
    in_list = set(keys)

    expiry = timedelta(seconds=settings.event_hold_expiry_seconds)
    own = [
        hold
        for hold in hold_state.holds
        if hold.match_id == context.match_id and hold.source is source
    ]
    others = [hold for hold in hold_state.holds if hold not in own]
    alive = {hold.dedupe_key: hold for hold in own if now - hold.since <= expiry}
    expired = {hold.dedupe_key for hold in own} - set(alive)
    group = {key for key, hold in alive.items() if EventFlagCode.MASS_VANISH in hold.flags}
    run = _Round(context, source, now, settings, dict(alive), expired)

    for record, key, view in zip(records, keys, views, strict=True):
        sanity = [EventFlagCode.MINUTE_IMPOSSIBLE] if record.minute > MAX_PLAUSIBLE_MINUTE else []
        event = by_key.get(key)
        if event is None:
            stale = key in run.holds
            run.holds.pop(key, None)
            run.decide(
                key,
                EventAction.INSERT,
                changes=insert_changes(view),
                cleared=stale,
                extra=sanity,
            )
        elif event.status is EventStatus.VALID:
            _present_valid(run, event, view, sanity)
        else:
            _present_voided(run, event, view, sanity)

    poll_codes: list[EventFlagCode] = []
    empty_counts = [entry for entry in hold_state.empty_lists if entry.match_id != context.match_id]
    absent = [event for event in mine if event.dedupe_key not in in_list]
    missing_valid = [event for event in absent if event.status is EventStatus.VALID]
    if complete:
        for event in absent:
            if event.status is EventStatus.VOIDED and event.dedupe_key in run.holds:
                run.holds.pop(event.dedupe_key)
                run.decide(event.dedupe_key, EventAction.NO_CHANGE, cleared=True)
        if records:
            if missing_valid:
                _vanished_round(run, missing_valid, group)
                if len(missing_valid) > settings.event_max_voided_per_round:
                    poll_codes.append(EventFlagCode.MASS_VANISH)
        elif missing_valid:
            empty_polls = hold_state.empty_polls(context.match_id) + 1
            empty_counts.append(EmptyListCount(context.match_id, empty_polls))
            held = _empty_round(run, missing_valid, empty_polls)
            poll_codes.append(
                EventFlagCode.EMPTY_EVENT_LIST if held else EventFlagCode.EMPTY_LIST_TOLERATED
            )
        for key in sorted(set(run.holds) - set(by_key) - in_list):
            del run.holds[key]
            run.decide(key, EventAction.NO_CHANGE, cleared=True)
    elif not records:
        # A partial or unknown empty list says nothing, so its count is left as it was.
        previous = hold_state.empty_polls(context.match_id)
        if previous:
            empty_counts.append(EmptyListCount(context.match_id, previous))
    if len(records) > settings.event_max_per_match:
        poll_codes.append(EventFlagCode.TOO_MANY_EVENTS)

    for key in sorted(expired):
        if key not in run.decisions:
            run.decide(key, EventAction.NO_CHANGE)

    order = [key for key in keys if key in run.decisions]
    order += [
        e.dedupe_key for e in mine if e.dedupe_key in run.decisions and e.dedupe_key not in in_list
    ]
    order += sorted(set(run.decisions) - set(order))
    decisions = tuple(run.decisions[key] for key in order)
    tally = Counter(decision.action for decision in decisions)
    counts = EventUpdateCounts(
        inserted=tally[EventAction.INSERT],
        updated=tally[EventAction.UPDATE],
        no_change=tally[EventAction.NO_CHANGE],
        voided=tally[EventAction.VOID],
        reinstated=tally[EventAction.REINSTATE],
        held=tally[EventAction.HOLD],
        expired=len(expired),
        cleared=run.cleared,
    )
    new_holds = sorted(
        [*others, *run.holds.values()], key=lambda hold: (hold.match_id, hold.dedupe_key)
    )
    return EventUpdateResult(
        decisions=decisions,
        hold_state=EventHoldState(
            holds=tuple(new_holds),
            empty_lists=tuple(sorted(empty_counts, key=lambda entry: entry.match_id)),
        ),
        counts=counts,
        flags=_flags(poll_codes),
        consistency=goals_after_decisions(context, mine, decisions),
    )
