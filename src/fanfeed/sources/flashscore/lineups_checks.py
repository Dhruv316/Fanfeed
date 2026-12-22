"""Flashscore lineups parser checks (A13e): limits and structure checks, all pure.

Used by `lineups_parser.py`. No I/O, no network, no clock, no logging. No message built here ever
holds body text: only positions, the words home and away, counts and the limits below.

THE LIMITS (generous on purpose; they catch a broken or doubled answer, not an odd match). The
samples decide what is normal: the four lineup samples hold 8 team blocks (docs/BUILD_LOG.md,
"A13a" and "A13e").
- `EXPECTED_STARTERS` = 11. An OFFICIAL lineup of one team with more or fewer starters is FLAGGED:
  the records are kept and the result gets a warning (the A06b way for a value that is odd but
  readable: see the minute warning of the events parser; a parser does not judge values, A11
  does). The samples show 11 starters in all 6 official team blocks, no exception.
- `MAX_BENCH_PER_TEAM` = 20, FLAGGED above it. The samples show 9 and 12. Rules of football allow
  more than 9, so the bound is far above what the samples show.
- `MAX_PLAYERS_PER_TEAM` = 60, an ERROR above it (`SourceFormatError`): the samples top out at
  23, so more than 60 means a doubled or broken answer (the same idea as the events parser's
  25 goals for one side).
- Shirt numbers: two players of one team with the same number are FLAGGED. The samples show every
  number once per team (8 team blocks).
- GOALKEEPER (replaces "a starter without a position"): the data has NO position field. Only the
  goalkeeper has a position word (`lineup_mapping.py`), so an outfield starter without a
  position is NORMAL and is not flagged. What the samples do show is exactly one starter with the
  goalkeeper position in every one of the 6 official team blocks. A team with no such starter, or
  with more than one, is FLAGGED.
- GROUPS AND PLAYERS (a plausibility guard, not a count): in all 8 team blocks the ids that the
  `STARTERS` and `SUBSTITUTES` groups list are exactly the ids of the block's `players`. A group
  that lists an id the answer does not hold is an ERROR: part of the player list is missing.

ERRORS KEY. A top-level `errors` key (a GraphQL answer that reports problems) is an ERROR even
when `data` is also there. UNVERIFIED for Flashscore: no sample has it (the same as the events
parser).
"""

from collections.abc import Mapping, Sequence
from typing import Final

from fanfeed.domain.enums import LineupRole
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.events_checks import ERRORS_KEY
from fanfeed.sources.flashscore.incident_side import AWAY_SIDE, HOME_SIDE
from fanfeed.sources.flashscore.lineup_mapping import (
    GOALKEEPER_TITLE,
    STARTERS_GROUP,
    SUBSTITUTES_GROUP,
)
from fanfeed.sources.flashscore.lineups_reader import OFFICIAL_BLOCK_KEY, RawLineupEntries
from fanfeed.sources.flashscore.pq_answer import decode_answer
from fanfeed.sources.parsing import changed_format
from fanfeed.sources.records import LineupEntryRecord

EXPECTED_STARTERS: Final = 11
MAX_BENCH_PER_TEAM: Final = 20
MAX_PLAYERS_PER_TEAM: Final = 60

_SIDE_LABELS: Final = {HOME_SIDE: "home", AWAY_SIDE: "away"}


def check_no_errors_key(raw: RawResponse) -> None:
    """Raise `SourceFormatError` when the answer has a top-level `errors` key."""
    answer = decode_answer(raw)
    if isinstance(answer, dict) and ERRORS_KEY in answer:
        raise changed_format(raw.source, "the answer reports errors")


def check_team_sizes(raw: RawResponse, reading: RawLineupEntries) -> None:
    """Raise when one participant's official block holds more than `MAX_PLAYERS_PER_TEAM`."""
    for participant in reading.participants:
        block = participant.official
        if block is not None and (block.players_count or 0) > MAX_PLAYERS_PER_TEAM:
            raise changed_format(
                raw.source,
                f"participant at position {participant.index}: more than "
                f"{MAX_PLAYERS_PER_TEAM} players in the lineup",
            )


def check_groups_match_players(raw: RawResponse, reading: RawLineupEntries) -> None:
    """Raise when a starters or substitutes group lists an id that its block does not hold."""
    held: dict[int, set[str]] = {}
    for entry in reading.entries:
        if entry.block_key == OFFICIAL_BLOCK_KEY and entry.player_id is not None:
            held.setdefault(entry.participant_index, set()).add(entry.player_id)
    for participant in reading.participants:
        block = participant.official
        if block is None or not block.players_count:
            continue
        ids = held.get(participant.index, set())
        for group in block.groups or ():
            if group.group_type not in (STARTERS_GROUP, SUBSTITUTES_GROUP):
                continue
            if any(player_id not in ids for player_id in group.player_ids or ()):
                raise changed_format(
                    raw.source,
                    f"participant at position {participant.index}: a lineup group lists "
                    "a player that the answer does not hold",
                )


def _side_warnings(label: str, records: Sequence[LineupEntryRecord]) -> list[str]:
    lines: list[str] = []
    starters = [record for record in records if record.role is LineupRole.STARTER]
    bench = len(records) - len(starters)
    if len(starters) != EXPECTED_STARTERS:
        lines.append(
            f"{label} team: {len(starters)} starters in an official lineup, "
            f"expected {EXPECTED_STARTERS}"
        )
    if bench > MAX_BENCH_PER_TEAM:
        lines.append(f"{label} team: {bench} bench players, more than {MAX_BENCH_PER_TEAM}")
    goalkeepers = sum(1 for record in starters if record.position == GOALKEEPER_TITLE)
    if starters and goalkeepers != 1:
        lines.append(
            f"{label} team: {goalkeepers} starters with the goalkeeper position, expected 1"
        )
    numbers = [record.shirt_number for record in records if record.shirt_number is not None]
    repeated = len(numbers) - len(set(numbers))
    if repeated:
        lines.append(f"{label} team: {repeated} players share a shirt number with another player")
    return lines


def sanity_warnings(records_by_side: Mapping[str, Sequence[LineupEntryRecord]]) -> list[str]:
    """The warning lines for odd but readable lineups, home side first. Pure. See the module
    text for each bound. A side with no records at all is not judged here."""
    lines: list[str] = []
    for side in (HOME_SIDE, AWAY_SIDE):
        records = records_by_side.get(side)
        if records:
            lines.extend(_side_warnings(_SIDE_LABELS[side], records))
    return lines
