"""`decide_lineup_update` (A14a): what to do with the lineup of one source of one match. PURE.

No network, no database, no clock (only the `now` parameter), no randomness. The inputs are never
changed. The same inputs give the same output. It is the lineup twin of `decide_event_updates`
(A14) and follows its conventions (flag table, hold, confirmation by a later poll, expiry,
`hold_cleared`, hold state kept by the caller).

A LINEUP IS A SNAPSHOT of the CURRENT OFFICIAL lineup per match, source and team (decision D-A14a).
Rows of different sources coexist; this function reads and decides the rows of the parse result's
source only. Entries of another source are never read, compared or changed, and a hold of another
source or another match is carried over untouched.

THE RULES (flags are in `lineup_update_flags.py`, the one flag table):
1. NOT OFFICIAL. A predicted or absent answer, or one without records, gives `no_change` for every
   stored entry of the source and the flag `lineup_not_official`. It never inserts, updates,
   removes or holds anything, and the hold state is returned as it came. A parser that does not
   say (365Scores: `availability` is None) counts as official when it has records and as absent
   when it has none.
2. OFFICIAL, NOTHING STORED: `insert` for every record, in source order. `lineup_incomplete` (a
   poll flag, information) when a team has fewer than eleven starters.
3. OFFICIAL AND EQUAL: `no_change`.
4. ADDITIONS AND CHANGES APPLY AT ONCE. A new key is inserted. A stored entry whose role, shirt
   number or position differs, or whose name text was corrected under the same key, is updated
   with exactly those fields (`lineup_corrected`). The key, the team, the match and the source
   never change. A role swap between a starter and a bench player is two updates.
5. REMOVAL. A stored entry whose key is missing from the new official list is NEVER removed by
   one poll: `hold` with `lineup_player_missing` (one hold per player). A later poll in which it
   is still missing AGREES. After `lineup_removal_confirm_polls` agreeing polls the decision is
   `remove`, but ONLY while the match has not started (status `not_started` AND `now` before the
   kickoff). Otherwise (live, half time, finished, postponed, cancelled, or kickoff passed) the
   hold stays, with `lineup_shrank_after_kickoff` added, and is NEVER applied; it ends only by
   expiry or because the player is back. A poll in which the player is back clears the hold
   (`hold_cleared`).
6. SHRINK GUARD. If the new official list would leave a team with fewer than eleven starters, or
   would remove more than three players of one team at once, the removal of that team is ONE hold
   (the set of missing keys) with `lineup_mass_removal`, confirmed by
   `lineup_mass_removal_confirm_polls` agreeing polls, and again only before kickoff. The set of
   missing players must be the SAME in every poll, otherwise the hold starts again
   (`hold_restarted`).
7. EXPIRY. A hold older than `lineup_hold_expiry_seconds` (from its `since` to `now`, strictly
   more) is dropped with `hold_expired` BEFORE the poll is judged; the same poll is then a fresh
   round and may create a new hold (agreeing polls 1).
8. SHIRT NUMBERS, so that the table's unique shirt number per team can never be broken by the
   rules. (a) Inside one list the FIRST entry keeps a number; a later entry with the same number,
   or a number outside 0 to 99, is stored without one (`lineup_shirt_number_unusable`). (b) A
   number is written only when no other entry of the team holds it in the stored state after this
   round's removals. Otherwise the entry keeps its old number (or is inserted without one) and
   `lineup_shirt_number_deferred` says so; a later poll writes it once the number is free (for
   example after a held removal is confirmed). A pure cycle of swapped numbers is broken by
   writing no number for its smallest key first. The repository applies removals, then updates,
   then inserts, which makes these rules enough.
9. DUPLICATES. Two records of one team with the same lineup key: the first is kept
   (`lineup_duplicate_entry`).

THE ORDER OF THE DECISIONS. First one decision per kept record, in source order. Then, in the order
of the stored list, one decision per stored entry that is missing from the list. Then, sorted by
team and key, the keys that only a dropped hold knew.

STATE. Everything the rules need between polls is in the stored entries and the returned
`LineupHoldState`, which the caller keeps in memory. If it is lost (a restart) nothing wrong can be
written: an empty state only means that holds start again, so a removal comes after the configured
polls AFTER the restart, never early. A predicted or absent poll does not count for or against a
hold; holds only age.

AGREEING. A poll agrees with a hold when the set of missing keys and the suspicious flags are the
same. Whether the match has started is NOT part of that, so a hold made before kickoff goes on
(and is never applied) after it.

IDEMPOTENCE. After the decisions of a round are applied, the same response gives only `no_change`,
except while a hold is pending or a shirt number is deferred (those wait for other polls).
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Final

from fanfeed.config.lineup_update import LineupUpdateSettings
from fanfeed.domain.enums import LineupRole, Source
from fanfeed.sources.parsing import LineupAvailability, ParseResult
from fanfeed.sources.records import LineupEntryRecord
from fanfeed.validate.lineup_identity import lineup_key
from fanfeed.validate.lineup_update_flags import LineupFlag, LineupFlagCode
from fanfeed.validate.lineup_update_types import (
    SHIRT_RANGE,
    LineupAction,
    LineupDecision,
    LineupField,
    LineupFieldChange,
    LineupHoldState,
    LineupMatchContext,
    LineupUpdateCounts,
    LineupUpdateResult,
    PendingLineupHold,
    StoredLineupEntry,
)

# The number of starters of a full team. The parser's own bound is reused, not copied.
MIN_STARTERS: Final = 11
# More removed players of one team than this at once is a mass removal.
MAX_REMOVED_PER_TEAM: Final = 3

_CODE_ORDER = {code: position for position, code in enumerate(LineupFlagCode)}
_Key = tuple[str, str]  # (team id, lineup key)


def _flags(codes: Iterable[LineupFlagCode]) -> tuple[LineupFlag, ...]:
    """The flags of a decision: no repeats, always in the order of the flag table."""
    return tuple(LineupFlag(code) for code in sorted(set(codes), key=_CODE_ORDER.__getitem__))


@dataclass(frozen=True, slots=True)
class _View:
    """One kept record as the rules see it (the shirt number already made usable)."""

    key: str
    player_name: str
    source_player_id: str | None
    role: LineupRole
    shirt_number: int | None
    position: str | None
    codes: tuple[LineupFlagCode, ...]


@dataclass(slots=True)
class _Round:
    """The working state of ONE call. Local to the call; nothing here outlives it."""

    context: LineupMatchContext
    source: Source
    now: datetime
    settings: LineupUpdateSettings
    alive: dict[tuple[str, tuple[str, ...]], PendingLineupHold]
    expired_keys: set[_Key]
    holds: dict[tuple[str, tuple[str, ...]], PendingLineupHold] = field(default_factory=dict)
    decisions: dict[_Key, LineupDecision] = field(default_factory=dict)
    cleared: int = 0

    def decide(
        self,
        key: _Key,
        action: LineupAction,
        codes: Iterable[LineupFlagCode] = (),
        changes: tuple[LineupFieldChange, ...] = (),
    ) -> None:
        all_codes = list(codes)
        if key in self.expired_keys:
            all_codes.append(LineupFlagCode.HOLD_EXPIRED)
        self.decisions[key] = LineupDecision(
            team_id=key[0],
            lineup_key=key[1],
            action=action,
            changes=changes,
            flags=_flags(all_codes),
        )

    def add_code(self, key: _Key, code: LineupFlagCode) -> None:
        old = self.decisions.get(key)
        if old is None:
            self.decide(key, LineupAction.NO_CHANGE, [code])
        else:
            self.decisions[key] = replace(old, flags=_flags([*old.flag_codes, code]))


def _view_of(record: LineupEntryRecord, key: str) -> _View:
    return _View(
        key=key,
        player_name=record.player_name,
        source_player_id=record.source_player_id,
        role=record.role,
        shirt_number=record.shirt_number,
        position=record.position,
        codes=(),
    )


def _team_views(
    context: LineupMatchContext, records: Sequence[LineupEntryRecord]
) -> dict[str, list[_View]]:
    """The kept records of each team in source order, with usable shirt numbers."""
    by_team: dict[str, list[_View]] = {team: [] for team in context.team_ids}
    seen: dict[str, set[str]] = {team: set() for team in context.team_ids}
    numbers: dict[str, set[int]] = {team: set() for team in context.team_ids}
    duplicates: set[_Key] = set()
    for record in records:
        team = context.team_id_of(record.team_name)
        key = lineup_key(
            source_player_id=record.source_player_id,
            player_name=record.player_name,
            shirt_number=record.shirt_number,
        )
        if key in seen[team]:
            duplicates.add((team, key))
            continue
        seen[team].add(key)
        view = _view_of(record, key)
        number = view.shirt_number
        if number is not None:
            usable = SHIRT_RANGE[0] <= number <= SHIRT_RANGE[1] and number not in numbers[team]
            if usable:
                numbers[team].add(number)
            else:
                view = replace(
                    view,
                    shirt_number=None,
                    codes=(LineupFlagCode.LINEUP_SHIRT_NUMBER_UNUSABLE,),
                )
        by_team[team].append(view)
    for team, key in duplicates:
        by_team[team] = [
            replace(v, codes=(*v.codes, LineupFlagCode.LINEUP_DUPLICATE_ENTRY))
            if v.key == key
            else v
            for v in by_team[team]
        ]
    return by_team


def _differences(stored: StoredLineupEntry, view: _View) -> dict[LineupField, LineupFieldChange]:
    changes: dict[LineupField, LineupFieldChange] = {}
    if stored.player_name != view.player_name:
        changes[LineupField.PLAYER_NAME] = LineupFieldChange(
            LineupField.PLAYER_NAME, view.player_name
        )
    if stored.role is not view.role:
        changes[LineupField.ROLE] = LineupFieldChange(LineupField.ROLE, view.role)
    if stored.shirt_number != view.shirt_number:
        changes[LineupField.SHIRT_NUMBER] = LineupFieldChange(
            LineupField.SHIRT_NUMBER, view.shirt_number
        )
    if stored.position != view.position:
        changes[LineupField.POSITION] = LineupFieldChange(LineupField.POSITION, view.position)
    return changes


def _insert_changes(view: _View, shirt: int | None) -> tuple[LineupFieldChange, ...]:
    return (
        LineupFieldChange(LineupField.PLAYER_NAME, view.player_name),
        LineupFieldChange(LineupField.SOURCE_PLAYER_ID, view.source_player_id),
        LineupFieldChange(LineupField.ROLE, view.role),
        LineupFieldChange(LineupField.SHIRT_NUMBER, shirt),
        LineupFieldChange(LineupField.POSITION, view.position),
    )


def _blocked_cycle_breakers(blocked: dict[str, str]) -> set[str]:
    """`blocked` maps an entry that wants a number to the entry that holds it. For every pure
    cycle among them (a swap), the smallest key is returned: it writes no number first."""
    breakers: set[str] = set()
    done: set[str] = set()
    for start in sorted(blocked):
        path: list[str] = []
        node: str | None = start
        while node is not None and node in blocked and node not in done:
            if node in path:
                breakers.add(min(path[path.index(node) :]))
                break
            path.append(node)
            node = blocked[node]
        done.update(path)
    return breakers


def _shirt_plan(
    stored: dict[str, StoredLineupEntry],
    views: Sequence[_View],
    removed: set[str],
) -> tuple[dict[str, int | None], set[str], set[int]]:
    """The shirt numbers that may be written now for the entries of ONE team.

    Returns (shirt writes for stored entries: key -> new number, the keys whose number is withheld,
    the numbers that are occupied when the inserts run)."""
    occupied0 = {
        e.shirt_number: k
        for k, e in stored.items()
        if k not in removed and e.shirt_number is not None
    }
    wanted = {
        v.key: v.shirt_number
        for v in views
        if v.key in stored and stored[v.key].shirt_number != v.shirt_number
    }
    writes: dict[str, int | None] = {}
    blocked: dict[str, str] = {}
    for key, number in wanted.items():
        if number is None or number not in occupied0:
            writes[key] = number
        else:
            blocked[key] = occupied0[number]
    withheld = set(blocked)
    for key in _blocked_cycle_breakers(blocked):
        writes[key] = None
    occupied = set(occupied0)
    for key, number in writes.items():
        old = stored[key].shirt_number
        if old is not None:
            occupied.discard(old)
        if number is not None:
            occupied.add(number)
    return writes, withheld, occupied


def decide_lineup_update(
    context: LineupMatchContext,
    stored: Sequence[StoredLineupEntry],
    result: ParseResult[LineupEntryRecord],
    *,
    hold_state: LineupHoldState,
    now: datetime,
    settings: LineupUpdateSettings,
) -> LineupUpdateResult:
    """Decide what to do with the lineup of ONE source of ONE match. See the module text.

    `stored` holds the stored entries of the match, all sources (only the result's source is
    read). Raises `ValueError` for a naive `now`, a record of another source, a stored entry of a
    team that is not in the match, a repeated stored key, a record of an unknown team, and
    `LineupKeyError` (a `ValueError`) for a record that cannot get a key.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    source = result.source
    if any(record.source is not source for record in result.records):
        raise ValueError("every record must come from the given source")
    mine = [entry for entry in stored if entry.source is source]
    by_team: dict[str, dict[str, StoredLineupEntry]] = {team: {} for team in context.team_ids}
    for entry in mine:
        if entry.team_id not in by_team:
            raise ValueError("a stored entry names a team that is not in the match")
        if entry.lineup_key in by_team[entry.team_id]:
            raise ValueError("a stored key appears twice for this team and source")
        by_team[entry.team_id][entry.lineup_key] = entry

    availability = result.availability
    if availability is None:
        availability = LineupAvailability.OFFICIAL if result.records else LineupAvailability.ABSENT
    if availability is not LineupAvailability.OFFICIAL or not result.records:
        # Rule 1. Predicted, absent or empty: nothing is touched, the hold state is as it came.
        not_official = (LineupFlag(LineupFlagCode.LINEUP_NOT_OFFICIAL),)
        decisions = tuple(
            LineupDecision(e.team_id, e.lineup_key, LineupAction.NO_CHANGE, flags=not_official)
            for e in mine
        )
        return LineupUpdateResult(
            decisions=decisions,
            hold_state=hold_state,
            counts=LineupUpdateCounts(no_change=len(decisions)),
            availability=availability
            if availability is not LineupAvailability.OFFICIAL
            else LineupAvailability.ABSENT,
            flags=not_official,
        )

    views = _team_views(context, result.records)
    expiry = timedelta(seconds=settings.lineup_hold_expiry_seconds)
    own = [
        hold
        for hold in hold_state.holds
        if hold.match_id == context.match_id and hold.source is source
    ]
    others = [hold for hold in hold_state.holds if hold not in own]
    alive_holds = [hold for hold in own if now - hold.since <= expiry]
    expired_holds = [hold for hold in own if now - hold.since > expiry]
    expired_keys = {(h.team_id, key) for h in expired_holds for key in h.lineup_keys}
    alive = {(h.team_id, h.lineup_keys): h for h in alive_holds}
    run = _Round(context, source, now, settings, alive, expired_keys)
    removable = context.removal_allowed(now)
    record_order: list[_Key] = []
    missing_order: list[_Key] = []

    for team in context.team_ids:
        stored_team = by_team[team]
        team_views = views[team]
        new_keys = {view.key for view in team_views}
        missing = [key for key in stored_team if key not in new_keys]
        removed = _removals(run, team, missing, team_views, removable)
        writes, withheld, occupied = _shirt_plan(stored_team, team_views, removed)
        for view in team_views:
            key = (team, view.key)
            record_order.append(key)
            current = stored_team.get(view.key)
            if current is None:
                shirt = view.shirt_number
                codes = list(view.codes)
                if shirt is not None:
                    if shirt in occupied:
                        shirt = None
                        codes.append(LineupFlagCode.LINEUP_SHIRT_NUMBER_DEFERRED)
                    else:
                        occupied.add(shirt)
                run.decide(key, LineupAction.INSERT, codes, _insert_changes(view, shirt))
                continue
            diff = _differences(current, view)
            codes = list(view.codes)
            if LineupField.SHIRT_NUMBER in diff:
                if view.key in writes:
                    diff[LineupField.SHIRT_NUMBER] = LineupFieldChange(
                        LineupField.SHIRT_NUMBER, writes[view.key]
                    )
                    if writes[view.key] != view.shirt_number:
                        codes.append(LineupFlagCode.LINEUP_SHIRT_NUMBER_DEFERRED)
                else:
                    del diff[LineupField.SHIRT_NUMBER]
                if view.key in withheld:
                    codes.append(LineupFlagCode.LINEUP_SHIRT_NUMBER_DEFERRED)
            ordered = tuple(diff[f] for f in LineupField if f in diff)
            if ordered:
                run.decide(
                    key, LineupAction.UPDATE, [LineupFlagCode.LINEUP_CORRECTED, *codes], ordered
                )
            else:
                run.decide(key, LineupAction.NO_CHANGE, codes)
        missing_order.extend((team, key) for key in missing)
        _clear_dropped_holds(run, team, new_keys, set(stored_team))

    for key in sorted(expired_keys):
        if key not in run.decisions:
            run.decide(key, LineupAction.NO_CHANGE)

    order = list(record_order)
    order += [key for key in missing_order if key in run.decisions and key not in order]
    order += sorted(set(run.decisions) - set(order))
    decisions = tuple(run.decisions[key] for key in order)
    tally = Counter(decision.action for decision in decisions)
    counts = LineupUpdateCounts(
        inserted=tally[LineupAction.INSERT],
        updated=tally[LineupAction.UPDATE],
        removed=tally[LineupAction.REMOVE],
        held=tally[LineupAction.HOLD],
        no_change=tally[LineupAction.NO_CHANGE],
        expired=len(expired_holds),
        cleared=run.cleared,
    )
    incomplete = any(
        sum(1 for view in views[team] if view.role is LineupRole.STARTER) < MIN_STARTERS
        for team in context.team_ids
    )
    new_holds = sorted([*others, *run.holds.values()], key=lambda hold: hold.identity)
    return LineupUpdateResult(
        decisions=decisions,
        hold_state=LineupHoldState(holds=tuple(new_holds)),
        counts=counts,
        availability=LineupAvailability.OFFICIAL,
        flags=_flags([LineupFlagCode.LINEUP_INCOMPLETE] if incomplete else []),
    )


