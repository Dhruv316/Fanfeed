"""Flashscore incident team side (A13b step 1): the raw side marker -> the team name.

A pure function. No I/O, no clock, no logging. A raw incident has no side of its own; it sits in
a player of the event participant whose `type.side` is `HOME` or `AWAY` (observed in samples:
`lineups_finished_20261207-105333.json` and `match_detail_live_20261129-164504.json`, both
participants, HOME first). The A13 reader keeps that text as `RawIncidentEntry.participant_side`.

The marker is compared exactly (no trimming, no change of case): `HOME` and `AWAY` are the only
values in the samples. The team names are PARAMETERS (the caller passes the Flashscore names that
the A07 fixture records hold) and are returned exactly as given. Nothing is matched or resolved
to an internal id here, and player names are not touched.

WHAT THIS DOES NOT DECIDE. For an own goal the holder's side is the side of the player who
scored it, which is not the team the goal counts for. No sample has an own goal, and the kind
table does not map one, so this case does not reach this function yet (see docs/BUILD_LOG.md).

WHEN IT RAISES
`SourceFormatError` through `changed_format` for a marker that is not `HOME` or `AWAY` (or is
missing): the message names the POSITION of the entry, never the marker. A blank team name
for the chosen side is a programming error of the caller and raises `ValueError`.
"""

from typing import Final

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.parsing import changed_format

# Observed in samples: the two values of `eventParticipants[].type.side`.
HOME_SIDE: Final = "HOME"
AWAY_SIDE: Final = "AWAY"


def _unknown_side(position: int) -> SourceFormatError:
    description = f"incident entry at position {position}: the side marker is not HOME or AWAY"
    return changed_format(Source.FLASHSCORE, description)


def resolve_team_name(
    side: str | None, position: int, home_team_name: str, away_team_name: str
) -> str:
    """The team name for the raw side marker of the entry at `position`. Pure.

    `HOME` gives `home_team_name` and `AWAY` gives `away_team_name`, both exactly as passed.
    Raises `SourceFormatError` (naming the position, not the marker) for any other marker.
    """
    if side == HOME_SIDE:
        name = home_team_name
    elif side == AWAY_SIDE:
        name = away_team_name
    else:
        raise _unknown_side(position)
    if not name.strip():
        raise ValueError("the team name for this side is empty")
    return name
