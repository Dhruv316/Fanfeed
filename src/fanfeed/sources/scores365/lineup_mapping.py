"""365Scores lineup mapping (A17b step 3): the starter or bench marker of a lineup member.

ONE place for the mapping, as typed immutable rows (`LINEUP_STATUS_ROWS`). Evidence is in
docs/BUILD_LOG.md, "A17b step 3". Observed in samples (the FINISHED game 4750769 and the LIVE
game 4741992, four lineups, 99 lineup members; counts finished F and live L):

| status | statusText | our role | F | L |
|---|---|---|---|---|
| 1 | Starting | starter | 22 | 22 |
| 2 | Substitute | bench | 24 | 18 |
| 3 | Missing | none: injured or doubtful, not in the squad list of the match, skipped | 4 | 5 |
| 4 | Management | none: the coach, skipped (the reader already counts it as a marker) | 2 | 2 |

The key is the member's whole-number `status`. Its `statusText` must agree when present: a
`status` with another text than the row's is a contradiction and raises in the parser. Any other
`status` value is "not observed in samples" and is never guessed (skipped and counted).
The position is NOT mapped: the A06b lineup record has a free text `position` with no defined
vocabulary, so the raw `position.name` is carried as written ("Goalkeeper", "Defender",
"Midfielder", "Attacker" in the samples).
"""

from dataclasses import dataclass
from typing import Final

from fanfeed.domain.enums import LineupRole


@dataclass(frozen=True, slots=True)
class LineupStatusRow:
    """One row: the raw status id and text, and the role (None: not a lineup entry)."""

    status_id: int
    status_text: str
    role: LineupRole | None
    why_not_an_entry: str | None


LINEUP_STATUS_ROWS: Final[tuple[LineupStatusRow, ...]] = (
    LineupStatusRow(1, "Starting", LineupRole.STARTER, None),
    LineupStatusRow(2, "Substitute", LineupRole.BENCH, None),
    LineupStatusRow(3, "Missing", None, "injured or doubtful"),
    LineupStatusRow(4, "Management", None, "coach"),
)

_BY_ID: Final = {row.status_id: row for row in LINEUP_STATUS_ROWS}


def lookup_lineup_status(status_id: int) -> LineupStatusRow | None:
    """The row for a raw `status`, or None for a value no sample shows. Pure."""
    return _BY_ID.get(status_id)
