"""Flashscore match events parse function (A13b step 2): raw response -> A06b event records.

`parse_match_events` only assembles the existing pieces: the A13 raw reader, the A13b step 1 kind
table, goal reason table, minute parsing and team side. Pure: no I/O, no network, no clock, no
logging. The match id and the two team names are not read from the body for the records, so the
caller binds them (for example with `functools.partial`), as the A06b contract says. The `dlie2`
body has no match id at all.

RULES (docs/BUILD_LOG.md, "A13b step 2")
- Source order: an event sits where its main entry sits in the file (goal, card, or the
  `SubstitutionIn` entry). The file is ordered by team and player, NOT by time.
- A goal takes its assist from the assist entry whose `linkedIncidents` holds the goal's id.
- A substitution is the `SubstitutionIn` and `SubstitutionOut` entries that point at each other.
  Minute and id come from the `SubstitutionIn` entry.
- Player names are the holder's `listName`.
- Skipped, counted in `skipped` and named by position in `warnings`: an unrecognised kind, a goal
  with unrecognised reasons, the assist of a skipped goal, and a non-incident marker.
- A known kind with a broken part raises `SourceFormatError` naming the position, never content.

HARDENING (A13c step 1, docs/BUILD_LOG.md, "A13c step 1: parser hardening"). The mapping above is
unchanged. Added, in the order the checks run:
1. EMPTY BODY or HTTP 204: a valid empty result (A06b: `answer_is_empty`, match detail).
1b. CONTENT TYPE (A13c step 2): a `content-type` header whose media type is not JSON raises
   `SourceFormatError`; a missing header is accepted (the fixtures parser's rule).
2. ANY BODY THAT IS NOT THE EXPECTED JSON raises `SourceFormatError`: not JSON text, not UTF-8,
   too deeply nested, not an object, no `data.findEventById.eventParticipants` list, a top-level
   `errors` key (UNVERIFIED for Flashscore). A made-up stale-query answer (an error object, `{}`,
   an HTML page) ends here. Truncation: every proper prefix of the one JSON object is invalid
   JSON, so a cut body always ends here (no plausibility guard is needed or invented).
3. STRUCTURE (`events_checks.check_participants`): no participant, a participant that is not an
   object, has no `lineup.players` list or a side other than HOME or AWAY (or a side twice), a
   player without an `incidents` list: raise, naming positions. Never a half result.
4. MARKERS: an item with a known kind but no `incident` object, or with an `incident` object but
   no readable kind, raises (naming its item index). Any other non-incident item is counted.
5. DUPLICATES: the same incident id twice: the FIRST entry is kept, each later one is dropped,
   one warning per dropped entry: `duplicate incident id '<id>': kept the entry at position <a>,
   dropped the entry at position <b>` (the fixtures parser's form). A dropped copy of a known
   kind is still checked (minute, side), so a broken copy raises. Entries without an id are never
   merged. Dropped copies are not counted in `skipped`.
6. KNOWN INCIDENT WITHOUT A REQUIRED PART raises, naming the position. Required: goal: id, minute,
   side, player name, `reasons` list; card: id, minute, side, player name; substitution: the
   `SubstitutionIn` id, minute, side, player name, `playerOutId` and the holder id, and its
   `SubstitutionOut` partner with player name, minute, `playerInId`, same side.
7. SANITY: a substitution whose player on is the player off raises (both positions named). A minute
   above `MAX_PLAUSIBLE_MINUTE` keeps the event and adds a warning. More than `MAX_GOALS_PER_SIDE`
   goal events for one side raises.
8. ZERO INCIDENTS in a well-formed answer: an empty result, not an error.
"""

from collections.abc import Sequence
from typing import Final

from pydantic import ValidationError

from fanfeed.domain.common import same_name
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.events_checks import (
    check_content_type,
    check_goal_counts,
    check_participants,
    minute_warning,
    shown,
)
from fanfeed.sources.flashscore.incident_kinds import (
    IncidentKindRow,
    IncidentRole,
    lookup_incident_kind,
    map_goal_reasons,
)
from fanfeed.sources.flashscore.incident_minute import parse_incident_minute
from fanfeed.sources.flashscore.incident_side import AWAY_SIDE, HOME_SIDE, resolve_team_name
from fanfeed.sources.flashscore.incidents_reader import (
    RawIncidentEntries,
    RawIncidentEntry,
    read_raw_incident_entries,
)
from fanfeed.sources.flashscore.pq_answer import dig
from fanfeed.sources.parsing import (
    Capability,
    ParseResult,
    answer_is_empty,
    build_result,
    changed_format,
    empty_result,
)
from fanfeed.sources.records import CardRecord, EventRecord, GoalRecord, SubstitutionRecord

