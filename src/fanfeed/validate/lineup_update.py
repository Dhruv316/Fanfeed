"""The lineup update rules (A14a step 2): `decide_lineup_update`. PURE.

No I/O, no clock (only `now`), no randomness; inputs are never changed.

1. Not official (predicted, absent, no records, or a team that is not in the match): nothing is
   written. A pending removal is neither confirmed nor cleared, but it still expires.
2. New players are inserted and changed fields updated at once.
3. A stored player who is missing is HELD per team. It is removed only after the configured number
   of agreeing polls, while the status is not_started AND `now` is before the kickoff.
4. Mass removal (more than `MAX_DIRECT_REMOVALS` players, or fewer than eleven starters left):
   one more poll is needed. Nothing of that team is removed before.
5. A different set of missing players starts a new round. A poll at the same `now` as the last
   counted one does not count again. A hold older than the expiry is dropped, and the same poll
   is then judged afresh.
6. A shirt number shared inside the answer, or still used by a held player, is written as empty
   (the database allows a number once per team). A later poll fills it in.

Decisions are in the order to apply them: removals, then the answer's players in source order,
then holds.
"""

from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from typing import Final

from fanfeed.config.lineup_update import LineupUpdateSettings
from fanfeed.domain.enums import LineupRole, MatchStatus
from fanfeed.sources.flashscore.lineups_checks import EXPECTED_STARTERS
from fanfeed.sources.parsing import LineupAvailability, ParseResult
from fanfeed.sources.records import LineupEntryRecord
from fanfeed.validate.lineup_identity import lineup_keys
from fanfeed.validate.lineup_update_flags import LineupFlag, LineupFlagCode
from fanfeed.validate.lineup_update_types import (
    LineupAction,
    LineupCounts,
    LineupDecision,
    LineupField,
    LineupFieldChange,
    LineupHoldState,
    LineupMatchContext,
    LineupPendingRemoval,
    LineupUpdateResult,
    StoredLineupEntry,
)

# More removals than this of one team at once are a mass removal.
MAX_DIRECT_REMOVALS: Final = 3

_Entries = dict[str, StoredLineupEntry]


def _flags(*codes: LineupFlagCode) -> tuple[LineupFlag, ...]:
    return tuple(LineupFlag(code) for code in codes)


def _wanted_entries(
    context: LineupMatchContext,
    response: ParseResult[LineupEntryRecord],
    seen_flags: list[LineupFlagCode],
) -> tuple[list[StoredLineupEntry], int]:
    """The answer's players in source order, and how many records were left out."""
    teams = {
        context.home_team_name: context.home_team_id,
        context.away_team_name: context.away_team_id,
    }
    wanted: dict[tuple[str, str], StoredLineupEntry] = {}
    dropped = 0
    for record, key in zip(response.records, lineup_keys(response.records), strict=True):
        team_id = teams[record.team_name]
        if (team_id, key) in wanted:
            seen_flags.append(LineupFlagCode.DUPLICATE_KEY)
            dropped += 1
            continue
        wanted[(team_id, key)] = StoredLineupEntry(
            key=key,
            team_id=team_id,
            role=record.role,
            shirt_number=record.shirt_number,
            position=record.position,
            player_name=record.player_name,
            source_player_id=record.source_player_id,
            source=response.source,
        )
    return list(wanted.values()), dropped


def _changes(old: StoredLineupEntry, new: StoredLineupEntry) -> tuple[LineupFieldChange, ...]:
    pairs = (
        (LineupField.ROLE, old.role, new.role),
        (LineupField.SHIRT_NUMBER, old.shirt_number, new.shirt_number),
        (LineupField.POSITION, old.position, new.position),
        (LineupField.PLAYER_NAME, old.player_name, new.player_name),
    )
    return tuple(LineupFieldChange(name, value) for name, was, value in pairs if was != value)


