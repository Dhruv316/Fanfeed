"""365Scores match events parse function (A17b step 2): raw response -> A06b event records.

`parse_scores365_match_events` only ASSEMBLES existing pieces, as the Flashscore
`parse_match_events` does:
- the raw entries come from `read_game_detail` (A17 step 4 part 1);
- the kind comes from `lookup_event_kind` (A17b step 1);
- the minute comes from `read_event_minute` (A17b step 1);
- the team comes from `resolve_team_name` (A17b step 1);
- the result is built with `build_result`, so source, fetched_at (from the raw response, never the
  clock) and the SHA-256 of the raw body follow the A06b contract.
Pure: no network, no clock, no file reads, no logging, no global state. The function has its own
name so that it does not clash with the Flashscore `parse_match_events`.

THE MATCH. The game data holds the game id, both team ids and both team names, so nothing about
the match has to be bound by the caller. `match_id` is the game `id` as text. The team names are
the payload names; the optional `home_team_name` and `away_team_name` of the caller are only a
cross-check and must be exactly equal to the payload names (the step 1 team side rule). Where the
payload has no name, the caller's name is used.

THE RECORD FIELDS (observed in samples: docs/BUILD_LOG.md, "A17b step 2"):
- Goal: `player_name` and `source_player_id` from `playerId`; the assist from `extraPlayers[0]`
  (name and id), None when the key is missing (a penalty goal) or empty. A penalty goal is an
  ordinary goal record (step 1 decision). More than one extra player: only the first is the
  assist, and a warning says so (never observed).
- Card: `player_name`, `source_player_id`, `colour` from the table (yellow).
- Substitution: the player on is `playerId`, the player off is `extraPlayers[0]` (step 1).
- `minute` and `added_time`: `gameTime` and `addedTime` (`90.0` and 5 is minute 90, added time 5).
- `team_name`: the name of the side whose id is `competitorId`.
- `source_event_id`: ALWAYS None. No sample event has an incident id. `order` (1..n over all events
  of the game) and `num` (a count inside kind and team) are positions in the list, not ids; whether
  `order` stays the same between two polls of one game is UNVERIFIED, so it is not used as an id.
- The A06b event records have no field for the raw kind text, so none is carried. The raw type
  ids of every skipped entry are in its warning.

WHAT IS SKIPPED AND COUNTED (`ParseResult.skipped`, one warning line per entry, in source order):
- an UNRECOGNISED event kind (any pair not in the step 1 table, for example the VAR event
  `Goal Disallowed`, and every kind the samples do not show): never guessed, never fatal;
- a CARD with `notInPlay` true (observed once: the yellow card of a coach in the live sample;
  the coach's member entry has `jerseyNumber` -1). A coach is not a player, so no card record is
  made. Meaning of `notInPlay` UNVERIFIED beyond that one event;
- the reader's non-event items, counted as well (observed: 0).

WHAT RAISES (`SourceFormatError`; the text names the entry's position and never holds a value):
- the reader's own errors (structure not recognised) pass through unchanged;
- an unreadable minute (`Scores365MinuteError`), a team id that is neither side, no usable team
  name or a payload name that differs from the caller's (`Scores365SideError`);
- `Scores365EventError`: a known kind without a required part (the player's name, the player off
  of a substitution), `notInPlay` on a goal or substitution (a form no sample shows), or a record
  that the model refuses.
Per entry the order is: kind, (skip), not-in-play, minute, team, players, record. The first
failing entry stops the parse: never a partial result.

HARDENING (A17c step 3, docs/BUILD_LOG.md). The A17b mapping above is unchanged.
1. ANSWER. `answer_checks.open_answer` runs first, with `Capability.MATCH_DETAIL`: HTTP 204 and
   an empty or whitespace body give a valid empty result (A06b table, as the Flashscore events
   parser); a wrong content type, a body that is not one JSON object (every cut document), an
   update answer or no `game` object raise. No plausibility guard is needed for truncation.
2. ZERO EVENTS. `"events": []` is a valid empty result. A missing `events` key still raises.
3. LOST KIND. An event object with `competitorId`, `playerId` or `gameTime` but no whole-number
   `eventType.id` raises (step `fields`). It is never dropped as a "not an event" item.
4. SAME PLAYER on and off: raises (step `record`, the record model's rule).
5. MINUTE above MAX_PLAUSIBLE_MINUTE (130, as for Flashscore and live state): kept, one warning.
   Samples: event minutes up to 90, added time kept apart, no extra time.
6. GOALS of one side above MAX_GOALS_PER_SIDE (25; samples: at most 6): kept, one warning.
7. DUPLICATES. The source gives no event id (see `source_event_id` above), and events without an
   id are never merged, so identical entries all stay. `order` is not used as an id.
"""

from collections import Counter
from collections.abc import Mapping
from typing import Final, Literal

from pydantic import ValidationError

