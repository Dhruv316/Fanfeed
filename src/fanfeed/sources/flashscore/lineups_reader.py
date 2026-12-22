"""Flashscore raw lineup reader (A13a): the `dlie2` answer, read as raw lineup entries.

A pure function from the A06b `RawResponse` to the raw lineup entries of one match. No I/O, no
network, no clock, no logging. Nothing is mapped, converted, trimmed or judged here: every value
is exactly as the sample has it (text stays text, numbers stay numbers, true/false stays
true/false). Starter or bench roles, position words, team resolution, and the decision predicted
versus official versus absent are A13d's work. This reader only hands over the raw facts for it.

WHAT THE SAMPLES LOOK LIKE (observed in samples; the full study is in docs/BUILD_LOG.md, "What
the Flashscore lineup samples show"). The lineups sit in the SAME response as the incidents (the
`dlie2` answer, see `incidents_config.py`): one JSON object, `data.findEventById.eventParticipants`
holds two participants (HOME first), and each participant holds one block with its players:

- `lineup` (`__typename` "Lineup"): the official lineup, in `dlie2` answers. Keys: `players`,
  `groups`, `formation`, `coaches`, `usedSubstitutions`, `aggregatedStats`.
- `predictedLineup` (`__typename` "PredictedLineup"): the predicted lineup, in a DIFFERENT query's
  answer (`lineups_lineup_unpublished_20261219-151852.json`). Same keys, but only one group
  (`PREDICTED_STARTERS`), no bench, no `usedSubstitutions` and no `incidents` in the players.

In both blocks `players` is a flat list (starters first, then the bench) and each player is

    {"__typename": "LineupPlayer", "id": "nkVV0IXb", "participantId": "nkVV0IXb",
     "fieldName": "Raya", "listName": "Raya D.", "number": "1", "gender": "MEN",
     "teamName": "Spain", "participant": {"url": "raya-david"},
     "playerRoles": [{"suffix": "(G)", "title": "Goalkeeper"}], ...}

Starter or bench is NOT a flag on the player: it is the `groups` list (`groupType` "STARTERS",
"SUBSTITUTES" or "PREDICTED_STARTERS", each with the `playerIds` it holds). The player has NO
position field: the only position the data gives is the row of the player in the `formation`
(`formation.lines[].rows[].playerIds`, row 0 is the goalkeeper) and the `playerRoles` markers
(goalkeeper, captain). `teamName` of a player is the player's NATIONAL team (for example "Spain"
for an Arsenal player), NOT the club: it is kept raw and must never be used as the team.

WHAT THE READER DOES
- Walks the participants, then the `lineup` block, then the `predictedLineup` block of each, then
  the `players` list of the block, in the order of the file. `position` is the index of the entry
  in this order (0, 1, 2...). A player that is not an object is skipped and counted.
- Looks up, by the player's `id`, the `groups` that list it (`group_types`) and its place in the
  `formation` (`formation_line`, `formation_row`, `formation_column`: the `sortKey` of the line,
  the `sortKey` of the row, and the index inside the row's `playerIds`). A player that no group
  or row lists gets an empty tuple or None. Nothing is guessed.
- A field the item does not have stays None (never an empty text, never a guess). A field that is
  there but has another type than the one observed also gives None: telling "missing" from "wrong
  type" and handling broken single entries is A13e. Keys that are not listed are ignored.
- Gives per participant the raw facts of each block (`RawLineupBlock`: its `__typename`, the
  number of players, the groups, the formation name, the counts of the other lists) and per
  answer the event stage values. They are the facts for the predicted/official/absent decision;
  nothing here says which of the three a block is.
- Counts the skipped non-player entries: the coaches (`coaches.players`), the missing and unsure
  missing players (`missingPlayers`, `unsureMissingPlayers`: they appear in a different query's
  answer, `dmpe2`, never in `dlie2`) and the items of `players` that are not objects. The
  formation and the groups are structure, not entries, and are not counted.

WHEN IT RAISES
`SourceFormatError` (through `changed_format`, so the text never holds the body or a piece of it)
only when the overall structure is not recognised (see `pq_answer.py`). A participant with no
block, a block with no `players` list, and an empty list give no entries and are not errors here.
The reader never opens the incidents of a player: `read_raw_incident_entries` does that, and the
two readers are independent in their outputs.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.pq_answer import (
    dig,
    event_participants,
    list_of,
    mapping_of,
    participant_ref,
    read_event,
    text_of,
)

# Observed in samples: the keys of the two blocks inside a participant.
OFFICIAL_BLOCK_KEY = "lineup"
PREDICTED_BLOCK_KEY = "predictedLineup"


@dataclass(frozen=True, slots=True)
class RawPlayerRole:
    """One item of a player's `playerRoles`: `suffix` "(G)" with `title` "Goalkeeper", or "(C)"
    with "Captain" (the only two pairs in the samples). Raw text, None when missing."""

    suffix: str | None
    title: str | None


@dataclass(frozen=True, slots=True)
class RawLineupGroup:
    """One item of a block's `groups`: `groupType` "STARTERS" (`sortKey` 11, name "Starting
    Lineups"), "SUBSTITUTES" (501, "Substitutes") or "PREDICTED_STARTERS" (11, "Predicted
    lineups"). `player_ids` are the `playerIds` in the order of the sample (None if not a list of
    texts). Raw values."""

    group_type: str | None
    name: str | None
    trans_key: str | None
    sort_key: int | None
    player_ids: tuple[str, ...] | None


@dataclass(frozen=True, slots=True)
class RawUsedSubstitution:
    """One item of a block's `usedSubstitutions` (official blocks only): `playerId` came on for
    `playerOutId` at `minute` (text with a tick, NOT parsed). Raw values, None when missing."""

    id: str | None
    player_id: str | None
    player_out_id: str | None
    minute: str | None


@dataclass(frozen=True, slots=True)
class RawLineupBlock:
    """The raw facts of one `lineup` or `predictedLineup` block. Nothing is interpreted.

    `players_count` is None when the block has no `players` list (for example the `lineup` block
    of the missing-players query). `coaches_count`, `missing_players_count` and
    `unsure_missing_players_count` are the lengths of those lists (None when the list is not
    there). `players_with_incidents_key` counts the players that have an `incidents` key (all of
    them in the official samples, none in the predicted ones).
    """

    typename: str | None
    players_count: int | None
    players_with_incidents_key: int
    groups: tuple[RawLineupGroup, ...] | None
    formation_name: str | None
    # Number of rows of each formation line, in order (observed: one line, 4 to 5 rows).
    formation_row_sizes: tuple[int, ...] | None
    coaches_count: int | None
    missing_players_count: int | None
    unsure_missing_players_count: int | None
    used_substitutions: tuple[RawUsedSubstitution, ...] | None
    # Non-object items of `players` that were skipped.
    invalid_player_items: int


@dataclass(frozen=True, slots=True)
class RawLineupParticipant:
    """What one event participant holds. `index` is its place in `eventParticipants`.

    `official` is the `lineup` block and `predicted` the `predictedLineup` block; each is None when
    the key is missing or is not an object. A participant with both None has no lineup data in
    this answer.
    """

    index: int
    participant_id: str | None
    participant_side: str | None
    participant_name: str | None
    official: RawLineupBlock | None
    predicted: RawLineupBlock | None
    # A13e: True when the participant has a `lineup` or `predictedLineup` KEY, whatever its value
    # (an object, null). It tells an answer of the lineup query that holds no lineup (the key is
    # there) from an answer of another query (no such key).
    has_block_key: bool = False


@dataclass(frozen=True, slots=True)
class RawLineupEntry:
    """One player of a block's `players` list. Every value is exactly as in the sample.

    The names are the sample's own keys in snake case. All of them are "observed in samples"
    unless a comment says otherwise. None means the key was not there (or had another type).
    """

    # Index among the entries of the answer, in source order.
    position: int
    # Where the entry sits (observed): the participant and the block that holds it.
    participant_index: int
    participant_id: str | None
    participant_side: str | None
    participant_name: str | None
    # `lineup` or `predictedLineup`: the key of the block that holds the player.
    block_key: str
    # Index of the player inside that block's `players` list.
    list_index: int
    # `groupType` of every group of the block whose `playerIds` lists this player, in group order.
    group_types: tuple[str, ...]
    # `players[].id` and `players[].participantId` (equal in all samples; not checked here).
    player_id: str | None
    player_participant_id: str | None
    # `fieldName` ("Raya") and `listName` ("Raya D.").
    field_name: str | None
    list_name: str | None
    # `number`: TEXT in every sample ("1", "13").
    number: str | None
    gender: str | None
    # `teamName`: the player's NATIONAL team, not the club (see the module text).
    team_name: str | None
    # `participant.url`: the player's slug ("raya-david").
    url: str | None
    # `playerRoles` (goalkeeper, captain); empty tuple for a player with none.
    roles: tuple[RawPlayerRole, ...] | None
    # Place in the block's formation: line `sortKey`, row `sortKey`, index in the row (raw).
    formation_line: int | None
    formation_row: int | None
    formation_column: int | None


@dataclass(frozen=True, slots=True)
class RawLineupEntries:
    """What the reader returns.

    `entries` are the players in source order; `participants` the raw facts per participant, in
    source order, also for a participant without entries; `skipped_non_players` the total of the
    coaches, the missing and unsure players and the invalid items that were left out;
    `event_stage`, `event_stage_type` and `should_update` are the raw values of
    `findEventById.eventStage.eventStage`, `...eventStageType` and `findEventById.shouldUpdate`
    (None when not there: the predicted answer has none of them).
    """

    entries: tuple[RawLineupEntry, ...]
    participants: tuple[RawLineupParticipant, ...]
    skipped_non_players: int
    event_stage: int | None
    event_stage_type: int | None
    should_update: bool | None


def _int_of(values: Mapping[str, object], key: str) -> int | None:
    """The value of `key` if it is a whole number (not true/false), else None."""
    value = values.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _texts(value: object) -> tuple[str, ...] | None:
    """The value as a tuple of texts if it is a list of texts, else None."""
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        return None
    return tuple(value)


def _groups(block: Mapping[str, object]) -> tuple[RawLineupGroup, ...] | None:
    items = list_of(block.get("groups"))
    if items is None:
        return None
    groups: list[RawLineupGroup] = []
    for item in items:
        values = mapping_of(item)
        if values is None:
            continue
        sort_key = values.get("sortKey")
        groups.append(
            RawLineupGroup(
                group_type=text_of(values, "groupType"),
                name=text_of(values, "name"),
                trans_key=text_of(values, "transKey"),
                sort_key=sort_key
                if isinstance(sort_key, int) and not isinstance(sort_key, bool)
                else None,
                player_ids=_texts(values.get("playerIds")),
            )
        )
    return tuple(groups)


def _used_substitutions(block: Mapping[str, object]) -> tuple[RawUsedSubstitution, ...] | None:
    items = list_of(block.get("usedSubstitutions"))
    if items is None:
        return None
    result: list[RawUsedSubstitution] = []
    for item in items:
        values = mapping_of(item)
        if values is None:
            continue
        result.append(
            RawUsedSubstitution(
                id=text_of(values, "id"),
                player_id=text_of(values, "playerId"),
                player_out_id=text_of(values, "playerOutId"),
                minute=text_of(values, "minute"),
            )
        )
    return tuple(result)


def _formation_places(block: Mapping[str, object]) -> dict[str, tuple[int | None, int | None, int]]:
    """Player id -> (line sortKey, row sortKey, index in the row). The first place of an id wins."""
    places: dict[str, tuple[int | None, int | None, int]] = {}
    lines = list_of(dig(block, "formation", "lines")) or []
    for line in lines:
        line_values = mapping_of(line)
        if line_values is None:
            continue
        for row in list_of(line_values.get("rows")) or []:
            row_values = mapping_of(row)
            if row_values is None:
                continue
            ids = _texts(row_values.get("playerIds")) or ()
            for column, player_id in enumerate(ids):
                places.setdefault(
                    player_id,
                    (_int_of(line_values, "sortKey"), _int_of(row_values, "sortKey"), column),
                )
    return places


def _row_sizes(block: Mapping[str, object]) -> tuple[int, ...] | None:
    lines = list_of(dig(block, "formation", "lines"))
    if lines is None:
        return None
    sizes: list[int] = []
    for line in lines:
        rows = list_of((mapping_of(line) or {}).get("rows"))
        sizes.append(len(rows) if rows is not None else 0)
    return tuple(sizes)


def _length_of(value: object) -> int | None:
    return len(value) if isinstance(value, list) else None


def _roles(player: Mapping[str, object]) -> tuple[RawPlayerRole, ...] | None:
    items = list_of(player.get("playerRoles"))
    if items is None:
        return None
    roles: list[RawPlayerRole] = []
    for item in items:
        values = mapping_of(item)
        if values is not None:
            roles.append(
                RawPlayerRole(suffix=text_of(values, "suffix"), title=text_of(values, "title"))
            )
    return tuple(roles)


def _block_facts(
    block: Mapping[str, object], players: list[object] | None, invalid_items: int
) -> RawLineupBlock:
    with_incidents = 0
    for player in players or []:
        values = mapping_of(player)
        if values is not None and "incidents" in values:
            with_incidents += 1
    return RawLineupBlock(
        typename=text_of(block, "__typename"),
        players_count=len(players) if players is not None else None,
        players_with_incidents_key=with_incidents,
        groups=_groups(block),
        formation_name=text_of(mapping_of(block.get("formation")) or {}, "name"),
        formation_row_sizes=_row_sizes(block),
        coaches_count=_length_of(dig(block, "coaches", "players")),
        missing_players_count=_length_of(block.get("missingPlayers")),
        unsure_missing_players_count=_length_of(block.get("unsureMissingPlayers")),
        used_substitutions=_used_substitutions(block),
        invalid_player_items=invalid_items,
    )


def _skipped(facts: RawLineupBlock) -> int:
    return (
        (facts.coaches_count or 0)
        + (facts.missing_players_count or 0)
        + (facts.unsure_missing_players_count or 0)
        + facts.invalid_player_items
    )


def read_raw_lineup_entries(raw: RawResponse) -> RawLineupEntries:
    """Read the raw lineup entries of a Flashscore lineup answer. Pure: see the module text.

    Raises `SourceFormatError` only when the overall structure is not recognised.
    """
    event = read_event(raw)
    entries: list[RawLineupEntry] = []
    participants: list[RawLineupParticipant] = []
    skipped = 0
    for index, item in enumerate(event_participants(event)):
        values = mapping_of(item) or {}
        ref = participant_ref(values)
        name = text_of(values, "name")
        blocks: dict[str, RawLineupBlock | None] = {}
        for key in (OFFICIAL_BLOCK_KEY, PREDICTED_BLOCK_KEY):
            block = mapping_of(values.get(key))
            if block is None:
                blocks[key] = None
                continue
            players = list_of(block.get("players"))
            invalid = 0
            groups = _groups(block) or ()
            places = _formation_places(block)
            for list_index, player in enumerate(players or []):
                player_values = mapping_of(player)
                if player_values is None:
                    invalid += 1
                    continue
                player_id = text_of(player_values, "id")
                place = places.get(player_id) if player_id is not None else None
                entries.append(
                    RawLineupEntry(
                        position=len(entries),
                        participant_index=index,
                        participant_id=ref.id,
                        participant_side=ref.side,
                        participant_name=name,
                        block_key=key,
                        list_index=list_index,
                        group_types=tuple(
                            group.group_type
                            for group in groups
                            if group.group_type is not None
                            and group.player_ids is not None
                            and player_id is not None
                            and player_id in group.player_ids
                        ),
                        player_id=player_id,
                        player_participant_id=text_of(player_values, "participantId"),
                        field_name=text_of(player_values, "fieldName"),
                        list_name=text_of(player_values, "listName"),
                        number=text_of(player_values, "number"),
                        gender=text_of(player_values, "gender"),
                        team_name=text_of(player_values, "teamName"),
                        url=text_of(mapping_of(player_values.get("participant")) or {}, "url"),
                        roles=_roles(player_values),
                        formation_line=place[0] if place is not None else None,
                        formation_row=place[1] if place is not None else None,
                        formation_column=place[2] if place is not None else None,
                    )
                )
            facts = _block_facts(block, players, invalid)
            skipped += _skipped(facts)
            blocks[key] = facts
        participants.append(
            RawLineupParticipant(
                index=index,
                participant_id=ref.id,
                participant_side=ref.side,
                participant_name=name,
                official=blocks[OFFICIAL_BLOCK_KEY],
                predicted=blocks[PREDICTED_BLOCK_KEY],
                has_block_key=OFFICIAL_BLOCK_KEY in values or PREDICTED_BLOCK_KEY in values,
            )
        )
    stage = mapping_of(event.get("eventStage")) or {}
    should_update = event.get("shouldUpdate")
    return RawLineupEntries(
        entries=tuple(entries),
        participants=tuple(participants),
        skipped_non_players=skipped,
        event_stage=_int_of(stage, "eventStage"),
        event_stage_type=_int_of(stage, "eventStageType"),
        should_update=should_update if isinstance(should_update, bool) else None,
    )
