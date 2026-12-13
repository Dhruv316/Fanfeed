"""365Scores `parse_scores365_lineups` (A17b step 3): raw response -> A06b lineup entry records.

It only ASSEMBLES existing pieces, as `parse_scores365_match_events` does: `read_lineups` (raw
entries), `read_game_detail` (the payload team ids and names), `lookup_lineup_status` (the
mapping) and `resolve_team_name` (the step 1 team side rule), then `build_result` (source,
`fetched_at` of the response, SHA-256 of the body). Pure: no I/O, no clock, no logging.

THE RECORD (observed in samples: docs/BUILD_LOG.md, "A17b step 3")
- `match_id`: the game `id` as text. `team_name`: the payload name of the side's team (the
  caller's names are only a cross-check and must be equal, the step 1 rule).
- `player_name`: `game.members[].name` exactly as written. `source_player_id`: the lineup member
  `id` as text (the same id as `playerId` in the events, so the two can be joined later).
- `role`: status 1 -> starter, 2 -> bench. `shirt_number`: `jerseyNumber` (None when missing).
  `position`: the raw `position.name` (not mapped), None when missing.
- Not carried (the A06b record has no field): formation texts, the detailed role, ranking, yard
  position, substitution, injury, athlete id, short name.

SKIPPED AND COUNTED (`ParseResult.skipped`, one warning per entry that the reader passed on):
- the reader's non-player markers (the coaches): counted, with one summary line;
- a "Missing" player (status 3): not a lineup entry;
- a status no sample shows: never guessed.

WHAT RAISES (`Scores365LineupError`, named by the entry position, never a value): a status text
that contradicts the status, no player name, a side that is not home or away, a record the model
refuses (for example a shirt number of 0). Team side errors are `Scores365SideError`.
The first failing entry stops the parse: never a partial result.

HARDENING (A17c step 4, docs/BUILD_LOG.md). The A17b mapping above is unchanged.
1. ANSWER. `answer_checks.open_answer` runs first, with `Capability.LINEUPS`: HTTP 204 and an
   empty or whitespace body give a valid empty result (A06b table); a wrong content type, a body
   that is not one JSON object (every cut document), an update answer or no `game` object raise.
   No plausibility guard is needed for truncation (every sample is one JSON object).
2. EMPTY OR UNPUBLISHED LINEUP. A competitor without a `lineups` object, a `lineups` object with
   no `members` list, or `"members": []` is a valid empty result (A06b, A17b). No sample shows it.
   UNVERIFIED: that the site sends this shape; a game with no `events` list still raises in
   `read_game_detail` (A17b behavior, unchanged).
3. LOST MARKER OR ID. A lineup item that is not an object, has no whole-number `status` (the
   starter or bench marker; step `marker`), or has a status other than 4 but no whole-number
   `id` (step `fields`) raises, named by its position. Before this step the reader counted it as
   a coach. A coach (status 4, with or without an id) is still only counted.
4. NO NAME: raises (step `fields`), as before. A side that is not home or away, or that does not
   match the team id, raises (step `side`), as before.
5. DUPLICATES. The same lineup member `id` twice for the SAME side: the first is kept, the later
   copy is dropped with one warning (`duplicate_warning`). The same id on the other side is a
   different entry. Entries without an id are never records (rule 3), so there is no "same name
   and shirt number" case: two players with the same name and number but different ids are NOT
   merged.
6. STARTERS above MAX_STARTERS_PER_TEAM (11) for one side: kept, one warning. Samples: exactly
   11 for each of the four lineups.
7. BENCH above MAX_BENCH_PER_TEAM (25) for one side: kept, one warning. Samples: 12 and 12
   (finished), 9 and 9 (live). The bound is generous: match day benches are far smaller.
8. An unrecognised status stays skipped and counted (A17b).
The first failing entry stops the parse: never a partial result.
"""

from collections import Counter
from collections.abc import Mapping
from typing import Final, Literal

from pydantic import ValidationError

from fanfeed.domain.enums import LineupRole, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import Capability, ParseResult, build_result, empty_result
from fanfeed.sources.records import LineupEntryRecord
from fanfeed.sources.scores365.answer_checks import duplicate_warning, open_answer
from fanfeed.sources.scores365.answer_format import list_of, mapping_of, whole_number_of
from fanfeed.sources.scores365.event_side import resolve_team_name
from fanfeed.sources.scores365.game_detail_reader import (
    AWAY_KEY,
    GAME_KEY,
    HOME_KEY,
    MEMBERS_KEY,
    read_game_detail,
)
from fanfeed.sources.scores365.lineup_mapping import lookup_lineup_status
from fanfeed.sources.scores365.lineup_reader import (
    LINEUPS_KEY,
    MANAGEMENT_STATUS,
    RawLineupEntry,
    read_lineups,
)

LineupStep = Literal["marker", "fields", "side", "record"]

_SIDES: Final = ("home", "away")

# Bounds of rules 6 and 7: flagged, never an error.
MAX_STARTERS_PER_TEAM: Final = 11
MAX_BENCH_PER_TEAM: Final = 25


class Scores365LineupError(SourceFormatError, ValueError):
    """One lineup entry could not be turned into a record. `position` is the entry's index among
    the lineup entries and `step` the step that failed. The text never holds a value."""

    def __init__(self, source: Source, message: str, position: int, step: LineupStep) -> None:
        super().__init__(source, message)
        self.args = (source, message, position, step)
        self.position = position
        self.step: LineupStep = step


def _error(position: int, step: LineupStep, what: str) -> Scores365LineupError:
    return Scores365LineupError(
        Source.SCORES365, f"entry {position}, step {step}: {what}", position, step
    )