def _removals(
    run: _Round,
    team: str,
    missing: Sequence[str],
    views: Sequence[_View],
    removable: bool,
) -> set[str]:
    """Rules 5 and 6 for ONE team: holds and confirmed removals. Returns the confirmed keys."""
    if not missing:
        return set()
    starters = sum(1 for view in views if view.role is LineupRole.STARTER)
    mass = starters < MIN_STARTERS or len(missing) > MAX_REMOVED_PER_TEAM
    if mass:
        wanted = [(tuple(sorted(missing)), (LineupFlagCode.LINEUP_MASS_REMOVAL,))]
        confirm = run.settings.lineup_mass_removal_confirm_polls
    else:
        wanted = [((key,), (LineupFlagCode.LINEUP_PLAYER_MISSING,)) for key in sorted(missing)]
        confirm = run.settings.lineup_removal_confirm_polls
    confirmed: set[str] = set()
    for keys, codes in wanted:
        identity = (team, keys)
        existing = run.alive.get(identity)
        agreeing = existing is not None and existing.flags == codes
        replaced = (existing is not None and not agreeing) or any(
            other.team_id == team
            and other.lineup_keys != keys
            and set(other.lineup_keys) & set(keys)
            for other in run.alive.values()
        )
        shrank = [] if removable else [LineupFlagCode.LINEUP_SHRANK_AFTER_KICKOFF]
        if existing is not None and agreeing:
            polls = existing.agreeing_polls + 1
            if polls >= confirm and removable:
                run.alive.pop(identity)
                for key in keys:
                    run.decide((team, key), LineupAction.REMOVE, codes)
                confirmed.update(keys)
                continue
            run.holds[identity] = replace(existing, agreeing_polls=polls)
            extra = [LineupFlagCode.HOLD_PENDING, *shrank]
        else:
            run.holds[identity] = PendingLineupHold(
                match_id=run.context.match_id,
                source=run.source,
                team_id=team,
                lineup_keys=keys,
                flags=codes,
                since=run.now,
                agreeing_polls=1,
            )
            extra = [*shrank, *([LineupFlagCode.HOLD_RESTARTED] if replaced else [])]
        run.alive.pop(identity, None)
        for key in keys:
            run.decide((team, key), LineupAction.HOLD, [*codes, *extra])
    return confirmed


def _clear_dropped_holds(run: _Round, team: str, new_keys: set[str], stored_keys: set[str]) -> None:
    """Holds of this team that nothing renewed: the player is back (or gone from the table).
    Each is dropped with `hold_cleared` on the decisions of its keys."""
    held_now = {key for (t, keys) in run.holds if t == team for key in keys}
    for identity in [i for i in run.alive if i[0] == team]:
        hold = run.alive.pop(identity)
        if all(key in held_now for key in hold.lineup_keys):
            continue
        run.cleared += 1
        for key in hold.lineup_keys:
            if key in held_now:
                continue
            if key in new_keys or key not in stored_keys:
                run.add_code((team, key), LineupFlagCode.HOLD_CLEARED)
