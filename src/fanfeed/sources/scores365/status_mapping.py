"""365Scores status mapping (A17a step 1): raw status group and text -> our provisional status.

ONE table, `STATUS_TABLE` (typed, immutable rows), and one pure function, `map_raw_status`. No
I/O, no clock, no logging. The input is the two raw status values of a raw entry exactly as the A17
readers return them (`status_group` and `status_text` of `RawGameEntry` and `RawGameDetailGame`).
Nothing is trimmed, lower-cased or converted: a pair is mapped only if it is exactly a row.

WHY THIS KEY. The day lists have NO `statusId`; only `statusGroup` and the texts. The game data has
`statusId` too, but only two values were seen (3 and 6) and both come with a `statusGroup` and a
`statusText` that are rows below. So the pair (`statusGroup`, `statusText`) is the one key that
exists in every sample. `shortStatusText` ("Sched.", "HT", "Canc.") and `statusId` are not part
of the key.

WHAT THE SAMPLES SHOW (observed in samples: every `statusGroup`/`statusText` pair in the 15 files
of tests/fixtures/scores365, see docs/BUILD_LOG.md, "A17a step 1: status table and kickoff
conversion", for the counts): eight distinct pairs, no other. Each is a row below.

HOW SURE EACH MEANING IS. The pair is observed; the MEANING is read from the English text and from
the group, never stated by the source: UNVERIFIED. `After Penalties` is mapped to FINISHED because
the sample games have `statusGroup` 4 like the other finished games and a win text; the match
status has no member that says "penalties", so that detail stays in the raw text. `Final` only
appears with `langId=9`; the configuration uses `langId=1` ("Ended").

NOT MAPPED, because no sample shows them: postponed, abandoned, suspended, delayed, interrupted,
extra time and any other state. `MatchStatus.POSTPONED` and `MatchStatus.ABANDONED` therefore have
no row, and the tests say so.

UNKNOWN STATUS. The A06b records have a required `MatchStatus` field and `MatchStatus` has no
"unknown" member, so a record cannot say "unknown". This module does not invent a member and does
not guess: for a pair that is not a row, `status` is None and the raw values are kept. What the
record step does with that is step 2 (as A07a did for Flashscore). The function never raises.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from fanfeed.domain.enums import MatchStatus


@dataclass(frozen=True, slots=True)
class StatusRow:
    """One known pair of raw values and the status it maps to."""

    # `statusGroup`: whole number as the sample writes it (2, 3 or 4).
    status_group: int
    # `statusText`: text exactly as the sample writes it, in the language of `langId`.
    status_text: str
    status: MatchStatus


# Observed in samples (both day lists, the game data and the other answers that carry a game).
# The meaning of each row is inferred from the text and the group: UNVERIFIED.
STATUS_TABLE: Final[tuple[StatusRow, ...]] = (
    StatusRow(2, "Scheduled", MatchStatus.NOT_STARTED),
    StatusRow(3, "1st Half", MatchStatus.LIVE),
    StatusRow(3, "2nd Half", MatchStatus.LIVE),
    StatusRow(3, "Halftime", MatchStatus.HALF_TIME),
    StatusRow(4, "Final", MatchStatus.FINISHED),
    StatusRow(4, "Ended", MatchStatus.FINISHED),
    StatusRow(4, "After Penalties", MatchStatus.FINISHED),
    StatusRow(4, "Cancelled", MatchStatus.CANCELLED),
)


def _index(rows: tuple[StatusRow, ...]) -> Mapping[tuple[int, str], MatchStatus]:
    index: dict[tuple[int, str], MatchStatus] = {}
    for row in rows:
        key = (row.status_group, row.status_text)
        if key in index:  # a mistake in the table above, not a data error
            raise ValueError(f"status table has the pair {key!r} twice")
        index[key] = row.status
    return MappingProxyType(index)


_INDEX: Final = _index(STATUS_TABLE)


@dataclass(frozen=True, slots=True)
class MappedStatus:
    """The result of mapping one raw status.

    `status` is None when the pair is not a row (unknown, never guessed). `raw_group` and
    `raw_text` are the raw values exactly as given (None when there was none to keep).
    """

    status: MatchStatus | None
    raw_group: int | None
    raw_text: str | None

    @property
    def is_known(self) -> bool:
        return self.status is not None

    @property
    def raw_status(self) -> str | None:
        """The one audit text for the A06b `raw_status` field: `group:text`, e.g. `3:1st Half`.

        Only the part that exists is shown. None when there is neither a group nor a text.
        """
        if self.raw_group is None:
            return self.raw_text
        if self.raw_text is None:
            return str(self.raw_group)
        return f"{self.raw_group}:{self.raw_text}"


def map_raw_status(status_group: int | None, status_text: str | None) -> MappedStatus:
    """Map the raw status values of a raw entry. Pure. Never raises, never guesses.

    A group that is not a whole number (a float such as `4.0`, a bool) or a text that is not text
    is unknown and is not kept. A blank text is not kept either, because the record field cannot
    hold an empty text.
    """
    group = status_group if type(status_group) is int else None
    text = status_text if isinstance(status_text, str) and status_text.strip() else None
    status = None
    if group is not None and isinstance(status_text, str):
        status = _INDEX.get((group, status_text))
    return MappedStatus(status=status, raw_group=group, raw_text=text)