from fanfeed.domain.enums import CardColour, EventType, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import (
    Capability,
    ParseResult,
    build_result,
    empty_result,
)
from fanfeed.sources.records import CardRecord, EventRecord, GoalRecord, SubstitutionRecord
from fanfeed.sources.scores365.answer_checks import open_answer
from fanfeed.sources.scores365.answer_format import (
    list_of,
    mapping_of,
    whole_number_of,
)
from fanfeed.sources.scores365.event_kinds import (
    SEEN_BUT_UNMAPPED_EVENT_KINDS,
    EventKindRow,
    lookup_event_kind,
)
from fanfeed.sources.scores365.event_minute import read_event_minute
from fanfeed.sources.scores365.event_side import resolve_team_name
from fanfeed.sources.scores365.game_detail_reader import (
    EVENTS_KEY,
    GAME_KEY,
    RawGameDetail,
    RawGameEvent,
    read_game_detail,
)

EventStep = Literal["fields", "flags", "record"]

# Bounds of rules 5 and 6, the same values as the Flashscore events checks.
MAX_PLAUSIBLE_MINUTE: Final = 130
MAX_GOALS_PER_SIDE: Final = 25
# An item with one of these keys is an event that lost its kind, not a marker.
_EVENT_LOOKING_KEYS: Final = ("competitorId", "playerId", "gameTime")


class Scores365EventError(SourceFormatError, ValueError):
    """One event entry could not be turned into a record. `position` is the entry's position
    among the event entries and `step` the step that failed. The text never holds the body or a
    value of the entry."""

    def __init__(self, source: Source, message: str, position: int, step: EventStep) -> None:
        super().__init__(source, message)
        # Passing every value keeps the error picklable and copyable.
        self.args = (source, message, position, step)
        self.position = position
        self.step: EventStep = step


def _error(position: int, step: EventStep, what: str) -> Scores365EventError:
    message = f"entry {position}, step {step}: {what}"
    return Scores365EventError(Source.SCORES365, message, position, step)


def _kind_text(event: RawGameEvent) -> str:
    """Only whole numbers: the raw ids. Names are body text and are never put in a line."""
    return f"type id {event.event_type_id}, sub type id {event.event_sub_type_id}"


def _player(event: RawGameEvent) -> tuple[str, str]:
    """The name and the source id (as text) of the player of the entry. Raises (`fields`)."""
    name = event.player_name
    if event.player_id is None or name is None or not name.strip():
        raise _error(event.position, "fields", "the player or the player's name is missing")
    return name, str(event.player_id)


def _extra(event: RawGameEvent, what: str) -> tuple[str | None, str | None, list[str]]:
    """The first extra player as (name, id as text), and a warning line when there are more.

    The name is None when the id has no member. Both are None without extra players.
    """
    ids = event.extra_player_ids
    if not ids:
        return None, None, []
    names = event.extra_player_names or ()
    name = names[0] if names else None
    notes: list[str] = []
    if len(ids) > 1:
        notes.append(
            f"entry {event.position}: {len(ids)} extra players, only the first is read as {what}"
        )
    if name is None or not name.strip():
        notes.append(f"entry {event.position}: the extra player has no name in the member list")
        name = None
    return name, str(ids[0]), notes


def _goal_fields(event: RawGameEvent) -> tuple[dict[str, object], list[str]]:
    name, player_id = _player(event)
    assist_name, assist_id, notes = _extra(event, "the assist")
    fields: dict[str, object] = {
        "player_name": name,
        "source_player_id": player_id,
        "assist_player_name": assist_name,
        "assist_source_player_id": assist_id,
    }
    return fields, notes


def _card_fields(event: RawGameEvent, row: EventKindRow) -> dict[str, object]:
    name, player_id = _player(event)
    colour: CardColour | None = row.card_colour
    if colour is None:  # the table gives every card row a colour; this keeps the type exact
        raise _error(event.position, "fields", "the card kind has no colour in the table")
    return {"player_name": name, "source_player_id": player_id, "colour": colour}


def _substitution_fields(event: RawGameEvent) -> tuple[dict[str, object], list[str]]:
    on_name, on_id = _player(event)
    off_name, off_id, notes = _extra(event, "the player going off")
    if off_name is None or off_id is None:
        raise _error(event.position, "fields", "the player going off or the name is missing")
    fields: dict[str, object] = {
        "player_on_name": on_name,
        "player_on_source_id": on_id,
        "player_off_name": off_name,
        "player_off_source_id": off_id,
    }
    return fields, notes


_MODELS: Final[dict[EventType, type[GoalRecord] | type[CardRecord] | type[SubstitutionRecord]]] = {
    EventType.GOAL: GoalRecord,
    EventType.CARD: CardRecord,
    EventType.SUBSTITUTION: SubstitutionRecord,
}


