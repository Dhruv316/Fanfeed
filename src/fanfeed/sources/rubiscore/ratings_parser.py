"""Rubiscore player ratings parse function (A15a step 2, hardened in A15b step 1).

Raw response -> A06b rating records. `parse_player_ratings` assembles the existing pieces: the
A15 raw reader (`ratings_reader.py`), the format helpers (`match_answer.py`), the A15a step 1
mapping (`rating_mapping.py`) and the A15b step 1 checks (`ratings_checks.py`). Pure: no I/O, no
network, no clock, no logging. It takes the response alone: the match id (`data.match.eventId`)
and the two team names (`data.match.home.name`, `data.match.away.name`) are IN the answer
(observed in samples: 10000167312, "Arsenal", "Manchester City"), so they are read from it,
exactly as Rubiscore writes them, and nothing is passed in. This follows the A06b contract
(`fanfeed.sources.parsing`).

RULES (docs/BUILD_LOG.md, "A15a step 2" and "A15b step 1: parser hardening")
- Source order: one record per rated entry of `data.match.playerStats`, in the order of the file.
- An entry the mapping reports as NOT_RATED (the number 0) gives no record: it is skipped,
  counted in `skipped` and named by position in `warnings` ("not rated"). Never a 0 rating.
- The player name, shirt number and position come from `data.match.lineups` (`name`, `num`,
  `pos`), found by the entry's `playerId` (step 1). The lineup entry must be on the same side.
  `num` and `pos` are OPTIONAL (a missing one is "not given", as A15a decided); `name` and the
  lineup `playerId` are required.
- A RATED entry whose `playerId` is not in the lineups has no name anywhere in the answer
  (observed: 5 of 22 rated players in the sample). The record needs a name and none is invented,
  so the entry is skipped, counted in `skipped` and named in `warnings` with its position and the
  source player id. PROPOSAL waiting for the owner (docs/BUILD_LOG.md, question 1).
- Items of `playerStats` that are not player entries (reader markers, 0 observed) are counted in
  `skipped` with one warning line, as the Flashscore parser does.

A15b STEP 1 (hardening; the A15a mapping is unchanged)
- DUPLICATES. The same player twice for the same team (the same source player id and the same
  side) in one answer: the FIRST entry is kept and every later one is dropped, with one warning
  `duplicate player id '<id>' for the <home|away> team: kept the entry at position <a>, dropped
  the entry at position <b>` (the id cut at 30 characters). Every entry is mapped and checked
  BEFORE the duplicate test, so a broken later copy still raises. A dropped copy is a warning,
  not a skip: it is not added to `skipped`. The key is always the source player id, because an
  entry without one raises (below); so two entries with the same name and shirt number but
  different ids are two players and are never merged. The same id on the other side is not a
  duplicate (the lineups then decide, as before).
- EMPTY RESULTS. An empty body or HTTP 204 is a valid empty result (A06b: ratings). A well-formed
  answer with no rated player (an empty `playerStats` list, or only `0` ratings) is a valid
  empty result too: it was understood, and ratings that are not published yet are a real state
  (UNVERIFIED what Rubiscore sends before kickoff; no sample). The lineups are then not needed
  and are not read. A MISSING `playerStats` key still raises: a renamed key must not turn every
  answer into a silent empty result.
- REQUIRED FIELDS (each raises, naming the position and never content): a rated entry's
  `playerId` (checked in `ratings_checks.py`: an object that has `teamId`, `rating` or `minutes`
  but no whole-number `playerId` raises, it is not a marker), `teamId` (the side), `rating`
  (missing, null, wrong type), the lineup `name` of a rated player, and the lineup `playerId`
  of every lineup item. Also required, without a position: `eventId`, both team names and ids,
  the four lineup lists (as soon as one entry is rated), and `ok` must not be present and not
  true.
- RATING RANGE. A rating outside `RATING_RANGE` (or NaN, infinity, text, a bool) raises, naming
  the position.
- TRUNCATION. The answer is ONE JSON object, so a cut body is never valid JSON and raises (the
  decode step). Proved for the browser sample and the early, middle and last poll with 8 cuts
  each (docs/BUILD_LOG.md). No plausibility guard was needed or added. NOT detected: a complete
  JSON answer that the site itself built with fewer players.
- SANITY. More than `MAX_PLAYER_ENTRIES` (120) items in `playerStats`, or more than that many
  players in the lineups, raises (a count that large is not a match; see `ratings_checks.py`).
  A non-empty `playerStats` in which no item is a rating entry raises.
- BAD ANSWERS. Not JSON (an HTML page, a challenge page, text), not valid UTF-8, nested too
  deeply, `null`, a list, an empty object, an error object, a missing `data.match` and
  `ok: false` all raise `SourceFormatError`. The parser never decides that a page is a BLOCK
  and never raises `SourceBlockedError`: that verdict belongs to the fetch layer (A06a-2
  `check_response`, used by `fetch_and_parse` in step 2). It never works around a block (D12).
- Raises `SourceFormatError` (through `changed_format`; the text names positions, never body
  content). A record the model refuses also raises, outside the `except` block.
- Nothing is dropped silently: each entry is a record, a counted skip, a duplicate warning, or
  an error.

A15b STEP 2 (the one change to the parser; everything above is unchanged)
- CONTENT TYPE. A `content-type` header whose media type is not JSON raises `SourceFormatError`
  (`ratings_checks.check_content_type`); a missing header is accepted. It runs AFTER the empty
  answer check, so an empty answer or HTTP 204 is still the valid empty result. Needed because
  the A06b contract kit feeds a wrong content type, and a JSON body used to parse anyway.

NOT HERE (A15b step 3 and later): the smoke test, linking players or matches (A16, A18).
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
    decode_answer,
    list_of,
    mapping_of,
    match_of_answer,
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
from fanfeed.sources.rubiscore.ratings_checks import (
    check_content_type,
    check_count,
    check_ok_flag,
    check_player_stats,
    check_team_ids,
    shown,
)
from fanfeed.sources.rubiscore.ratings_reader import read_entries_of_match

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
    total = 0
    for side in (SIDE_HOME, SIDE_AWAY):
        team = mapping_of(lineups.get(side))
        if team is None:
            raise changed_format(raw.source, f"the {side} lineup is missing")
        for group in LINEUP_GROUPS:
            items = list_of(team.get(group))
            if items is None:
                raise changed_format(raw.source, f"the {side} {group} lineup list is missing")
            total += len(items)
            check_count(raw, "data.match.lineups", total)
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
    check_content_type(raw)
    answer = decode_answer(raw)
    check_ok_flag(raw, answer)
    match = match_of_answer(raw, answer)
    match_id = _match_id(raw, match)
    home_name, away_name = _team_names(raw, match)
    check_team_ids(raw, match)
    check_player_stats(raw, match)
    reading = read_entries_of_match(raw, match)

    records: list[PlayerRatingRecord] = []
    warnings: list[str] = []
    skipped = 0
    first_seen: dict[tuple[str | None, int], int] = {}
    lineup: _Lineup | None = None
    for entry in reading.entries:
        position = entry.position
        source_player_id = map_source_player_id(entry.player_id, position)
        team_name = resolve_team_name(entry.team_side, position, home_name, away_name)
        rating = map_rating_value(entry.rating, position)
        key = (entry.team_side, entry.player_id)
        kept_at = first_seen.get(key)
        if kept_at is not None:
            warnings.append(
                f"duplicate player id {shown(source_player_id)} for the {entry.team_side} team:"
                f" kept the entry at position {kept_at}, dropped the entry at position {position}"
            )
            continue
        first_seen[key] = position
        if rating is NOT_RATED:
            warnings.append(f"skipped entry at position {position}: not rated")
            skipped += 1
            continue
        if lineup is None:
            lineup = _lineup_index(raw, match)
        found = lineup.get(entry.player_id)
        if found is None:
            warnings.append(
                f"skipped entry at position {position}: rated, but player id"
                f" {source_player_id} is not in the lineups, so it has no player name"
            )
            skipped += 1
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

    if reading.skipped_markers:
        skipped += reading.skipped_markers
        warnings.append(f"skipped {reading.skipped_markers} items that are not rating entries")
    return build_result(raw, records, skipped=skipped, warnings=warnings)
