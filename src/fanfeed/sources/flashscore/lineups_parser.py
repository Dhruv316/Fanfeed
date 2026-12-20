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

AVAILABILITY. The result's `availability` is `official`, `predicted` or `absent`. Only an
official answer gives records. A predicted or absent answer gives NO records, one warning line,
and `skipped` counts the player entries that were left out.

SKIPPED AND COUNTED (`ParseResult.skipped`): the reader's non-player entries (coaches, missing
and unsure players), and every player entry that is not made a record (all of a predicted or
absent answer, and the players of a `predictedLineup` block that sits next to an official one).

WHAT RAISES (`SourceFormatError`, naming the entry position, never a value): a body that is
not the expected structure (the reader), a content type that is not JSON, an availability that
cannot be decided, a participant name that differs from the caller's name for its side, a side
that is not HOME or AWAY, a player in no group or in groups with different roles, no player
name, a shirt number that is not a whole number, a record the model refuses. The first failing
entry stops the parse: never a partial result. HTTP 204 and an empty body give an empty result
with the availability `absent` (A06b: a lineup may not be published; UNVERIFIED for the site).

NOT HERE (A13e): duplicate players, the number of starters or bench players, truncation, the
contract kit, the adapter.
"""

from pydantic import ValidationError

from fanfeed.domain.enums import LineupRole
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.events_checks import check_content_type
from fanfeed.sources.flashscore.incident_side import AWAY_SIDE, HOME_SIDE, resolve_team_name
from fanfeed.sources.flashscore.lineup_availability import classify_lineup_availability
from fanfeed.sources.flashscore.lineup_mapping import lookup_group, lookup_role
from fanfeed.sources.flashscore.lineups_reader import (
    OFFICIAL_BLOCK_KEY,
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
    name = entry.list_name
    if name is None or not name.strip():
        raise _broken(raw, entry.position, "the player name is missing")
    role = _role_of(raw, entry)
    number = _shirt_number(raw, entry)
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
        return build_result(
            raw,
            (),
            skipped=reading.skipped_non_players + len(reading.entries),
            warnings=warnings,
            availability=availability,
        )

    records: list[LineupEntryRecord] = []
    left_out = 0
    for entry in reading.entries:
        if entry.block_key != OFFICIAL_BLOCK_KEY:
            left_out += 1
            continue
        team = resolve_team_name(
            entry.participant_side, entry.position, home_team_name, away_team_name
        )
        records.append(_record(raw, entry, match_id, team, warnings))
    if left_out:
        warnings.append(f"skipped {left_out} entries of a predicted block next to an official one")
    return build_result(
        raw,
        records,
        skipped=reading.skipped_non_players + left_out,
        warnings=warnings,
        availability=availability,
    )
