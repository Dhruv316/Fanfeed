"""Flashscore lineups parse function (A13d): raw response -> A06b lineup entry records.

`parse_lineups` assembles existing pieces: the A13a raw reader, the availability rule
(`lineup_availability.py`), the mapping tables (`lineup_mapping.py`) and the A13b team side rule.
Pure: no I/O, no network, no clock, no logging. The `dlie2` body has no match id, so the caller
binds `match_id` and the two Flashscore team names (for example with `functools.partial`), as
for `parse_match_events` (A13b).

THE RECORD (observed in samples: docs/BUILD_LOG.md, "A13d")
- `team_name`: the home or away name the caller passed, by the participant's `type.side`.
- `player_name`: the player's `listName` exactly as written ("Raya D."), as the events do.
- `role`: starter or bench by the group that lists the player (`lineup_mapping.py`).
- `shirt_number`: `number` (text in the source) as an integer; None when missing or blank.
- `position`: the raw title of the player's goalkeeper role ("Goalkeeper"); None for the others,
  because the source gives no other position word. Never invented.
- `source_player_id`: the player's `id`.
- Not carried (no field in the record): captain marker, formation row and column, age, and the
  other raw values.

AVAILABILITY. The result's `availability` is `official`, `predicted` or `absent`
(`lineup_availability.py`). Only an official answer gives records. A predicted or absent answer
gives NO records, even if its body holds players, and `skipped` counts the player entries that
were left out. A body that mixes predicted markers (a `predictedLineup` block, the type name
`PredictedLineup`, a `PREDICTED_STARTERS` group) with official ones is PREDICTED: not official,
no records (A13e; A13d let the official block win).

SKIPPED AND COUNTED (`ParseResult.skipped`): the reader's non-player entries (coaches, missing
and unsure players), and every player entry of a predicted or absent answer. A dropped duplicate
(below) is not counted in `skipped`; its warning says so (the events parser's rule).

HARDENING (A13e, docs/BUILD_LOG.md, "A13e"), in the order the checks run. The A13d mapping is
unchanged.
1. EMPTY BODY or HTTP 204: a valid empty result with the availability `absent` (A06b).
1b. CONTENT TYPE: a `content-type` header whose media type is not JSON raises; a missing header
   is accepted.
2. ANY BODY THAT IS NOT THE EXPECTED JSON raises `SourceFormatError`: not JSON text, not UTF-8,
   too deeply nested, not an object, no `data.findEventById.eventParticipants` list (an error
   object, `{}`, `null`, an unknown event id, an HTML page, the odds data), a top-level `errors`
   key (UNVERIFIED for Flashscore). TRUNCATION: every proper prefix of the one JSON object is
   invalid JSON, so a cut body always ends here, for all four sample kinds; no count is invented.
3. AVAILABILITY: the rule of `lineup_availability.py`. Participants in different states, or no
   participant, raise. `absent` needs evidence that the answer is a lineup answer: a `lineup` or
   `predictedLineup` KEY in at least one participant (an object without players, or null). An
   answer whose participants have neither key is of ANOTHER query kind (two real samples are:
   the team statistics `dsos2` and the form and table answer) and raises, never `absent`.
4. OFFICIAL ONLY: more than `MAX_PLAYERS_PER_TEAM` players in one team raise (before any entry is
   read).
5. PER PLAYER, raising with the entry position (never a value): no player id, no player name, no
   starter or bench group, a shirt number that is not a whole number, a record the model refuses.
   A missing or blank shirt number is kept as None with a warning (A13d: allowed; the samples
   show one for every player).
5b. AFTER THE PLAYERS: a starters or substitutes group that lists a player the answer does not
   hold raises (part of the list is missing; names the participant position); an official answer
   that gives no record raises.
6. DUPLICATES: the same player (same participant, same source player id) twice: the FIRST is
   kept, each later copy is dropped with one warning naming both positions. A dropped copy is
   still checked like any entry, so a broken copy raises. A player with no id cannot be in a
   group and raises in step 5, so no player is ever merged without a reliable key.
7. SANITY, flagged with a warning and the records kept (`lineups_checks.py`): starters per team
   not 11, a bench above 20, a shirt number twice in one team, a team without exactly one starting
   goalkeeper.

WHAT RAISES (`SourceFormatError`, naming positions, never a value): everything above, a participant
name that differs from the caller's name for its side, a side that is not HOME or AWAY, a player in
groups with different roles. The first failing entry stops the parse: never a partial result.
Anything else that a parser may raise inside is turned into `SourceFormatError` by
`fetch_and_parse`.
"""

from pydantic import ValidationError

from fanfeed.domain.enums import LineupRole
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.events_checks import check_content_type, shown
from fanfeed.sources.flashscore.incident_side import AWAY_SIDE, HOME_SIDE, resolve_team_name
from fanfeed.sources.flashscore.lineup_availability import classify_lineup_availability
from fanfeed.sources.flashscore.lineup_mapping import lookup_group, lookup_role
from fanfeed.sources.flashscore.lineups_checks import (
    check_groups_match_players,
    check_no_errors_key,
    check_team_sizes,
    sanity_warnings,
)
from fanfeed.sources.flashscore.lineups_reader import (
    RawLineupEntries,
    RawLineupEntry,
    read_raw_lineup_entries,
)
from fanfeed.sources.parsing import (
    Capability,
    LineupAvailability,
    ParseResult,
    answer_is_empty,
    build_result,
    changed_format,
)
from fanfeed.sources.records import LineupEntryRecord


def _broken(raw: RawResponse, position: int, problem: str) -> SourceFormatError:
    return changed_format(raw.source, f"lineup entry at position {position}: {problem}")