type _Known = tuple[RawIncidentEntry, IncidentKindRow]

_PAIRED_ROLES: Final = {
    IncidentRole.SUBSTITUTION_ON: IncidentRole.SUBSTITUTION_OFF,
    IncidentRole.SUBSTITUTION_OFF: IncidentRole.SUBSTITUTION_ON,
}


def _broken(raw: RawResponse, position: int, problem: str) -> SourceFormatError:
    return changed_format(raw.source, f"incident entry at position {position}: {problem}")


def _required(raw: RawResponse, entry: RawIncidentEntry, value: str | None, what: str) -> str:
    if value is None or not value.strip():
        raise _broken(raw, entry.position, f"the {what} is missing")
    return value


def _check_team_names(raw: RawResponse, participants: list[object], home: str, away: str) -> None:
    """Where the answer names a team, it must be the name the caller passed for that side."""
    expected = {HOME_SIDE: home, AWAY_SIDE: away}
    for position, participant in enumerate(participants):
        side = dig(participant, "type", "side")
        name = dig(participant, "name")
        wanted = expected.get(side) if isinstance(side, str) else None
        if wanted is not None and name is not None and name != wanted:
            raise changed_format(
                raw.source, f"participant at position {position}: the team name does not match"
            )


def _check_markers(raw: RawResponse, reading: RawIncidentEntries) -> None:
    """A known kind without its incident data, or incident data without a kind, is broken."""
    for marker in reading.markers:
        if marker.typename is not None and lookup_incident_kind(marker.typename).row is not None:
            problem = "a known kind without incident data"
        elif marker.typename is None and marker.has_incident:
            problem = "incident data without a readable kind"
        else:
            continue
        raise changed_format(raw.source, f"incident item at index {marker.item_index}: {problem}")


def _check_dropped_copy(raw: RawResponse, entry: RawIncidentEntry, teams: tuple[str, str]) -> None:
    """A later copy of an id is dropped, but a broken one is an error, never dropped silently."""
    if lookup_incident_kind(entry.typename).row is None:
        return
    parse_incident_minute(entry.minute, entry.position)
    resolve_team_name(entry.participant_side, entry.position, *teams)


def _is_partner(first: RawIncidentEntry, second: RawIncidentEntry) -> bool:
    """`first` is the SubstitutionIn and `second` the SubstitutionOut entry of one change."""
    return (
        first.participant_side == second.participant_side
        and first.player_out_id is not None
        and first.player_out_id == second.holder_id
        and second.player_in_id is not None
        and second.player_in_id == first.holder_id
    )


def _partner(raw: RawResponse, known: _Known, others: Sequence[_Known]) -> RawIncidentEntry:
    """The one other half of a substitution entry. None or more than one is a broken entry."""
    entry, row = known
    found = [
        other
        for other, other_row in others
        if other_row.role is _PAIRED_ROLES[row.role]
        and (
            _is_partner(entry, other)
            if row.role is IncidentRole.SUBSTITUTION_ON
            else _is_partner(other, entry)
        )
    ]
    if len(found) != 1:
        raise _broken(raw, entry.position, "the substitution does not have exactly one partner")
    return found[0]


def _record(
    raw: RawResponse,
    known: _Known,
    others: Sequence[_Known],
    match_id: str,
    teams: tuple[str, str],
) -> tuple[EventRecord, list[str]]:
    """The event for a goal, card or SubstitutionIn entry, and the warning lines that are due."""
    entry, row = known
    clock = parse_incident_minute(entry.minute, entry.position)
    team = resolve_team_name(entry.participant_side, entry.position, *teams)
    event_id = _required(raw, entry, entry.id, "incident id")
    player = _required(raw, entry, entry.holder_list_name, "player name")
    common = {
        "source": raw.source,
        "fetched_at": raw.fetched_at,
        "match_id": match_id,
        "minute": clock.minute,
        "added_time": clock.added_time,
        "team_name": team,
        "source_event_id": event_id,
    }
    warnings: list[str] = []
    flag = minute_warning(entry.position, clock.minute)
    if flag is not None:
        warnings.append(flag)
    fields: dict[str, object]
    model: type[GoalRecord] | type[CardRecord] | type[SubstitutionRecord]
    if row.role is IncidentRole.GOAL:
        assists = [
            other
            for other, other_row in others
            if other_row.role is IncidentRole.GOAL_ASSIST
            and event_id in (other.linked_incidents or ())
        ]
        if len(assists) > 1:
            raise _broken(raw, entry.position, "the goal has more than one assist")
        assist: str | None = None
        if assists:
            if assists[0].participant_side != entry.participant_side:
                raise _broken(raw, assists[0].position, "the assist is on the other side")
            assist = _required(raw, assists[0], assists[0].holder_list_name, "player name")
        model = GoalRecord
        fields = {"player_name": player, "assist_player_name": assist}
    elif row.role is IncidentRole.CARD:
        model = CardRecord
        fields = {"player_name": player, "colour": row.card_colour}
    else:
        off = _partner(raw, known, others)
        off_clock = parse_incident_minute(off.minute, off.position)
        if off_clock != clock:
            warnings.append(
                f"substitution minutes differ: positions {entry.position} and {off.position},"
                " the minute of the player coming on was used"
            )
        model = SubstitutionRecord
        off_name = _required(raw, off, off.holder_list_name, "player name")
        if (entry.holder_id is not None and entry.holder_id == off.holder_id) or same_name(
            player, off_name
        ):
            raise _broken(
                raw,
                entry.position,
                f"the player coming on is the player going off (positions {entry.position}"
                f" and {off.position})",
            )
        fields = {"player_on_name": player, "player_off_name": off_name}
    record: EventRecord | None = None
    try:
        record = model.model_validate(common | fields)
    except ValidationError:
        record = None
    if record is None:
        # Raised outside the `except` block: the validation error holds body values.
        raise _broken(raw, entry.position, "the event record was refused")
    return record, warnings


