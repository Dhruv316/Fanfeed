"""Rubiscore player ratings parse function (A15a step 2): raw response -> A06b rating records.

`parse_player_ratings` only assembles the existing pieces: the A15 raw reader
(`ratings_reader.py`), the format helpers (`match_answer.py`) and the A15a step 1 mapping
(`rating_mapping.py`). Pure: no I/O, no network, no clock, no logging. It takes the response
alone: the match id (`data.match.eventId`) and the two team names (`data.match.home.name`,
`data.match.away.name`) are IN the answer (observed in samples: 10000167312, "Arsenal",
"Manchester City"), so they are read from it, exactly as Rubiscore writes them, and nothing is
passed in. This follows the A06b contract (`fanfeed.sources.parsing`).

RULES (docs/BUILD_LOG.md, "A15a step 2")
- Source order: one record per rated entry of `data.match.playerStats`, in the order of the file.
- An entry the mapping reports as NOT_RATED (the number 0) gives no record: it is skipped,
  counted in `skipped` and named by position in `warnings` ("not rated"). Never a 0 rating.
- The player name, shirt number and position come from `data.match.lineups` (`name`, `num`,
  `pos`), found by the entry's `playerId` (step 1). The lineup entry must be on the same side.
- A RATED entry whose `playerId` is not in the lineups has no name anywhere in the answer
  (observed: 5 of 22 rated players in the sample). The record needs a name and none is invented,
  so the entry is skipped, counted in `skipped` and named in `warnings` with its position and the
  source player id. PROPOSAL waiting for the owner (docs/BUILD_LOG.md, question 1).
- Items of `playerStats` that are not player entries (reader markers, 0 observed) are counted in
  `skipped` with one warning line, as the Flashscore parser does.
- Raises `SourceFormatError` (through `changed_format`; the text names positions, never body
  content): a side that is not home or away, a rating that is missing, of another type, not
  finite or outside `RATING_RANGE`, a bad player id, a broken lineup value of a rated player, a
  lineup player on the other side, and a missing or unusable match id, team name or lineups
  structure. A record the model refuses also raises, outside the `except` block.
- Nothing is dropped silently: each entry is a record, a counted skip, or an error.

NOT HERE (A15b and later): duplicates, truncation, partial results, the contract kit, the
adapter and registry, linking players or matches (A16, A18).
"""

from collections.abc import Mapping
from typing import Final

from pydantic import ValidationError

from fanfeed.domain.common import same_name
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import (
    Capability,
    ParseResult,
    answer_is_empty,
    build_result,
    changed_format,
    empty_result,
)
from fanfeed.sources.records import PlayerRatingRecord
from fanfeed.sources.rubiscore.match_answer import (
    AWAY_KEY,
    HOME_KEY,
    SIDE_AWAY,
    SIDE_HOME,
    list_of,
    mapping_of,
    read_match,
    whole_number_of,
)
from fanfeed.sources.rubiscore.rating_mapping import (
    NOT_RATED,
    map_player_name,
    map_position,
    map_rating_value,
    map_shirt_number,
    map_source_player_id,
    resolve_team_name,
)
from fanfeed.sources.rubiscore.ratings_reader import read_raw_rating_entries

# Observed in samples: the keys of the match id, the team name and the lineups.
MATCH_ID_KEY: Final = "eventId"
TEAM_NAME_KEY: Final = "name"
LINEUPS_KEY: Final = "lineups"
LINEUP_GROUPS: Final = ("starting", "subs")

type _Lineup = dict[int, tuple[str, Mapping[str, object]]]


def _broken(raw: RawResponse, position: int, problem: str) -> SourceFormatError:
    return changed_format(raw.source, f"rating entry at position {position}: {problem}")


def _match_id(raw: RawResponse, match: Mapping[str, object]) -> str:
    value = whole_number_of(match, MATCH_ID_KEY)
    if value is None or value < 1:
        raise changed_format(raw.source, "the answer has no whole-number data.match.eventId")
    return str(value)


