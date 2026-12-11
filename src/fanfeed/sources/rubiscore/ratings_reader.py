"""Rubiscore raw ratings reader (A15 step 2): the `playerStats` list, read as raw entries.

A pure function from the A06b `RawResponse` of the match data request to the raw player rating
entries of one match. No I/O, no network, no clock, no logging. Nothing is mapped, converted or
judged here: every value is exactly as the sample has it (a number stays a number, `0` stays the
integer 0, nothing is rounded, no scale is applied, no team or player is resolved). Rating
records, the rating scale, the meaning of `0`, the handling of single broken entries and of
truncated answers are later steps (A15a and A15b). The format helpers are in `match_answer.py`.

WHAT THE SAMPLE LOOKS LIKE (observed in samples: `match_detail_live_20261129-164103.json`, 40
entries, see docs/BUILD_LOG.md, "A15 step 1: sample study and request configuration"). The
ratings are the list `data.match.playerStats`, one object per squad member (20 per team), in the
order of ascending `playerId`, NOT grouped by team and NOT starters first:

    {"playerId": 774583, "teamId": 44, "rating": 6.83, "minutes": 10, "passes": 5,
     "passesAccurate": 5}

Observed: `playerId`, `teamId`, `rating` and `minutes` are in all 40 entries (whole numbers,
except `rating`, a number with at most 2 decimals; `rating` is the integer 0 for the 18 players
who have not played). `passes` is in 21 entries and `passesAccurate` in 20 of those (an entry can
have `passes` without `passesAccurate`, and a rated player can have neither). The sample has no
other key in `playerStats`. Keys that are not listed here are ignored.

The `lineups` lists of the same answer also have a `rating` key, but it is `null` for all 40
players in the sample and is NOT read here.

TEAM SIDE. `playerStats` has no side of its own, only `teamId`. The side is found by comparing
that id with `data.match.home.teamId` and `data.match.away.teamId` (see `MatchTeamIds`): the text
`home` or `away`, the words the sample itself uses elsewhere (`motm.side`). It is None when the
entry has no `teamId` or the id is neither of the two. That is the only thing worked out here.

WHAT THE READER DOES
- Walks `playerStats` in the order of the file. `position` is the index of the entry in this
  order (0, 1, 2...).
- An item is a player entry when it is an object with a whole-number `playerId`. Any other item
  is a skipped marker and is only counted. UNVERIFIED: this rule is a guess for items that the
  sample does not hold. The sample has no such item (0 skipped markers).
- A field the item does not have stays None (never 0, never an empty value, never a guess). A
  field that is there but has another type than the one observed also gives None: telling
  "missing" from "wrong type" and handling broken single entries is A15b.

WHEN IT RAISES
`SourceFormatError` (through `changed_format`, so the text never holds the body or a piece of
it) only when the overall structure is not recognised (see `match_answer.py`), or when
`data.match` has no `playerStats` list. An empty `playerStats` list is NOT an error: it gives no
entries. UNVERIFIED: whether an answer for a match that has not started has no `playerStats`
key (no such sample); until that is known such an answer raises (A15b step 1 kept it: a
renamed key must not become a silent empty result).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import changed_format
from fanfeed.sources.rubiscore.match_answer import (
    list_of,
    mapping_of,
    number_of,
    read_match,
    read_team_ids,
    whole_number_of,
)

# Observed in samples: the key of the ratings list inside `data.match`.
PLAYER_STATS_KEY: Final = "playerStats"


@dataclass(frozen=True, slots=True)
class RawRatingEntry:
    """One item of `data.match.playerStats`. Every value is exactly as in the sample.

    The names are the sample's own keys in snake case. Each one says where it sits; all of them
    are "observed in samples" (the first four in all 40 entries, the last two in fewer, see the
    module text). None means the key was not there (or had another type than the one observed).
    """

    # Index among the player entries of the answer, in source order (0, 1, 2...). Not in the
    # sample: it is the place of the entry in the list.
    position: int
    # `home` or `away`, from `teamId` and `data.match.home|away.teamId` (see the module text), or
    # None. Not in the sample's `playerStats`: worked out from the three ids.
    team_side: str | None
    # `playerStats[].playerId`. Always set (an item without one is a skipped marker). Whole
    # number. The ids in this list do not always equal the ids in `lineups` (docs/BUILD_LOG.md).
    player_id: int
    # `playerStats[].teamId`: whole number (44 and 66 in the sample).
    team_id: int | None
    # `playerStats[].rating`: a number as the file writes it. Non-zero values are floats with 1
    # or 2 decimals (6.3, 5.89); the integer 0 is what the sample shows for a player with
    # `minutes` 0. The scale is NOT shown by the sample, and what `0` means is decided in A15a.
    rating: int | float | None
    # `playerStats[].minutes`: whole number (10, or 0 for a player who has not played).
    minutes: int | None
    # `playerStats[].passes` and `playerStats[].passesAccurate`: whole numbers, only in some
    # entries (21 and 20 of 40 in the sample). Meaning UNVERIFIED: not used for ratings.
    passes: int | None
    passes_accurate: int | None


@dataclass(frozen=True, slots=True)
class RawRatingEntries:
    """What the reader returns: the entries in source order and how many markers were skipped."""

    entries: tuple[RawRatingEntry, ...]
    # Items of `playerStats` that are not player entries (see the module text). Observed: 0.
    skipped_markers: int


def read_raw_rating_entries(raw: RawResponse) -> RawRatingEntries:
    """Read the raw rating entries of a Rubiscore match data answer. Pure: see the module text.

    Raises `SourceFormatError` only when the overall structure is not recognised.
    """
    return read_entries_of_match(raw, read_match(raw))


def read_entries_of_match(raw: RawResponse, match: Mapping[str, object]) -> RawRatingEntries:
    """The same reading for a `data.match` object that the caller already holds (A15b step 1).

    `raw` is only used for the source in an error. Raises `SourceFormatError` when `data.match`
    has no `playerStats` list.
    """
    items = list_of(match.get(PLAYER_STATS_KEY))
    if items is None:
        raise changed_format(raw.source, "the answer has no data.match.playerStats list")
    team_ids = read_team_ids(match)
    entries: list[RawRatingEntry] = []
    skipped = 0
    for item in items:
        values = mapping_of(item)
        player_id = None if values is None else whole_number_of(values, "playerId")
        if values is None or player_id is None:
            skipped += 1
            continue
        team_id = whole_number_of(values, "teamId")
        entries.append(
            RawRatingEntry(
                position=len(entries),
                team_side=team_ids.side_of(team_id),
                player_id=player_id,
                team_id=team_id,
                rating=number_of(values, "rating"),
                minutes=whole_number_of(values, "minutes"),
                passes=whole_number_of(values, "passes"),
                passes_accurate=whole_number_of(values, "passesAccurate"),
            )
        )
    return RawRatingEntries(entries=tuple(entries), skipped_markers=skipped)