def _check_team_names(raw: RawResponse, reading: RawLineupEntries, home: str, away: str) -> None:
    """Where the answer names a team, it must be the name the caller passed for that side."""
    expected = {HOME_SIDE: home, AWAY_SIDE: away}
    for participant in reading.participants:
        side = participant.participant_side
        wanted = expected.get(side) if side is not None else None
        name = participant.participant_name
        if wanted is not None and name is not None and name != wanted:
            raise changed_format(
                raw.source,
                f"participant at position {participant.index}: the team name does not match",
            )


def _role_of(raw: RawResponse, entry: RawLineupEntry) -> LineupRole:
    roles = {
        row.role
        for group_type in entry.group_types
        if (row := lookup_group(group_type)) is not None and row.role is not None
    }
    if not roles:
        raise _broken(raw, entry.position, "no starter or bench group lists the player")
    if len(roles) > 1:
        raise _broken(raw, entry.position, "the groups give the player two different roles")
    return next(iter(roles))


def _shirt_number(raw: RawResponse, entry: RawLineupEntry) -> int | None:
    text = entry.number
    if text is None or not text.strip():
        return None
    stripped = text.strip()
    if not (stripped.isascii() and stripped.isdecimal()):
        raise _broken(raw, entry.position, "the shirt number is not a whole number")
    return int(stripped)


def _position_of(entry: RawLineupEntry) -> tuple[str | None, str | None]:
    """The raw position text and a warning line when it comes from an unrecognised role."""
    for role in entry.roles or ():
        row = lookup_role(role.suffix, role.title)
        if row is not None:
            if row.is_position:
                return row.title, None
            continue
        if role.title is not None and role.title.strip():
            warning = (
                f"entry at position {entry.position}: unrecognised player role, "
                "its text was used as the position"
            )
            return role.title, warning
    return None, None


def _record(
    raw: RawResponse, entry: RawLineupEntry, match_id: str, team: str, warnings: list[str]
) -> LineupEntryRecord:
    if entry.player_id is None or not entry.player_id.strip():
        raise _broken(raw, entry.position, "the player id is missing")
    name = entry.list_name
    if name is None or not name.strip():
        raise _broken(raw, entry.position, "the player name is missing")
    role = _role_of(raw, entry)
    number = _shirt_number(raw, entry)
    if number is None:
        warnings.append(f"entry at position {entry.position}: the shirt number is missing")
    position, warning = _position_of(entry)
    if warning is not None:
        warnings.append(warning)
    record: LineupEntryRecord | None = None
    try:
        record = LineupEntryRecord.model_validate(
            {
                "source": raw.source,
                "fetched_at": raw.fetched_at,
                "match_id": match_id,
                "team_name": team,
                "player_name": name,
                "role": role,
                "shirt_number": number,
                "position": position,
                "source_player_id": entry.player_id,
            }
        )
    except ValidationError:
        record = None
    # Raised outside the `except` block: the validation error holds body values.
    if record is None:
        raise _broken(raw, entry.position, "the lineup record was refused")
    return record


def parse_lineups(
    raw: RawResponse, *, match_id: str, home_team_name: str, away_team_name: str
) -> ParseResult[LineupEntryRecord]:
    """Parse a Flashscore `dlie2` answer into lineup entry records. Pure: see the module text."""
    for value in (match_id, home_team_name, away_team_name):
        if not value.strip():
            raise ValueError("the match id and both team names must not be blank")
    if answer_is_empty(raw, Capability.LINEUPS):
        return build_result(raw, (), availability=LineupAvailability.ABSENT)
    check_content_type(raw)
    check_no_errors_key(raw)
    reading = read_raw_lineup_entries(raw)
    availability = classify_lineup_availability(reading)
    _check_team_names(raw, reading, home_team_name, away_team_name)

    warnings: list[str] = []
    if reading.skipped_non_players:
        warnings.append(f"skipped {reading.skipped_non_players} non-player entries")
    if availability is not LineupAvailability.OFFICIAL:
        if reading.entries:
            warnings.append(
                f"{availability.value} lineup: {len(reading.entries)} player entries "
                "were not made records"
            )
        if availability is LineupAvailability.ABSENT and not any(
            p.has_block_key for p in reading.participants
        ):
            raise changed_format(
                raw.source, "no participant has a lineup key: the answer is not a lineup answer"
            )
        return build_result(
            raw,
            (),
            skipped=reading.skipped_non_players + len(reading.entries),
            warnings=warnings,
            availability=availability,
        )

    check_team_sizes(raw, reading)
    records: list[LineupEntryRecord] = []
    by_side: dict[str, list[LineupEntryRecord]] = {}
    first_at: dict[tuple[int, str], int] = {}
    for entry in reading.entries:
        team = resolve_team_name(
            entry.participant_side, entry.position, home_team_name, away_team_name
        )
        record = _record(raw, entry, match_id, team, warnings)
        key = (entry.participant_index, record.source_player_id or "")
        kept_at = first_at.get(key)
        if kept_at is not None:
            warnings.append(
                f"duplicate player id {shown(record.source_player_id or '')}: kept the entry at "
                f"position {kept_at}, dropped the entry at position {entry.position}"
            )
            continue
        first_at[key] = entry.position
        records.append(record)
        if entry.participant_side is not None:
            by_side.setdefault(entry.participant_side, []).append(record)
    check_groups_match_players(raw, reading)
    if not records:
        raise changed_format(raw.source, "an official lineup answer gave no player entry")
    warnings.extend(sanity_warnings(by_side))
    return build_result(
        raw,
        records,
        skipped=reading.skipped_non_players,
        warnings=warnings,
        availability=availability,
    )