def parse_match_events(
    raw: RawResponse, *, match_id: str, home_team_name: str, away_team_name: str
) -> ParseResult[EventRecord]:
    """Parse a Flashscore `dlie2` answer into event records. Pure: see the module text."""
    if answer_is_empty(raw, Capability.MATCH_DETAIL):
        return empty_result(raw)
    check_content_type(raw)
    reading = read_raw_incident_entries(raw)
    participants = check_participants(raw)
    _check_team_names(raw, participants, home_team_name, away_team_name)
    _check_markers(raw, reading)
    teams = (home_team_name, away_team_name)

    first_at: dict[str, int] = {}
    entries: list[RawIncidentEntry] = []
    notes: dict[int, str] = {}
    for entry in reading.entries:
        kept_at = first_at.get(entry.id) if entry.id is not None else None
        if kept_at is not None and entry.id is not None:
            _check_dropped_copy(raw, entry, teams)
            notes[entry.position] = (
                f"duplicate incident id {shown(entry.id)}: kept the entry at position "
                f"{kept_at}, dropped the entry at position {entry.position}"
            )
            continue
        if entry.id is not None:
            first_at[entry.id] = entry.position
        entries.append(entry)

    known: list[_Known] = []
    skipped: dict[int, str] = {}
    skipped_ids: set[str] = set()
    for entry in entries:
        row = lookup_incident_kind(entry.typename).row
        reason: str | None = None
        if row is None:
            reason = "unrecognised incident kind"
        elif row.role is IncidentRole.GOAL:
            if entry.reasons is None:
                raise _broken(raw, entry.position, "the goal reasons are missing")
            if map_goal_reasons(entry.reasons) is None:
                reason = "unrecognised goal reasons"
        if row is not None and reason is None:
            known.append((entry, row))
            continue
        skipped[entry.position] = f"skipped entry at position {entry.position}: {reason}"
        if entry.id is not None:
            skipped_ids.add(entry.id)

    goal_ids = {entry.id for entry, row in known if row.role is IncidentRole.GOAL}
    records: list[EventRecord] = []
    warnings: list[str] = []
    goals_by_side: dict[str, int] = {}
    for entry, row in known:
        if row.role is IncidentRole.GOAL_ASSIST:
            linked = set(entry.linked_incidents or ())
            if linked & goal_ids:
                # Checked here too, so an assist is validated like every other entry.
                parse_incident_minute(entry.minute, entry.position)
            elif linked & skipped_ids:
                skipped[entry.position] = (
                    f"skipped entry at position {entry.position}: assist of a skipped incident"
                )
            else:
                raise _broken(raw, entry.position, "the assist has no goal")
        elif row.role is IncidentRole.SUBSTITUTION_OFF:
            # Its partner builds the event; an OUT entry without one must not vanish.
            _partner(raw, (entry, row), known)
        else:
            record, record_warnings = _record(raw, (entry, row), known, match_id, teams)
            records.append(record)
            warnings.extend(record_warnings)
            if row.role is IncidentRole.GOAL and entry.participant_side is not None:
                side = entry.participant_side
                goals_by_side[side] = goals_by_side.get(side, 0) + 1
    check_goal_counts(raw, goals_by_side)

    notes.update(skipped)
    lines = [notes[position] for position in sorted(notes)]
    if reading.skipped_markers:
        lines.append(f"skipped {reading.skipped_markers} items that are not incident entries")
    return build_result(
        raw,
        records,
        skipped=len(skipped) + reading.skipped_markers,
        warnings=lines + warnings,
    )