def _check_lost_markers(top: Mapping[str, object]) -> None:
    """Rule 3: a lineup item that lost its marker or id is never counted as a coach."""
    game = mapping_of(top.get(GAME_KEY)) or {}
    position = 0  # the number of entries before the item, as the reader counts them
    for key in (HOME_KEY, AWAY_KEY):
        block = mapping_of(game.get(key))
        lineups = None if block is None else mapping_of(block.get(LINEUPS_KEY))
        if lineups is None:
            continue
        for item in list_of(lineups.get(MEMBERS_KEY)) or []:
            member = mapping_of(item)
            if member is None:
                raise _error(position, "fields", "a lineup item is not an object")
            status = whole_number_of(member, "status")
            if status is None:
                raise _error(position, "marker", "the starter or bench marker is missing")
            if status == MANAGEMENT_STATUS:
                continue
            if whole_number_of(member, "id") is None:
                raise _error(position, "fields", "the player id is missing")
            position += 1


def _size_warnings(roles: Counter[tuple[str, LineupRole]]) -> list[str]:
    """Rules 6 and 7. `roles` counts the records per side and role."""
    lines: list[str] = []
    for side in _SIDES:
        if roles[(side, LineupRole.STARTER)] > MAX_STARTERS_PER_TEAM:
            lines.append(
                f"implausible lineup for the {side} side: more than "
                f"{MAX_STARTERS_PER_TEAM} starters, kept"
            )
        if roles[(side, LineupRole.BENCH)] > MAX_BENCH_PER_TEAM:
            lines.append(
                f"implausible lineup for the {side} side: more than "
                f"{MAX_BENCH_PER_TEAM} on the bench, kept"
            )
    return lines


def _record(
    raw: RawResponse,
    match_id: str,
    entry: RawLineupEntry,
    role_value: object,
    team: str,
) -> LineupEntryRecord:
    name = entry.name
    if name is None or not name.strip():
        raise _error(entry.position, "fields", "the player's name is missing")
    problem: str | None = None
    record: LineupEntryRecord | None = None
    try:
        record = LineupEntryRecord.model_validate(
            {
                "source": raw.source,
                "fetched_at": raw.fetched_at,
                "match_id": match_id,
                "team_name": team,
                "player_name": name,
                "role": role_value,
                "shirt_number": entry.jersey_number,
                "position": entry.player_position_name,
                "source_player_id": str(entry.member_id),
            }
        )
    except ValidationError as refused:
        names = ", ".join(
            sorted({".".join(str(part) for part in e["loc"]) for e in refused.errors()})
        )
        problem = f"the record was refused (fields: {names or 'a combination of fields'})"
    # Raised outside the `except` block so the validation error (which holds values) is not
    # reachable as `__context__`.
    if record is None:
        raise _error(entry.position, "record", problem or "the record was refused")
    return record


def parse_scores365_lineups(
    raw: RawResponse,
    *,
    home_team_name: str | None = None,
    away_team_name: str | None = None,
) -> ParseResult[LineupEntryRecord]:
    """Parse a 365Scores game data answer into lineup entry records, in source order. Pure.

    Team names are optional: the payload names are used, and names given here must equal them.
    Raises `SourceFormatError` (or a subclass) and never returns a partial result. HTTP 204 and
    an empty body give an empty result.
    """
    top = open_answer(raw, Capability.LINEUPS, "game")
    if top is None:
        return empty_result(raw)
    lineups = read_lineups(raw)
    detail = read_game_detail(raw)
    _check_lost_markers(top)
    home, away = detail.game.home, detail.game.away
    match_id = str(lineups.game_id)
    records: list[LineupEntryRecord] = []
    warnings: list[str] = []
    skipped = lineups.skipped_markers
    first_seen: dict[str, dict[str, int]] = {side: {} for side in _SIDES}
    roles: Counter[tuple[str, LineupRole]] = Counter()
    if lineups.skipped_markers:
        warnings.append(f"skipped {lineups.skipped_markers} non-player markers (coaches)")
    for entry in lineups.entries:
        if entry.side not in _SIDES:
            raise _error(entry.position, "side", "the side is neither home nor away")
        row = lookup_lineup_status(entry.status_id)
        if row is None:
            warnings.append(
                f"skipped entry at position {entry.position}: unrecognised status "
                f"(status id {entry.status_id})"
            )
            skipped += 1
            continue
        if entry.status_text is not None and entry.status_text != row.status_text:
            raise _error(entry.position, "marker", "the status text contradicts the status")
        if row.role is None:
            warnings.append(
                f"skipped entry at position {entry.position}: not a lineup entry "
                f"(status id {entry.status_id})"
            )
            skipped += 1
            continue
        team = resolve_team_name(
            entry.team_id,
            entry.position,
            home_team_id=None if home is None else home.id,
            away_team_id=None if away is None else away.id,
            home_team_name=home_team_name,
            away_team_name=away_team_name,
            payload_home_name=None if home is None else home.name,
            payload_away_name=None if away is None else away.name,
        )
        block = home if entry.side == "home" else away
        if block is None or block.id != entry.team_id:
            raise _error(entry.position, "side", "the side does not match the team id")
        record = _record(raw, match_id, entry, row.role, team)
        dropped = duplicate_warning(
            first_seen[entry.side], f"{entry.side} player", str(entry.member_id), entry.position
        )
        if dropped is not None:
            warnings.append(dropped)
            continue
        records.append(record)
        roles[(entry.side, row.role)] += 1
    warnings.extend(_size_warnings(roles))
    return build_result(raw, records, skipped=skipped, warnings=warnings)