def decide_lineup_update(
    context: LineupMatchContext,
    stored: Sequence[StoredLineupEntry],
    response: ParseResult[LineupEntryRecord],
    hold_state: LineupHoldState,
    *,
    now: datetime,
    settings: LineupUpdateSettings,
) -> LineupUpdateResult:
    """Decide what one source's answer changes for one match. See the module text."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    source = response.source
    team_ids = (context.home_team_id, context.away_team_id)
    names = {context.home_team_name, context.away_team_name}
    seen_flags: list[LineupFlagCode] = []

    own: dict[str, _Entries] = {team_id: {} for team_id in team_ids}
    ignored = 0
    for entry in stored:
        if entry.source != source or entry.team_id not in own:
            ignored += 1
            seen_flags.append(LineupFlagCode.FOREIGN_ENTRY)
            continue
        if entry.key in own[entry.team_id]:
            raise ValueError("two stored entries have the same team and key")
        own[entry.team_id][entry.key] = entry

    other_holds: list[LineupPendingRemoval] = []
    active: dict[str, LineupPendingRemoval] = {}
    expired = 0
    for hold in hold_state.pending:
        if hold.match_id != context.match_id or hold.source != source:
            other_holds.append(hold)
        elif (now - hold.since).total_seconds() > settings.lineup_hold_expiry_seconds:
            expired += len(hold.keys)
            seen_flags.append(LineupFlagCode.HOLD_EXPIRED)
        else:
            active[hold.team_id] = hold

    unknown = [r for r in response.records if r.team_name not in names]
    official = response.availability in (None, LineupAvailability.OFFICIAL)
    if unknown or not official or not response.records:
        seen_flags.append(LineupFlagCode.UNKNOWN_TEAM if unknown else LineupFlagCode.NOT_OFFICIAL)
        untouched = tuple(
            LineupDecision(LineupAction.NO_CHANGE, team_id, key)
            for team_id in team_ids
            for key in own[team_id]
        )
        return LineupUpdateResult(
            decisions=untouched,
            hold_state=LineupHoldState((*other_holds, *active.values())),
            counts=LineupCounts(
                unchanged=len(untouched), expired=expired, ignored=ignored + len(unknown)
            ),
            flags=tuple(dict.fromkeys(seen_flags)),
        )

    wanted, dropped = _wanted_entries(context, response, seen_flags)
    removable = context.status is MatchStatus.NOT_STARTED and now < context.kickoff_utc
    removals: list[LineupDecision] = []
    holds: list[LineupDecision] = []
    pending = list(other_holds)
    cleared: set[tuple[str, str]] = set()
    blocked: dict[str, set[int]] = {team_id: set() for team_id in team_ids}

    for team_id in team_ids:
        team_wanted = [entry for entry in wanted if entry.team_id == team_id]
        starters = sum(entry.role is LineupRole.STARTER for entry in team_wanted)
        if starters < EXPECTED_STARTERS:
            seen_flags.append(LineupFlagCode.INCOMPLETE)
        present = {entry.key for entry in team_wanted}
        missing = [key for key in own[team_id] if key not in present]
        previous = active.get(team_id)
        if previous is not None:
            cleared.update((team_id, key) for key in previous.keys if key in present)
        if not missing:
            continue

        keys = tuple(sorted(missing))
        same = previous if previous is not None and previous.keys == keys else None
        mass = (
            len(keys) > MAX_DIRECT_REMOVALS
            or starters < EXPECTED_STARTERS
            or (same is not None and same.mass)
        )
        since = now if same is None else same.since
        last_seen = now
        if not removable:
            polls = 0
        elif same is None:
            polls = 1
        elif now > same.last_seen:
            polls = same.polls + 1
        else:
            polls, last_seen = same.polls, same.last_seen

        codes = [LineupFlagCode.MASS_REMOVAL if mass else LineupFlagCode.PLAYER_MISSING]
        if not removable:
            codes.append(LineupFlagCode.SHRANK_AFTER_KICKOFF)
        seen_flags.extend(codes)
        flags = _flags(*codes)
        needed = settings.lineup_removal_confirm_polls + int(mass)

        if removable and polls >= needed:
            removals.extend(
                LineupDecision(LineupAction.REMOVE, team_id, key, flags=flags) for key in missing
            )
            continue
        holds.extend(
            LineupDecision(LineupAction.HOLD, team_id, key, flags=flags) for key in missing
        )
        pending.append(
            LineupPendingRemoval(
                context.match_id, source, team_id, keys, since, last_seen, polls, mass
            )
        )
        blocked[team_id].update(
            number for key in missing if (number := own[team_id][key].shirt_number) is not None
        )

    numbers = Counter((e.team_id, e.shirt_number) for e in wanted if e.shirt_number is not None)
    players: list[LineupDecision] = []
    for entry in wanted:
        codes = []
        if (entry.team_id, entry.key) in cleared:
            codes.append(LineupFlagCode.HOLD_CLEARED)
        empty: LineupFlagCode | None = None
        if entry.shirt_number is not None:
            if numbers[(entry.team_id, entry.shirt_number)] > 1:
                empty = LineupFlagCode.DUPLICATE_NUMBER
            elif entry.shirt_number in blocked[entry.team_id]:
                empty = LineupFlagCode.NUMBER_BLOCKED
        if empty is not None:
            codes.append(empty)
            entry = StoredLineupEntry(
                entry.key,
                entry.team_id,
                entry.role,
                None,
                entry.position,
                entry.player_name,
                entry.source_player_id,
                entry.source,
            )
        seen_flags.extend(codes)
        flags = _flags(*codes)
        old = own[entry.team_id].get(entry.key)
        if old is None:
            decision = LineupDecision(
                LineupAction.INSERT, entry.team_id, entry.key, entry=entry, flags=flags
            )
        else:
            changes = _changes(old, entry)
            action = LineupAction.UPDATE if changes else LineupAction.NO_CHANGE
            decision = LineupDecision(
                action, entry.team_id, entry.key, changes=changes, flags=flags
            )
        players.append(decision)

    decisions = (*removals, *players, *holds)
    totals = Counter(decision.action for decision in decisions)
    return LineupUpdateResult(
        decisions=decisions,
        hold_state=LineupHoldState(tuple(pending)),
        counts=LineupCounts(
            inserted=totals[LineupAction.INSERT],
            updated=totals[LineupAction.UPDATE],
            removed=totals[LineupAction.REMOVE],
            unchanged=totals[LineupAction.NO_CHANGE],
            held=totals[LineupAction.HOLD],
            cleared=len(cleared),
            expired=expired,
            ignored=ignored + dropped,
        ),
        flags=tuple(dict.fromkeys(seen_flags)),
    )
