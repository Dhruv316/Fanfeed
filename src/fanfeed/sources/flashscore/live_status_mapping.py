"""Flashscore day feed status mapping (A10a step 1): the raw status code -> our provisional status.

ONE table, `LIVE_STATUS_TABLE` (typed, immutable rows), and one pure function,
`map_live_status`. No I/O, no clock, no logging. The input is the detailed status code of a raw
day-feed match entry exactly as the A10 reader returns it (text or None). Nothing is trimmed,
lower-cased or converted: a value is mapped only if it is exactly the code of a row.

THE KEY. The detailed status code (the key `AC` of the day feed). The class (`AB`: 1 not started,
2 in play, 3 ended or called off) is coarser and not part of the key: `AB=3` holds finished,
postponed and abandoned matches alike (observed in samples).

WHAT THE SAMPLES SHOW (observed in samples: the two day feeds in tests/fixtures/flashscore, see
docs/BUILD_LOG.md, "A10a step 1: status table, scores, minute, kickoff", for the counts per
file). Eleven distinct codes, no other: 1, 12, 38, 13, 6, 46, 3, 10, 11, 4, 37. Ten are rows
below. One, 46, is seen but deliberately NOT mapped (`SEEN_BUT_UNMAPPED_LIVE_CODES`).

HOW SURE EACH MEANING IS. The CODE is observed. Its NAME comes from `eventStageTranslations` in
the saved match pages (matching `AC` to `eventStageId` is supported by one match, Arsenal, only).
The MEANING for us is read from that name and from the class `AB`: UNVERIFIED. `After Extra Time`
and `After Penalties` map to FINISHED because the status has no member that says "extra time" or
"penalties"; the code stays in `raw_status`. `Extra Time` (6) maps to LIVE: one entry, class 2.

NOT MAPPED, because they sit in no feed (observed in the match pages' name list only): 2 Live,
5 Cancelled, 7 Penalties, 9 Walkover, 36 Interrupted, 42 Awaiting updates, 43 Delayed,
45 To finish, 54 Awarded. `MatchStatus.CANCELLED` therefore has no row. Also unseen for our two
leagues: no half time, extra time, penalties, postponed or abandoned match of EPL or La Liga.

REUSE. The code `1` is the same code the A07 fixtures table maps (`FIXTURE_STATUS_TABLE`, key
`AB`) with the same meaning (not started), so that row takes its status FROM that table. The
result type is the A07 `MappedStatus` (same two fields, same rules).

UNKNOWN STATUS. The A06b `LiveStateRecord.status` is a required `MatchStatus` and `MatchStatus`
has no "unknown" member, so the record cannot say "unknown". This module does not invent a member
and does not guess: for a code that is not a row the function returns `status=None` and keeps the
raw code. What the record step does with that (skip the entry, or ask for a new member) is step 2.

RAW TEXT. `raw_status` is the code exactly as given; None when there is no text to keep (None,
empty or only spaces), because the record field cannot hold an empty text.
"""

from dataclasses import dataclass
from typing import Final

from fanfeed.domain.enums import MatchStatus
from fanfeed.sources.flashscore.status_mapping import FIXTURE_STATUS_TABLE, MappedStatus


@dataclass(frozen=True, slots=True)
class LiveStatusRow:
    """One known status code of the day feed and the status it maps to."""

    # The detailed status code as text, exactly as the sample writes it (`13`).
    code: str
    # The name the match pages give this code ("2nd Half"); the feed itself has no name.
    name: str
    status: MatchStatus


# Observed in samples (see the module text). Order: the order of the A10 study table.
LIVE_STATUS_TABLE: Final[tuple[LiveStatusRow, ...]] = (
    # Reused from A07: same code, same meaning. The page has no name for it (blank).
    LiveStatusRow("1", "", FIXTURE_STATUS_TABLE["1"]),
    LiveStatusRow("12", "1st Half", MatchStatus.LIVE),
    LiveStatusRow("38", "Half Time", MatchStatus.HALF_TIME),
    LiveStatusRow("13", "2nd Half", MatchStatus.LIVE),
    LiveStatusRow("6", "Extra Time", MatchStatus.LIVE),
    LiveStatusRow("3", "Finished", MatchStatus.FINISHED),
    LiveStatusRow("10", "After Extra Time", MatchStatus.FINISHED),
    LiveStatusRow("11", "After Penalties", MatchStatus.FINISHED),
    LiveStatusRow("4", "Postponed", MatchStatus.POSTPONED),
    LiveStatusRow("37", "Abandoned", MatchStatus.ABANDONED),
)

# Seen, deliberately not mapped: `46` "Break Time" (1 entry, class 2, live tab feed only).
# No `MatchStatus` member fits (a break before or inside extra time?); that would be a guess.
SEEN_BUT_UNMAPPED_LIVE_CODES: Final[frozenset[str]] = frozenset({"46"})

# Named in the match pages, in no feed: never seen as a value, so never mapped.
UNOBSERVED_LIVE_CODES: Final[frozenset[str]] = frozenset(
    {"2", "5", "7", "9", "36", "42", "43", "45", "54"}
)


def _index(rows: tuple[LiveStatusRow, ...]) -> dict[str, MatchStatus]:
    index: dict[str, MatchStatus] = {}
    for row in rows:
        if row.code in index:  # a mistake in the table above, not a data error
            raise ValueError(f"live status table has the code {row.code!r} twice")
        index[row.code] = row.status
    return index


_INDEX: Final = _index(LIVE_STATUS_TABLE)


def map_live_status(raw_code: str | None) -> MappedStatus:
    """Map the raw detailed status code of a raw day-feed entry. Pure. Never raises, never guesses.

    A code that is not exactly a row (including None, empty text and a value that is not text)
    gives `status=None`. A value that is not text, or a blank one, is not kept.
    """
    kept = raw_code if isinstance(raw_code, str) and raw_code.strip() else None
    status = _INDEX.get(raw_code) if isinstance(raw_code, str) else None
    return MappedStatus(status=status, raw_status=kept)