def _team_names(raw: RawResponse, match: Mapping[str, object]) -> tuple[str, str]:
    names: list[str] = []
    for key in (HOME_KEY, AWAY_KEY):
        team = mapping_of(match.get(key)) or {}
        name = team.get(TEAM_NAME_KEY)
        if not isinstance(name, str) or not name.strip():
            raise changed_format(raw.source, f"the {key} team name is missing or not text")
        names.append(name)
    if same_name(names[0], names[1]):
        raise changed_format(raw.source, "the home and away team names are the same")
    return names[0], names[1]


def _lineup_index(raw: RawResponse, match: Mapping[str, object]) -> _Lineup:
    """`playerId` -> (side, lineup entry) for every player of `data.match.lineups`."""
    lineups = mapping_of(match.get(LINEUPS_KEY))
    if lineups is None:
        raise changed_format(raw.source, "the answer has no data.match.lineups object")
    index: _Lineup = {}
    for side in (SIDE_HOME, SIDE_AWAY):
        team = mapping_of(lineups.get(side))
        if team is None:
            raise changed_format(raw.source, f"the {side} lineup is missing")
        for group in LINEUP_GROUPS:
            items = list_of(team.get(group))
            if items is None:
                raise changed_format(raw.source, f"the {side} {group} lineup list is missing")
            for number, item in enumerate(items):
                values = mapping_of(item)
                player_id = None if values is None else whole_number_of(values, "playerId")
                if values is None or player_id is None:
                    raise changed_format(
                        raw.source,
                        f"{side} {group} lineup item {number}: no whole-number player id",
                    )
                if player_id in index:
                    raise changed_format(
                        raw.source, f"{side} {group} lineup item {number}: player id listed twice"
                    )
                index[player_id] = (side, values)
    return index


def parse_player_ratings(raw: RawResponse) -> ParseResult[PlayerRatingRecord]:
    """Parse a Rubiscore match data answer into player rating records. Pure: see the module text."""
    if answer_is_empty(raw, Capability.RATINGS):
        return empty_result(raw)
    reading = read_raw_rating_entries(raw)
    match = read_match(raw)
    match_id = _match_id(raw, match)
    home_name, away_name = _team_names(raw, match)
    lineup = _lineup_index(raw, match)

    records: list[PlayerRatingRecord] = []
    notes: list[str] = []
    for entry in reading.entries:
        position = entry.position
        source_player_id = map_source_player_id(entry.player_id, position)
        team_name = resolve_team_name(entry.team_side, position, home_name, away_name)
        rating = map_rating_value(entry.rating, position)
        if rating is NOT_RATED:
            notes.append(f"skipped entry at position {position}: not rated")
            continue
        found = lineup.get(entry.player_id)
        if found is None:
            notes.append(
                f"skipped entry at position {position}: rated, but player id"
                f" {source_player_id} is not in the lineups, so it has no player name"
            )
            continue
        lineup_side, player = found
        if lineup_side != entry.team_side:
            raise _broken(raw, position, "the lineups put the player on the other side")
        fields = {
            "source": raw.source,
            "fetched_at": raw.fetched_at,
            "match_id": match_id,
            "team_name": team_name,
            "player_name": map_player_name(player.get("name"), position),
            "rating": rating,
            "source_player_id": source_player_id,
            "shirt_number": map_shirt_number(player.get("num"), position),
            "position": map_position(player.get("pos"), position),
        }
        record: PlayerRatingRecord | None = None
        try:
            record = PlayerRatingRecord.model_validate(fields)
        except ValidationError:
            record = None
        if record is None:
            # Raised outside the `except` block: the validation error holds body values.
            raise _broken(raw, position, "the rating record was refused")
        records.append(record)

    skipped = len(notes) + reading.skipped_markers
    if reading.skipped_markers:
        notes.append(f"skipped {reading.skipped_markers} items that are not rating entries")
    return build_result(raw, records, skipped=skipped, warnings=notes)
