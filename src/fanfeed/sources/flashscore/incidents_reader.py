"""Flashscore raw incident reader (A13 step 2): the `dlie2` answer, read as raw incident entries.

A pure function from the A06b `RawResponse` to the raw incident entries of one match. No I/O, no
network, no clock, no logging. Nothing is mapped, converted, trimmed or judged here: every value
is exactly as the sample has it (text stays text, true/false stays true/false, a list stays a
list of the same texts in the same order). Mapping to event records, minute parsing, team and
player resolution and the handling of single broken entries are later steps (A13b and A13c).

WHAT THE SAMPLE LOOKS LIKE (observed in samples: `lineups_finished_20261207-105333.json`, 41
incidents, and `match_detail_live_20261129-164504.json`, 1 incident; see docs/BUILD_LOG.md,
"What the match detail samples show" and "A13 step 2"). The format helpers are in `pq_answer.py`.
There is NO match-level incident list: every player of `eventParticipants[].lineup.players[]`
has an `incidents` list (empty for most players), and one incident looks like

    {"__typename": "EventIncidentGoal",
     "incident": {"__typename": "EventLineupIncidentData", "id": "tlsZW4uT",
                  "playerId": "8EZ7QILP", "minute": "6'", "reasons": [], "isHidden": false},
     "linkedIncidents": ["tlsZW4uT", "A1hxtrIq"]}

The wrapper has `linkedIncidents` (goal and assist, penalty goal), `playerInId` (substitution
out) or `playerOutId` (substitution in), or none of them (card). Observed: the wrapper keys are
`__typename`, `incident` and at most one of these three; the incident object always has the six
keys above.

WHAT THE READER DOES
- Walks the participants, then their players, then each player's `incidents`, in the order of the
  file. That order is by team and by player (starters, then substitutes), NOT by time: sorting by
  minute is A13b's work. `position` is the index of the entry in this order (0, 1, 2...).
- An item of an `incidents` list is an incident entry when it is an object with a text
  `__typename` and an object `incident`. Any other item is a skipped marker and is only counted.
  UNVERIFIED: this rule is a guess for items that the samples do not hold. No sample has such an
  item (0 skipped markers in both samples).
- A field the item does not have stays None (never an empty text, never a guess). A field that is
  there but has another type than the one observed also gives None: telling "missing" from "wrong
  type" and handling broken single entries is A13c. Keys that are not listed are ignored.
- Each entry also keeps where it sits, as the raw values of the holders: the participant
  (`participant_id`, `participant_side`) and the player (`holder_*`). Nothing is resolved: HOME
  and AWAY stay the text of the sample, and the incident's own `playerId` is kept separately.

WHEN IT RAISES
`SourceFormatError` (through `changed_format`, so the text never holds the body or a piece of it)
only when the overall structure is not recognised (see `pq_answer.py`). A participant without a
`lineup.players` list, or a player without incidents, gives no entries and is not an error here.
"""

from dataclasses import dataclass

from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.pq_answer import (
    LineupPlayerSlot,
    flag_of,
    list_of,
    mapping_of,
    read_lineup_players,
    text_of,
    texts_of,
)


@dataclass(frozen=True, slots=True)
class RawIncidentEntry:
    """One incident of a player's `incidents` list. Every value is exactly as in the sample.

    The names are the sample's own keys in snake case. All of them are "observed in samples"
    (present in all 41 incidents of the finished sample) unless a comment says otherwise. None
    means the key was not there (or had another type than the one observed).
    """

    # Index among the incident entries of the answer, in source order.
    position: int
    # Where the entry sits (observed): `eventParticipants[].id`, `eventParticipants[].type.side`.
    participant_id: str | None
    participant_side: str | None
    # Where the entry sits (observed): `players[].id`, `players[].fieldName`, `players[].listName`
    # of the player whose `incidents` list holds it.
    holder_id: str | None
    holder_field_name: str | None
    holder_list_name: str | None
    # Wrapper `__typename`, for example `EventIncidentGoal`. The kind of the incident. Always set.
    typename: str
    # Wrapper `linkedIncidents` (goal, assist, penalty goal): ids, in the order of the sample.
    linked_incidents: tuple[str, ...] | None
    # Wrapper `playerInId` (on a substitution OUT) and `playerOutId` (on a substitution IN).
    player_in_id: str | None
    player_out_id: str | None
    # `incident.__typename`, `incident.id`, `incident.playerId` (equals the holder's id in the
    # samples; not checked here), `incident.minute` (text with a tick: `6'`, `90+9'`; NOT parsed),
    # `incident.reasons` (list of texts, `[]` or for example `["Penalty"]`, `["Tripping"]`) and
    # `incident.isHidden` (true only for assists in the samples; meaning UNVERIFIED).
    data_typename: str | None
    id: str | None
    player_id: str | None
    minute: str | None
    reasons: tuple[str, ...] | None
    is_hidden: bool | None


