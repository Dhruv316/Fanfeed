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
"""

from collections.abc import Sequence
from typing import Final

from pydantic import ValidationError

from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.incident_kinds import (
    IncidentKindRow,
    IncidentRole,
    lookup_incident_kind,
    map_goal_reasons,
)
from fanfeed.sources.flashscore.incident_minute import parse_incident_minute
from fanfeed.sources.flashscore.incident_side import AWAY_SIDE, HOME_SIDE, resolve_team_name
from fanfeed.sources.flashscore.incidents_reader import RawIncidentEntry, read_raw_incident_entries
from fanfeed.sources.flashscore.pq_answer import (
    DATA_KEY,
    EVENT_KEY,
    PARTICIPANTS_KEY,
    decode_answer,
    dig,
    list_of,
)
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


def _check_team_names(raw: RawResponse, home: str, away: str) -> None:
    """Where the answer names a team, it must be the name the caller passed for that side."""
    expected = {HOME_SIDE: home, AWAY_SIDE: away}
    participants = list_of(dig(decode_answer(raw), DATA_KEY, EVENT_KEY, PARTICIPANTS_KEY))
    for position, participant in enumerate(participants or []):
        side = dig(participant, "type", "side")
        name = dig(participant, "name")
        wanted = expected.get(side) if isinstance(side, str) else None
        if wanted is not None and name is not None and name != wanted:
            raise changed_format(
                raw.source, f"participant at position {position}: the team name does not match"
            )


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
) -> tuple[EventRecord, str | None]:
    """The event for a goal, card or SubstitutionIn entry, and a warning line if one is due."""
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
    warning: str | None = None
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
            warning = (
                f"substitution minutes differ: positions {entry.position} and {off.position},"
                " the minute of the player coming on was used"
            )
        model = SubstitutionRecord
        off_name = _required(raw, off, off.holder_list_name, "player name")
        fields = {"player_on_name": player, "player_off_name": off_name}
    record: EventRecord | None = None
    try:
        record = model.model_validate(common | fields)
    except ValidationError:
        record = None
    if record is None:
        # Raised outside the `except` block: the validation error holds body values.
        raise _broken(raw, entry.position, "the event record was refused")
    return record, warning


def parse_match_events(
    raw: RawResponse, *, match_id: str, home_team_name: str, away_team_name: str
) -> ParseResult[EventRecord]:
    """Parse a Flashscore `dlie2` answer into event records. Pure: see the module text."""
    if answer_is_empty(raw, Capability.MATCH_DETAIL):
        return empty_result(raw)
    reading = read_raw_incident_entries(raw)
    _check_team_names(raw, home_team_name, away_team_name)

    known: list[_Known] = []
    skipped: dict[int, str] = {}
    skipped_ids: set[str] = set()
    for entry in reading.entries:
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
    teams = (home_team_name, away_team_name)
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
            record, warning = _record(raw, (entry, row), known, match_id, teams)
            records.append(record)
            if warning is not None:
                warnings.append(warning)

    lines = [skipped[position] for position in sorted(skipped)]
    if reading.skipped_markers:
        lines.append(f"skipped {reading.skipped_markers} items that are not incident entries")
    return build_result(
        raw,
        records,
        skipped=len(skipped) + reading.skipped_markers,
        warnings=lines + warnings,
    )