def _record(
    raw: RawResponse,
    detail: RawGameDetail,
    event: RawGameEvent,
    row: EventKindRow,
    team_names: tuple[str | None, str | None],
) -> tuple[EventRecord, list[str]]:
    """The record of one recognised, in-play entry, and the warning lines that are due."""
    position = event.position
    if event.not_in_play is True and row.event_type is not EventType.CARD:
        raise _error(position, "flags", "a goal or substitution is marked not in play")
    clock = read_event_minute(event.game_time, event.added_time, event.game_time_display, position)
    home, away = detail.game.home, detail.game.away
    team = resolve_team_name(
        event.competitor_id,
        position,
        home_team_id=None if home is None else home.id,
        away_team_id=None if away is None else away.id,
        home_team_name=team_names[0],
        away_team_name=team_names[1],
        payload_home_name=None if home is None else home.name,
        payload_away_name=None if away is None else away.name,
    )
    fields: dict[str, object]
    notes: list[str] = []
    if row.event_type is EventType.GOAL:
        fields, notes = _goal_fields(event)
    elif row.event_type is EventType.CARD:
        fields = _card_fields(event, row)
    else:
        fields, notes = _substitution_fields(event)
    common: dict[str, object] = {
        "source": raw.source,
        "fetched_at": raw.fetched_at,
        "match_id": str(detail.game.game_id),
        "minute": clock.minute,
        "added_time": clock.added_time,
        "team_name": team,
        "source_event_id": None,
    }
    problem: str | None = None
    record: EventRecord | None = None
    try:
        record = _MODELS[row.event_type].model_validate(common | fields)
    except ValidationError as refused:
        # Only the names of the fields that failed, never their values.
        names = ", ".join(
            sorted({".".join(str(part) for part in e["loc"]) for e in refused.errors()})
        )
        problem = f"the record was refused (fields: {names or 'a combination of fields'})"
    # Raised OUTSIDE the `except` block, so the validation error (which holds the values) is not
    # reachable as `__context__`.
    if record is None:
        raise _error(position, "record", problem or "the record was refused")
    return record, notes


def _check_lost_kinds(top: Mapping[str, object]) -> None:
    """Rule 3: an event that lost its kind is never dropped silently."""
    game = mapping_of(top.get(GAME_KEY)) or {}
    position = 0  # the number of event entries before the item, as the reader counts them
    for item in list_of(game.get(EVENTS_KEY)) or []:
        values = mapping_of(item)
        if values is None:
            continue
        kind = mapping_of(values.get("eventType"))
        if kind is not None and whole_number_of(kind, "id") is not None:
            position += 1
        elif any(key in values for key in _EVENT_LOOKING_KEYS):
            raise _error(position, "fields", "the event has no kind")


def _goal_count_warnings(goals: Counter[str]) -> list[str]:
    """Rule 6. `goals` counts the goal records per side ("home" or "away")."""
    return [
        f"implausible goal count for the {side} side: above {MAX_GOALS_PER_SIDE}, kept"
        for side in ("home", "away")
        if goals[side] > MAX_GOALS_PER_SIDE
    ]


def parse_scores365_match_events(
    raw: RawResponse,
    *,
    home_team_name: str | None = None,
    away_team_name: str | None = None,
) -> ParseResult[EventRecord]:
    """Parse a 365Scores game data answer into event records, in source order. Pure.

    The team names are optional: the payload names are used, and names given here must be exactly
    equal to them. Entries that are not records are skipped and counted, with one warning line
    each. Raises `SourceFormatError` (or a subclass: see the module text) and never returns a
    partial result. HTTP 204 and an empty body give an empty result.
    """
    top = open_answer(raw, Capability.MATCH_DETAIL, "game")
    if top is None:
        return empty_result(raw)
    detail = read_game_detail(raw)
    _check_lost_kinds(top)
    home_id = None if detail.game.home is None else detail.game.home.id
    goals: Counter[str] = Counter()
    records: list[EventRecord] = []
    warnings: list[str] = []
    skipped = detail.skipped_markers
    if detail.skipped_markers:
        warnings.append(f"skipped {detail.skipped_markers} items that are not event entries")
    for event in detail.events:
        lookup = lookup_event_kind(
            event.event_type_id,
            event.event_sub_type_id,
            event.event_type_name,
            event.event_sub_type_name,
        )
        row = lookup.row
        if row is None:
            seen = (event.event_type_id, event.event_sub_type_id) in SEEN_BUT_UNMAPPED_EVENT_KINDS
            why = "a kind seen in a sample and not mapped" if seen else "unrecognised event kind"
            warnings.append(
                f"skipped entry at position {event.position}: {why} ({_kind_text(event)})"
            )
            skipped += 1
            continue
        if event.not_in_play is True and row.event_type is EventType.CARD:
            warnings.append(
                f"skipped entry at position {event.position}: a card marked not in play"
            )
            skipped += 1
            continue
        record, notes = _record(raw, detail, event, row, (home_team_name, away_team_name))
        records.append(record)
        warnings.extend(notes)
        if record.minute > MAX_PLAUSIBLE_MINUTE:
            warnings.append(
                f"implausible minute at position {event.position}: "
                f"above {MAX_PLAUSIBLE_MINUTE}, kept"
            )
        if row.event_type is EventType.GOAL:
            goals["home" if event.competitor_id == home_id else "away"] += 1
    warnings.extend(_goal_count_warnings(goals))
    return build_result(raw, records, skipped=skipped, warnings=warnings)