@dataclass(frozen=True, slots=True)
class RawIncidentMarker:
    """An item of an `incidents` list that is not an incident entry (added in A13c step 1).

    `item_index` counts ALL items of the `incidents` lists in source order, entries and markers
    alike (0, 1, 2...). It equals the entry position when the answer has no marker. `typename`
    is the wrapper `__typename` if the item is an object with a text one, else None.
    `has_incident` is True when the item is an object with an object `incident`.
    """

    item_index: int
    typename: str | None
    has_incident: bool


@dataclass(frozen=True, slots=True)
class RawIncidentEntries:
    """What the reader returns: the entries in source order and how many markers were skipped.

    `markers` (added in A13c step 1, default none) says where each skipped marker sat, so a later
    step can tell a harmless marker from a known incident that lost its data.
    """

    entries: tuple[RawIncidentEntry, ...]
    # Items of `incidents` lists that are not incident entries (see the module text). Observed: 0.
    skipped_markers: int
    markers: tuple[RawIncidentMarker, ...] = ()


def _entry(position: int, slot: LineupPlayerSlot, item: object) -> RawIncidentEntry | None:
    """The entry for one item of an `incidents` list, or None when the item is a marker."""
    wrapper = mapping_of(item)
    if wrapper is None:
        return None
    typename = text_of(wrapper, "__typename")
    incident = mapping_of(wrapper.get("incident"))
    if typename is None or incident is None:
        return None
    return RawIncidentEntry(
        position=position,
        participant_id=slot.participant.id,
        participant_side=slot.participant.side,
        holder_id=text_of(slot.player, "id"),
        holder_field_name=text_of(slot.player, "fieldName"),
        holder_list_name=text_of(slot.player, "listName"),
        typename=typename,
        linked_incidents=texts_of(wrapper, "linkedIncidents"),
        player_in_id=text_of(wrapper, "playerInId"),
        player_out_id=text_of(wrapper, "playerOutId"),
        data_typename=text_of(incident, "__typename"),
        id=text_of(incident, "id"),
        player_id=text_of(incident, "playerId"),
        minute=text_of(incident, "minute"),
        reasons=texts_of(incident, "reasons"),
        is_hidden=flag_of(incident, "isHidden"),
    )


def _marker(item_index: int, item: object) -> RawIncidentMarker:
    """The marker for an item that `_entry` did not turn into an entry."""
    wrapper = mapping_of(item)
    if wrapper is None:
        return RawIncidentMarker(item_index=item_index, typename=None, has_incident=False)
    return RawIncidentMarker(
        item_index=item_index,
        typename=text_of(wrapper, "__typename"),
        has_incident=mapping_of(wrapper.get("incident")) is not None,
    )


def read_raw_incident_entries(raw: RawResponse) -> RawIncidentEntries:
    """Read the raw incident entries of a Flashscore `dlie2` answer. Pure: see the module text.

    Raises `SourceFormatError` only when the overall structure is not recognised.
    """
    entries: list[RawIncidentEntry] = []
    markers: list[RawIncidentMarker] = []
    item_index = 0
    for slot in read_lineup_players(raw):
        items = list_of(slot.player.get("incidents"))
        if items is None:
            continue
        for item in items:
            entry = _entry(len(entries), slot, item)
            if entry is None:
                markers.append(_marker(item_index, item))
            else:
                entries.append(entry)
            item_index += 1
    return RawIncidentEntries(
        entries=tuple(entries), skipped_markers=len(markers), markers=tuple(markers)
    )
